"""Stages 1 (breadboard) and 2 (topology) of the validator (T4.5)."""
from collections import defaultdict

from .report import Issue

SOURCES = ("PSU", "AFG", "VA+", "VA-")
LABEL = {"PSU": "PSU", "AFG": "AFG", "VA+": "+12 V", "VA-": "−12 V", "GND": "GND"}
HEADER = {"PSU": "H.PSU", "AFG": "H.AFG", "VA+": "H.VA+", "VA-": "H.VA-", "CH1": "H.CH1", "CH2": "H.CH2",
          "A+": "H.A+", "A-": "H.A-"}
INSTR = {"PSU": "psu", "AFG": "afg", "CH1": "ch1", "CH2": "ch2", "A+": "ammeter", "A-": "ammeter"}


def stage1(breadboard, netlist, library, palette, practice_limits):
    issues = []
    used = defaultdict(list)
    for p in breadboard["parts"]:
        for pin, hole in p["legs"].items():
            used[hole].append(f"{p['ref']}.{pin}")
    for i, w in enumerate(breadboard["wires"]):
        for end in (w["from"], w["to"]):
            if not end.startswith("H."):
                used[end].append(f"wire {i + 1}")
    for hole, things in sorted(used.items()):
        if len(things) > 1:
            issues.append(Issue("BB_HOLE_CONFLICT", "error", {"hole": hole, "what": things},
                                {"parts": [t.split(".")[0] for t in things if not t.startswith("wire")]}))
    refs = set()
    for p in breadboard["parts"]:
        lib = library.get(p["component"])
        if p["ref"] in refs:
            issues.append(Issue("BB_SCHEMA", "error", {"detail": f"reference {p['ref']} twice"}, {"parts": [p["ref"]]}))
        refs.add(p["ref"])
        if lib is None or (palette is not None and p["component"] not in palette):
            label = lib["label"] if lib else p["component"]
            issues.append(Issue("BB_PART_UNKNOWN", "error", {"ref": p["ref"], "part": label}, {"parts": [p["ref"]]}))
            continue
        legs = {l for l in lib["breadboard"]["legs"] if l}
        if set(p["legs"]) != legs:
            issues.append(Issue("BB_SCHEMA", "error", {"detail": f"{p['ref']}: legs {sorted(p['legs'])} != {sorted(legs)}"},
                                {"parts": [p["ref"]]}))
    labels = {p["ref"]: library.get(p["component"], {}).get("label", p["component"]) for p in breadboard["parts"]}
    for el in netlist["elements"]:
        nets = [n for n in el["pins"].values() if n]
        if len(nets) >= 2 and len(set(nets)) == 1 and len(el["pins"]) == 2:
            issues.append(Issue("BB_PART_SHORTED", "warning", {"ref": el["ref"], "part": labels[el["ref"]]},
                                {"parts": [el["ref"]], "nets": nets[:1]}))
        for pin, net in el["pins"].items():
            if net is None:
                issues.append(Issue("PIN_UNCONNECTED", "warning", {"ref": el["ref"], "part": labels[el["ref"]], "pin": pin},
                                    {"parts": [el["ref"]], "pins": [f"{el['ref']}.{pin}"]}))
    lim = practice_limits or {}
    psu, afg = breadboard["sources"]["psu"], breadboard["sources"]["afg"]
    checks = []
    if psu.get("enabled"):
        checks += [("PSU", psu["voltage"], lim.get("psu_voltage_max"), "V"),
                   ("PSU", psu["current_limit_ma"], lim.get("psu_current_max_ma"), "mA")]
    if afg.get("enabled"):
        checks += [("AFG", afg["amplitude_vpp"], lim.get("afg_amplitude_max_vpp"), "Vpp"),
                   ("AFG", abs(afg["offset_v"]), lim.get("afg_offset_max_v"), "V"),
                   ("AFG", afg["frequency_hz"], lim.get("afg_frequency_max_hz"), "Hz")]
    for what, value, limit, unit in checks:
        if limit is not None and value > limit:
            issues.append(Issue("STRUCT_PRACTICE_LIMIT", "error", {"what": what, "limit": f"{limit:g} {unit}"},
                                {"instruments": [INSTR[what]]}, {"value": value, "limit": limit}))
    return issues


