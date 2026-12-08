"""Stage 3 of the validator (electrical) and the simulation engine of the simulator mode, on ngspice.

The ngspice netlist is written from the structured netlist only (no student text reaches it). Ground is node 0.
Every element gets a 0 V sense source on its first pin (and on the base of a transistor, and on an op amp output)
so its current is read directly. Every node has 1 GOhm to ground, so a floating node does not stop the solver.
"""
import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

from .. import PACKAGE_DIR
from .report import Issue

NGSPICE = os.environ.get("NGSPICE", "ngspice")
MODEL_LIB = PACKAGE_DIR / "models" / "remelec.lib"
TIMEOUT_S = float(os.environ.get("REMELEC_SPICE_TIMEOUT", "5"))

VA_V = 11.8
CH_INPUT_OHM = 1.11e6
AFG_SERIES_OHM = 49.9
PSU_OFF_OHM = 59.9e3              # feedback divider of the supply when its setpoints are 0
PSU_RAIL_V, PSU_P_MAX_W = 15.0, 1.2
AFG_I_MAX, OPAMP_I_MAX, VA_I_MAX = 0.050, 0.010, 0.150
AMM_SHUNT = {"high": 0.1, "low": 10.1}
RANGE_V = {"high": 12.5, "low": 1.25}


class SimulationFailed(Exception):
    pass


def node(net):
    return "0" if net == "GND" else "n_" + net.lower()


@dataclass
class Circuit:
    """An ngspice deck built from a netlist, with what to read back."""
    lines: list = field(default_factory=list)
    nodes: dict = field(default_factory=dict)          # net id -> spice node
    senses: dict = field(default_factory=dict)         # (ref, pin) -> sense source name
    elements: list = field(default_factory=list)       # (element, library entry, pin -> node)
    fixed: dict = field(default_factory=dict)          # header name -> node
    afg: dict = None
    psu: dict = None


def build(netlist, library, shunt="high"):
    c = Circuit()
    nets = {n["id"]: n for n in netlist["nets"]}
    for nid, net in nets.items():
        c.nodes[nid] = node(nid)
        for f in net["fixed"]:
            c.fixed[f] = node(nid)
    L = c.lines
    L += ["* REMELEC validator deck", f'.include "{MODEL_LIB}"']
    if "VA+" in c.fixed:
        L.append(f"Vvap {c.fixed['VA+']} 0 DC {VA_V}")
    if "VA-" in c.fixed:
        L.append(f"Vvan {c.fixed['VA-']} 0 DC {-VA_V}")
    src = netlist["sources"]
    if "PSU" in c.fixed:
        if src["psu"].get("enabled"):
            c.psu = src["psu"]
            L.append(f"Vpsu {c.fixed['PSU']} 0 DC {src['psu']['voltage']}")
        else:
            L.append(f"Rpsuoff {c.fixed['PSU']} 0 {PSU_OFF_OHM}")
        L.append(f"Cpsu {c.fixed['PSU']} 0 1u")
    if "AFG" in c.fixed:
        a = src["afg"]
        if a.get("enabled"):
            c.afg = a
            off, amp, f = a["offset_v"], a["amplitude_vpp"] / 2, a["frequency_hz"]
            T = 1 / f
            if a["waveform"] == "sine":
                wave = f"SIN({off} {amp} {f})"
            elif a["waveform"] == "square":
                wave = f"PULSE({off - amp} {off + amp} 0 {T / 1000:.4g} {T / 1000:.4g} {T / 2:.6g} {T:.6g})"
            else:
                wave = f"PULSE({off - amp} {off + amp} 0 {T / 2:.6g} {T / 2:.6g} {T / 1000:.4g} {T:.6g})"
            L.append(f"Vafg afgi 0 DC {off} {wave}")
        else:
            L.append("Vafg afgi 0 DC 0")
        L.append(f"Rafg afgi {c.fixed['AFG']} {AFG_SERIES_OHM}")
    for ch in ("CH1", "CH2"):
        if ch in c.fixed:
            L.append(f"R{ch.lower()} {c.fixed[ch]} 0 {CH_INPUT_OHM}")
    if "A+" in c.fixed and "A-" in c.fixed:
        L.append(f"Ramm {c.fixed['A+']} {c.fixed['A-']} {AMM_SHUNT[shunt]}")
    elif "A+" in c.fixed or "A-" in c.fixed:
        L.append(f"Ramm1 {c.fixed.get('A+') or c.fixed.get('A-')} 0 1G")

    for el in netlist["elements"]:
        lib = library[el["component"]]
        ref = re.sub(r"[^A-Za-z0-9]", "", el["ref"]).lower()
        pin_node = {}
        for pin, net in el["pins"].items():
            pin_node[pin] = c.nodes[net] if net else f"nc_{ref}_{len(pin_node)}"
        t = lib["type"]
        sensed = {"resistor": [lib["pins"][0]], "potentiometer": ["1"], "capacitor": [lib["pins"][0]],
                  "inductor": [lib["pins"][0]], "diode": ["A"], "led": ["A"], "zener": ["A"],
                  "bjt": ["C", "B"], "opamp": ["OUT"]}[t]
        inner = dict(pin_node)
        for k, pin in enumerate(sensed):
            name = f"vs_{ref}_{k}"
            inner[pin] = f"s_{ref}_{k}"
            L.append(f"{name} {pin_node[pin]} {inner[pin]} DC 0")
            c.senses[(el["ref"], pin)] = name
        p = lambda x: inner[x]
        if t == "resistor":
            L.append(f"R_{ref} {p(lib['pins'][0])} {p(lib['pins'][1])} {lib['value']}")
        elif t == "potentiometer":
            L.append(f"R_{ref}a {p('1')} {p('W')} {lib['value'] / 2}")
            L.append(f"R_{ref}b {p('W')} {p('2')} {lib['value'] / 2}")
        elif t == "capacitor":
            L.append(f"C_{ref} {p(lib['pins'][0])} {p(lib['pins'][1])} {lib['value']}")
        elif t == "inductor":
            L.append(f"L_{ref} {p(lib['pins'][0])} {p(lib['pins'][1])} {lib['value']}")
        elif t in ("diode", "led", "zener"):
            L.append(f"D_{ref} {p('A')} {p('K')} {lib['spice']['model']}")
        elif t == "bjt":
            L.append(f"Q_{ref} {p('C')} {p('B')} {p('E')} {lib['spice']['model']}")
        elif t == "opamp":
            L.append(f"X_{ref} {p('IN+')} {p('IN-')} {p('V+')} {p('V-')} {p('OUT')} OPAMP_GENERIC")
        c.elements.append((el, lib, pin_node))
    used = set(c.nodes.values()) | ({"afgi"} if "AFG" in c.fixed else set())
    for _, _, pn in c.elements:
        used |= set(pn.values())
    used |= {line.split()[2] for line in L if line.startswith("vs_")}
    for i, n in enumerate(sorted(used - {"0"})):
        L.append(f"Rgmin{i} {n} 0 1G")
    return c


