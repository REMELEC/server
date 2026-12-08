// Simulator mode: the instruments answered from the applied netlist. Port of remelec/simulator.py (same model as
// stage 3; readings with the resolution and a little of the noise of the real instruments).
import * as spice from "./spice.js";

const VMETER_NOISE_V = 20e-6;
const AMM_LOW_TO_HIGH = 0.010, AMM_HIGH_TO_LOW = 0.008, AMM_LOW_FULL_SCALE = 0.124;
export const SCOPE_MAX_RATE = 3_777_777;

function gauss(sigma) {
  let u = 0, v = 0;
  while (u === 0) u = Math.random();
  while (v === 0) v = Math.random();
  return sigma * Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}
const round = (x, d) => Math.round(x * 10 ** d) / 10 ** d;

async function meanVoltage(netlist, library, nodes, engine, periods = 5) {
  const c = spice.build(netlist, library);
  if (c.afg) {
    const T = 1 / c.afg.frequency_hz;
    const res = await spice.run(c, [{}], [T / 100, (periods + 3) * T], engine);
    const start = 3 * T, out = {};
    for (const n of nodes) {
      const vals = n && n !== "0" ? res.tran[`v(${n})`] : null;
      if (!vals) { out[n] = 0.0; continue; }
      let s = 0, k = 0;
      res.time.forEach((t, j) => { if (t >= start) { s += vals[j]; k++; } });
      out[n] = k ? s / k : 0.0;
    }
    return out;
  }
  const res = await spice.run(c, [{}], null, engine);
  const out = {};
  for (const n of nodes) out[n] = n && n !== "0" ? (res.ops[0][`v(${n})`] ?? 0.0) : 0.0;
  return out;
}

export async function measureVoltage(netlist, library, channel, rng, engine) {
  const c = spice.build(netlist, library);
  const n = c.fixed[`CH${channel}`];
  let v = n === undefined ? 0.0 : (await meanVoltage(netlist, library, [n], engine))[n];
  v += gauss(VMETER_NOISE_V);
  const full = spice.RANGE_V[rng];
  return { channel, voltage: round(Math.max(-full, Math.min(full, v)), 6), range: rng, overload: Math.abs(v) > full };
}

export async function measureCurrent(netlist, library, mode, currentRange, engine) {
  const c = spice.build(netlist, library);
  const a = c.fixed["A+"], b = c.fixed["A-"];
  if (!a || !b) return { current_ma: 0.0, range: mode === "auto" ? "high" : mode, overload: false };
  const vals = await meanVoltage(netlist, library, [a, b], engine);
  const i = (vals[a] - vals[b]) / spice.AMM_SHUNT.high;
  const rng = mode !== "auto" ? mode : Math.abs(i) > AMM_LOW_TO_HIGH ? "high" : Math.abs(i) < AMM_HIGH_TO_LOW ? "low" : currentRange;
  const noise = VMETER_NOISE_V / spice.AMM_SHUNT[rng];
  return { current_ma: round((i + gauss(noise)) * 1e3, 6), range: rng, overload: rng === "low" && Math.abs(i) > AMM_LOW_FULL_SCALE };
}

export async function psuReading(netlist, library, engine) {
  const c = spice.build(netlist, library);
  if (!c.psu) return { voltage: 0.0, current_ma: 0.0, limited: false, on: false };
  const res = await spice.run(c, [{}], null, engine);
  const i = -(res.ops[0]["i(vpsu)"] ?? 0.0);
  const ilim = c.psu.current_limit_ma / 1e3;
  const v = i <= ilim ? c.psu.voltage : (c.psu.voltage * ilim) / Math.max(i, 1e-12);
  return { voltage: round(v, 4), current_ma: round(Math.min(i, ilim) * 1e3, 4), limited: i >= 0.95 * ilim, on: true };
}

function quantise(v, rng) {
  const gain = rng === "high" ? 10.0 : 1.0;
  const code = Math.max(0, Math.min(4095, Math.round(((v / gain + 1.25) / 2.5) * 4096)));
  return ((code * 2.5) / 4096 - 1.25) * gain;
}

function resample(times, values, t0, step, n) {
  const out = [];
  let k = 0;
  for (let j = 0; j < n; j++) {
    const t = t0 + j * step;
    while (k + 1 < times.length && times[k + 1] < t) k++;
    if (k + 1 >= times.length) { out.push(values[values.length - 1]); continue; }
    const ta = times[k], tb = times[k + 1], f = tb === ta ? 0 : (t - ta) / (tb - ta);
    out.push(values[k] + f * (values[k + 1] - values[k]));
  }
  return out;
}

export async function scopeCapture(netlist, library, p, ranges, engine) {
  ranges = ranges || { ch1: "high", ch2: "high" };
  const total = Math.max(45, Math.floor(170e6 / Math.max(1, p.sample_rate)));
  const rate = Math.min(Math.floor(170e6 / total), SCOPE_MAX_RATE);
  const step = 1 / rate, samples = p.samples, window = samples * step;
  const c = spice.build(netlist, library);
  const settle = c.afg ? 3 / c.afg.frequency_hz : 0.0;
  const nodes = { ch1: c.fixed.CH1, ch2: c.fixed.CH2 };
  const traces = {};
  if (nodes.ch1 || nodes.ch2) {
    const res = await spice.run(c, [{}], [step, settle + window], engine);
    for (const [ch, n] of Object.entries(nodes)) {
      const vals = n && n !== "0" ? res.tran[`v(${n})`] : null;
      traces[ch] = vals ? resample(res.time, vals, settle, step, samples) : new Array(samples).fill(0);
    }
  } else {
    traces.ch1 = new Array(samples).fill(0); traces.ch2 = new Array(samples).fill(0);
  }
  for (const ch of ["ch1", "ch2"]) traces[ch] = traces[ch].map((v) => round(quantise(v + gauss(0.002), ranges[ch] || "high"), 5));
  let triggerIndex = -1;
  const tc = p.trigger_channel ?? 0, level = p.trigger_level_v ?? 0, edge = p.trigger_edge || "rising";
  if (tc === 1 || tc === 2) {
    const tr = traces[`ch${tc}`];
    for (let k = Math.max(1, p.pretrigger || 0); k < samples; k++) {
      const a = tr[k - 1], b = tr[k];
      if (edge === "rising" ? a < level && level <= b : a > level && level >= b) { triggerIndex = k; break; }
    }
  }
  return { sample_rate: rate, samples, trigger_index: triggerIndex, range: [ranges.ch1 || "high", ranges.ch2 || "high"],
    ch1: traces.ch1, ch2: traces.ch2, simulated: true };
}
