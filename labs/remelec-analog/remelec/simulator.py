"""Simulator mode (T4.4, T4.5): the instruments answered by ngspice from the applied netlist.

Same model as the validator's electrical stage. Readings carry the resolution and a little of the noise of the real
instruments (ADS1220 voltmeter and ammeter, 12-bit oscilloscope), so traces and numbers look alike in both modes.
"""
import math
import random

from .validator import spice

VMETER_NOISE_V = 20e-6
AMM_LOW_TO_HIGH, AMM_HIGH_TO_LOW, AMM_LOW_FULL_SCALE = 0.010, 0.008, 0.124
SCOPE_MAX_RATE = 3_777_777


def _ch_node(c, ch):
    return c.fixed.get(ch.upper())


def _mean_voltage(netlist, library, nodes, periods=5):
    """Mean of node voltages: an operating point, or the mean over whole periods when the generator runs."""
    c = spice.build(netlist, library)
    if c.afg:
        T = 1 / c.afg["frequency_hz"]
        res = spice.run(c, [{}], (T / 100, (periods + 3) * T))
        t = res["time"]
        start = 3 * T
        out = {}
        for n in nodes:
            vals = res["tran"].get(f"v({n})") if n and n != "0" else None
            if not vals:
                out[n] = 0.0
                continue
            sel = [v for tt, v in zip(t, vals) if tt >= start]
            out[n] = sum(sel) / len(sel) if sel else 0.0
        return out, c
    res = spice.run(c, [{}])
    return {n: (res["ops"][0].get(f"v({n})", 0.0) if n and n != "0" else 0.0) for n in nodes}, c


def measure_voltage(netlist, library, channel, rng="high"):
    c = spice.build(netlist, library)
    n = _ch_node(c, f"CH{channel}")
    if n is None:
        v = 0.0
    else:
        vals, _ = _mean_voltage(netlist, library, [n])
        v = vals[n]
    v += random.gauss(0, VMETER_NOISE_V)
    full = spice.RANGE_V[rng]
    return {"channel": channel, "voltage": round(max(-full, min(full, v)), 6), "range": rng, "overload": abs(v) > full}


def measure_current(netlist, library, mode="auto", current_range="high"):
    c = spice.build(netlist, library)
    a, b = c.fixed.get("A+"), c.fixed.get("A-")
    if not a or not b:
        return {"current_ma": 0.0, "range": "high" if mode == "auto" else mode, "overload": False}
    vals, _ = _mean_voltage(netlist, library, [a, b])
    i = (vals[a] - vals[b]) / spice.AMM_SHUNT["high"]
    if mode == "auto":
        rng = "high" if abs(i) > AMM_LOW_TO_HIGH else ("low" if abs(i) < AMM_HIGH_TO_LOW else current_range)
    else:
        rng = mode
    overload = rng == "low" and abs(i) > AMM_LOW_FULL_SCALE
    noise = VMETER_NOISE_V / spice.AMM_SHUNT[rng]
    return {"current_ma": round((i + random.gauss(0, noise)) * 1e3, 6), "range": rng, "overload": overload}


def psu_reading(netlist, library):
    c = spice.build(netlist, library)
    if not c.psu:
        return {"voltage": 0.0, "current_ma": 0.0, "limited": False, "on": False}
    res = spice.run(c, [{}])
    i = -res["ops"][0].get("i(vpsu)", 0.0)
    ilim = c.psu["current_limit_ma"] / 1e3
    v = c.psu["voltage"] if i <= ilim else c.psu["voltage"] * ilim / max(i, 1e-12)
    return {"voltage": round(v, 4), "current_ma": round(min(i, ilim) * 1e3, 4), "limited": i >= 0.95 * ilim, "on": True}


def _quantise(v, rng):
    gain = 10.0 if rng == "high" else 1.0
    code = round((v / gain + 1.25) / 2.5 * 4096)
    code = max(0, min(4095, code))
    return (code * 2.5 / 4096 - 1.25) * gain


def _resample(times, values, t0, step, n):
    out, k = [], 0
    for j in range(n):
        t = t0 + j * step
        while k + 1 < len(times) and times[k + 1] < t:
            k += 1
        if k + 1 >= len(times):
            out.append(values[-1])
            continue
        ta, tb = times[k], times[k + 1]
        f = 0.0 if tb == ta else (t - ta) / (tb - ta)
        out.append(values[k] + f * (values[k + 1] - values[k]))
    return out


def scope_capture(netlist, library, sample_rate, samples, trigger_channel=0, trigger_level_v=0.0,
                  trigger_edge="rising", pretrigger=0, ranges=None):
    ranges = ranges or {"ch1": "high", "ch2": "high"}
    total = max(45, int(170e6 // max(1, sample_rate)))
    rate = int(170e6 // total)
    if rate > SCOPE_MAX_RATE:
        rate = SCOPE_MAX_RATE
    step = 1.0 / rate
    window = samples * step
    c = spice.build(netlist, library)
    settle = 3 / c.afg["frequency_hz"] if c.afg else 0.0
    nodes = {ch: _ch_node(c, ch.upper()) for ch in ("ch1", "ch2")}
    traces = {}
    if any(nodes.values()):
        res = spice.run(c, [{}], (step, settle + window))
        for ch, n in nodes.items():
            vals = res["tran"].get(f"v({n})") if n and n != "0" else None
            traces[ch] = _resample(res["time"], vals, settle, step, samples) if vals else [0.0] * samples
    else:
        traces = {"ch1": [0.0] * samples, "ch2": [0.0] * samples}
    for ch in traces:
        traces[ch] = [round(_quantise(v + random.gauss(0, 0.002), ranges.get(ch, "high")), 5) for v in traces[ch]]
    trigger_index = -1
    if trigger_channel in (1, 2):
        tr = traces[f"ch{trigger_channel}"]
        for k in range(max(1, pretrigger), samples):
            a, b = tr[k - 1], tr[k]
            if (a < trigger_level_v <= b) if trigger_edge == "rising" else (a > trigger_level_v >= b):
                trigger_index = k
                break
    return {"sample_rate": rate, "samples": samples, "trigger_index": trigger_index,
            "range": [ranges.get("ch1", "high"), ranges.get("ch2", "high")], "ch1": traces["ch1"], "ch2": traces["ch2"],
            "simulated": True}