def _vectors(c):
    v = [f"v({n})" for n in sorted(set(c.nodes.values()) - {"0"})]
    v += [f"v({n})" for _, _, pn in c.elements for n in pn.values() if n.startswith("nc_")]
    if "AFG" in c.fixed:
        v.append("v(afgi)")        # the generator's internal node: its current is (v(afgi) - v(AFG)) / AFG_SERIES_OHM
    i = [f"i({s})" for s in c.senses.values()]
    for name, present in (("vvap", "VA+" in c.fixed), ("vvan", "VA-" in c.fixed), ("vpsu", c.psu is not None),
                          ("vafg", "AFG" in c.fixed)):
        if present:
            i.append(f"i({name})")
    return v + i


def run(c, ops=(), tran=None, extra_vectors=()):
    """ops: list of {source_name: dc_value} alterations, one operating point each ({} = as built).
    tran: (step, stop) or None. Returns {'ops': [ {vector: value} ], 'tran': {vector: [values]} , 'time': [...]}."""
    if not shutil.which(NGSPICE):
        raise SimulationFailed("ngspice not installed")
    vecs = _vectors(c) + list(extra_vectors)
    with tempfile.TemporaryDirectory(prefix="remelec-spice-") as tmp:
        tran_file = os.path.join(tmp, "tran.dat")
        ctl = [".control", "set noaskquit", "set width=400", "set numdgt=8"]
        for k, alter in enumerate(ops or [{}]):
            for src, value in alter.items():
                ctl.append(f"alter {src} dc = {value}")
            ctl += ["op", f"echo @@OP{k}", "print " + " ".join(vecs) if vecs else "echo"]
        if tran:
            step, stop = tran
            ctl += [f"tran {step:.6g} {stop:.6g} 0 {step:.6g}", f"wrdata {tran_file} " + " ".join(vecs)]
        ctl += ["quit", ".endc", ".end"]
        deck = os.path.join(tmp, "deck.cir")
        with open(deck, "w") as fh:
            fh.write("\n".join(c.lines + ctl) + "\n")
        try:
            out = subprocess.run([NGSPICE, "-b", deck], capture_output=True, text=True, timeout=TIMEOUT_S, cwd=tmp)
        except subprocess.TimeoutExpired as exc:
            raise SimulationFailed("timeout") from exc
        text = out.stdout + out.stderr
        if re.search(r"singular matrix|timestep too small|no convergence|Error:", text, re.I) and "@@OP0" not in text:
            raise SimulationFailed(text[-500:])
        result = {"ops": [], "tran": None, "time": None}
        for block in re.split(r"@@OP\d+", text)[1:]:
            values = {}
            for m in re.finditer(r"^\s*([vi]\([^)]+\))\s*=\s*([-+0-9.eE]+)", block, re.M):
                values.setdefault(m.group(1).lower(), float(m.group(2)))
            result["ops"].append(values)
        if len(result["ops"]) < len(ops or [{}]):
            raise SimulationFailed("operating point not found")
        if tran:
            if not os.path.exists(tran_file):
                raise SimulationFailed("transient failed")
            rows = [list(map(float, line.split())) for line in open(tran_file) if line.strip()]
            if not rows:
                raise SimulationFailed("transient empty")
            result["time"] = [r[0] for r in rows]
            result["tran"] = {v.lower(): [r[2 * k + 1] for r in rows] for k, v in enumerate(vecs)}
        return result