def stage2(netlist, library):
    issues = []
    nets = {n["id"]: n for n in netlist["nets"]}
    pins_on = defaultdict(list)                 # net -> [(ref, pin, component)]
    for el in netlist["elements"]:
        for pin, net in el["pins"].items():
            if net:
                pins_on[net].append((el["ref"], pin, el["component"]))
    ctype = lambda comp: library.get(comp, {}).get("type")
    label = lambda comp: library.get(comp, {}).get("label", comp)

    def where(net_id, fixed=(), refs=(), pins=()):
        return {"nets": [net_id], "header": [HEADER[f] for f in fixed if f in HEADER],
                "instruments": [INSTR[f] for f in fixed if f in INSTR], "parts": list(refs), "pins": list(pins)}

    for nid, net in nets.items():
        srcs = [f for f in net["fixed"] if f in SOURCES]
        if "PSU" in srcs and "AFG" in srcs:
            issues.append(Issue("SRC_TOGETHER", "error", {"net": nid}, where(nid, ["PSU", "AFG"])))
        if len(srcs) >= 2 and set(srcs) != {"PSU", "AFG"}:
            issues.append(Issue("SUPPLIES_TOGETHER", "error", {"sources": [LABEL[s] for s in srcs], "net": nid},
                                where(nid, srcs)))
        if "GND" in net["fixed"]:
            for s in srcs:
                issues.append(Issue("SRC_SHORT_GND", "error", {"source": LABEL[s], "net": nid}, where(nid, [s, "GND"])))
        outs = [(r, p, c) for r, p, c in pins_on[nid] if ctype(c) == "opamp" and p == "OUT"]
        for s in srcs:
            for r, p, c in outs:
                issues.append(Issue("SRC_ON_OPAMP_OUTPUT", "error", {"source": LABEL[s], "ref": r, "part": label(c), "net": nid},
                                    where(nid, [s], [r], [f"{r}.OUT"])))
        if len(outs) >= 2:
            issues.append(Issue("OPAMP_OUTPUTS_TOGETHER", "error", {"refs": [r for r, _, _ in outs], "net": nid},
                                where(nid, refs=[r for r, _, _ in outs], pins=[f"{r}.OUT" for r, _, _ in outs])))
        for va, own in (("VA+", "V+"), ("VA-", "V-")):
            if va in net["fixed"]:
                others = [(r, p, c) for r, p, c in pins_on[nid] if not (ctype(c) == "opamp" and p == own)]
                extra = [f for f in net["fixed"] if f not in (va, "GND") and f not in SOURCES]
                for r, p, c in others:
                    issues.append(Issue("VA_MISUSE", "error", {"net": nid, "ref": r}, where(nid, [va], [r], [f"{r}.{p}"])))
                for f in extra:
                    issues.append(Issue("VA_MISUSE", "error", {"net": nid, "ref": f}, where(nid, [va, f])))
    for el in netlist["elements"]:
        if ctype(el["component"]) != "opamp":
            continue
        for pin, va in (("V+", "VA+"), ("V-", "VA-")):
            net = el["pins"].get(pin)
            if not net or va not in nets[net]["fixed"]:
                issues.append(Issue("OPAMP_SUPPLY", "error", {"ref": el["ref"], "part": label(el["component"])},
                                    {"parts": [el["ref"]], "pins": [f"{el['ref']}.V+", f"{el['ref']}.V-"],
                                     "header": ["H.VA+", "H.VA-"]}))
                break
    amm = {f: nid for nid, n in nets.items() for f in n["fixed"] if f in ("A+", "A-")}
    if len(amm) == 1:
        present = next(iter(amm))
        issues.append(Issue("AMM_OPEN", "info", {"present": present, "missing": "A-" if present == "A+" else "A+"},
                            {"instruments": ["ammeter"], "header": [HEADER[present]]}))
    elif len(amm) == 2:
        a, b = amm["A+"], amm["A-"]
        if a == b:
            issues.append(Issue("AMM_SAME_NET", "warning", {"net": a}, where(a, ["A+", "A-"])))
        else:
            kind = lambda n: [s for s in nets[n]["fixed"] if s in SOURCES] or (["GND"] if "GND" in nets[n]["fixed"] else [])
            ka, kb = kind(a), kind(b)
            if ka and kb and (set(ka) & set(SOURCES) or set(kb) & set(SOURCES)):
                issues.append(Issue("AMM_ACROSS_SOURCE", "error", {"source": LABEL[ka[0]], "other": LABEL[kb[0]]},
                                    {"nets": [a, b], "instruments": ["ammeter"], "header": ["H.A+", "H.A-"]}))
    # floating groups: nodes joined through parts (and the ammeter) with no ground or source among them
    parent = {n: n for n in nets}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for el in netlist["elements"]:
        ns = [n for n in el["pins"].values() if n]
        for n in ns[1:]:
            parent[find(n)] = find(ns[0])
    if len(amm) == 2:
        parent[find(amm["A+"])] = find(amm["A-"])
    groups = defaultdict(list)
    for n in nets:
        groups[find(n)].append(n)
    for members in groups.values():
        anchored = any("GND" in nets[n]["fixed"] or set(nets[n]["fixed"]) & set(SOURCES) for n in members)
        if not anchored and any(pins_on[n] for n in members):
            for n in members:
                issues.append(Issue("NET_FLOATING", "warning", {"net": n}, {"nets": [n]}))
    for nid, net in nets.items():
        if len(pins_on[nid]) + len(net["fixed"]) == 1:
            issues.append(Issue("NET_SINGLE", "info", {"net": nid}, {"nets": [nid], "header": [HEADER[f] for f in net["fixed"] if f in HEADER]}))
    return issues