def _series(result, vec):
    """Every value of a vector across the operating points and the transient."""
    vals = [op[vec] for op in result["ops"] if vec in op]
    if result["tran"] and vec in result["tran"]:
        vals += result["tran"][vec]
    return vals or [0.0]


def analyse(netlist, library):
    """Stage 3. Returns (issues, dc node voltages {net id: V}, raw result)."""
    reactive = any(library[e["component"]]["type"] in ("capacitor", "inductor") for e in netlist["elements"])
    c = build(netlist, library, shunt="high")
    ops = [{}]
    if c.afg:
        off, amp = c.afg["offset_v"], c.afg["amplitude_vpp"] / 2
        ops = [{"vafg": off + amp}, {"vafg": off - amp}]
    tran = None
    if c.afg and reactive:
        T = 1 / c.afg["frequency_hz"]
        tran = (T / 200, 3 * T)
    result = run(c, ops, tran)
    v = lambda n: _series(result, f"v({n})") if n != "0" else [0.0]
    i = lambda s: _series(result, f"i({s})")
    issues = []

    def pair(a, b):
        va, vb = v(a), v(b)
        n = min(len(va), len(vb))
        return [va[k] - vb[k] for k in range(n)]

    for el, lib, pn in c.elements:
        ref, t, r = el["ref"], lib["type"], lib.get("ratings", {})
        label = lib["label"]
        where = {"parts": [ref]}
        if t in ("resistor", "potentiometer"):
            if t == "resistor":
                vab = pair(pn[lib["pins"][0]], pn[lib["pins"][1]])
                ia = i(c.senses[(ref, lib["pins"][0])])
                n = min(len(vab), len(ia))
                p = [abs(vab[k] * ia[k]) for k in range(n)]
            else:
                p = [x * x / (lib["value"] / 2) for x in pair(pn["1"], pn["W"])] + [x * x / (lib["value"] / 2) for x in pair(pn["W"], pn["2"])]
            pw = max(p) if not tran else max(max(p[:len(result["ops"])] or [0]), sum(p[len(result["ops"]):]) / max(1, len(p) - len(result["ops"])))
            if pw > r["power_w"]:
                issues.append(Issue("ELEC_POWER", "error", {"part": label, "ref": ref, "power_w": pw, "rating_w": r["power_w"]}, where, {"power_w": pw}))
            elif pw > 0.7 * r["power_w"]:
                issues.append(Issue("ELEC_POWER", "warning", {"part": label, "ref": ref, "power_w": pw, "rating_w": r["power_w"]}, where, {"power_w": pw}))
        elif t in ("diode", "led", "zener"):
            ia = max(i(c.senses[(ref, "A")]))
            if ia > r["current_a"]:
                issues.append(Issue("ELEC_DIODE_CURRENT", "error", {"part": label, "ref": ref, "current_ma": ia * 1e3, "rating_ma": r["current_a"] * 1e3}, where, {"current_ma": ia * 1e3}))
            vr = max(pair(pn["K"], pn["A"]))
            if t != "zener" and vr > r["reverse_voltage_v"]:
                issues.append(Issue("ELEC_REVERSE_VOLTAGE", "error", {"part": label, "ref": ref, "voltage_v": vr, "rating_v": r["reverse_voltage_v"]}, where, {"voltage_v": vr}))
        elif t == "capacitor":
            vc = pair(pn[lib["pins"][0]], pn[lib["pins"][1]])
            if max(abs(x) for x in vc) > r["voltage_v"]:
                issues.append(Issue("ELEC_CAP_VOLTAGE", "error", {"part": label, "ref": ref, "voltage_v": max(abs(x) for x in vc), "rating_v": r["voltage_v"]}, where))
            if lib.get("polarized") and min(vc) < -0.5:
                issues.append(Issue("ELEC_CAP_POLARITY", "error", {"ref": ref, "voltage_v": min(vc)}, where))
        elif t == "bjt":
            sign = 1 if lib["polarity"] == "npn" else -1
            ic, ib = i(c.senses[(ref, "C")]), i(c.senses[(ref, "B")])
            vce, vbe = pair(pn["C"], pn["E"]), pair(pn["B"], pn["E"])
            n = min(len(ic), len(vce), len(ib), len(vbe))
            power = max(abs(ic[k] * vce[k]) + abs(ib[k] * vbe[k]) for k in range(n))
            for what, value, rating, unit in (("Ic", max(sign * x for x in ic), r["current_a"], "A"),
                                              ("V_CE", max(sign * x for x in vce), r["vce_v"], "V"),
                                              ("P", power, r["power_w"], "W")):
                if value > rating:
                    issues.append(Issue("ELEC_BJT_LIMIT", "error", {"part": label, "ref": ref, "what": what,
                                        "value": f"{value:.3g} {unit}", "rating": f"{rating:g} {unit}"}, where))
        elif t == "opamp":
            io = max(abs(x) for x in i(c.senses[(ref, "OUT")]))
            limit = r["output_current_a"]
            if io > limit:
                issues.append(Issue("ELEC_OPAMP_LOAD", "error", {"part": label, "ref": ref, "current_ma": io * 1e3, "limit_ma": limit * 1e3},
                                    {"parts": [ref], "pins": [f"{ref}.OUT"]}))
    for va in ("vvap", "vvan"):
        if f"i({va})" in result["ops"][0]:
            total = max(abs(x) for x in i(va))
            if total > VA_I_MAX:
                issues.append(Issue("ELEC_VA_BUDGET", "error", {"current_ma": total * 1e3, "limit_ma": VA_I_MAX * 1e3}, {"header": ["H.VA+", "H.VA-"]}))
    if "AFG" in c.fixed and c.afg:
        ia = max(abs(x) for x in pair("afgi", c.fixed["AFG"])) / AFG_SERIES_OHM
        if ia > AFG_I_MAX:
            issues.append(Issue("ELEC_AFG_LOAD", "error", {"current_ma": ia * 1e3, "limit_ma": AFG_I_MAX * 1e3}, {"instruments": ["afg"], "header": ["H.AFG"]}))
    if c.psu:
        ip = max(-x for x in i("vpsu"))
        ilim = c.psu["current_limit_ma"] / 1e3
        vset = c.psu["voltage"]
        if (PSU_RAIL_V - vset) * min(ip, ilim) > PSU_P_MAX_W:
            issues.append(Issue("ELEC_PSU_TRIP", "error", {"current_ma": min(ip, ilim) * 1e3, "voltage_v": vset}, {"instruments": ["psu"], "header": ["H.PSU"]}))
        elif ip > ilim:
            issues.append(Issue("ELEC_PSU_LIMIT", "warning", {"limit_ma": ilim * 1e3, "voltage_v": vset}, {"instruments": ["psu"], "header": ["H.PSU"]}))
    if "A+" in c.fixed and "A-" in c.fixed:
        iamm = max(abs(x) for x in pair(c.fixed["A+"], c.fixed["A-"])) / AMM_SHUNT["high"]
        if iamm > 0.010:
            issues.append(Issue("ELEC_AMM_RANGE", "info", {"current_ma": iamm * 1e3}, {"instruments": ["ammeter"]}))
    ranges = netlist.get("ranges", {})
    for ch in ("CH1", "CH2"):
        if ch in c.fixed:
            rng = ranges.get(ch.lower(), "high")
            peak = max(abs(x) for x in v(c.fixed[ch]))
            if peak > RANGE_V[rng]:
                issues.append(Issue("ELEC_RANGE_CLIP", "warning", {"channel": ch[-1], "voltage_v": peak, "range_v": RANGE_V[rng]},
                                    {"instruments": [ch.lower()], "header": [f"H.{ch}"]}))
    dc = {nid: result["ops"][0].get(f"v({n})", 0.0) if n != "0" else 0.0 for nid, n in c.nodes.items()}
    return issues, dc, result


def sim_failed_issue(practice_policy):
    sev = "warning" if practice_policy == "warn" else "error"
    return Issue("ELEC_SIM_FAILED", sev)
