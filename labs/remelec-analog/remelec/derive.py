"""Breadboard document -> netlist, and station plan -> relay connections.

Same rules as the reference implementation of T4.2 (WP4-firmware-server-interface/T4.2-api/netlist_ref.py); the
tests run both on the same vectors. The web client has a JavaScript port (lab/static/js/derive.js) tested on them too.

Board remelec-bb30: columns 1-30. Holes a-e of a column form one strip, f-j another. Rails ra and rb run along the
top, one strip each. Header pins are fixed nodes; the four GND pins are one node.
"""
import hashlib
import json

FIXED = {"H.GND1": "GND", "H.GND2": "GND", "H.GND3": "GND", "H.GND4": "GND", "H.PSU": "PSU", "H.VA+": "VA+",
         "H.VA-": "VA-", "H.AFG": "AFG", "H.CH1": "CH1", "H.CH2": "CH2", "H.A+": "A+", "H.A-": "A-"}
INSTRUMENT_TERMINALS = {"PSU": "1:PSU_OUT", "AFG": "1:AFG_OUT", "CH1": "0:TCH1", "CH2": "0:TCH2",
                        "A+": "0:TIP", "A-": "0:TIM"}
OPAMP_TERMINALS = {"IN-": "T1", "IN+": "T2", "OUT": "T3"}     # variant A wiring; V+ and V- hard-wired to VA+-


def strip(endpoint):
    """Node of a hole or header pin, and its canonical order key."""
    if endpoint in FIXED:
        name = FIXED[endpoint]
        return "fixed:" + name, (2, 0, name)
    if endpoint.startswith("r"):
        rail = endpoint[:2]
        return "rail:" + rail, (1, 0, rail)
    row, col = endpoint[0], int(endpoint[1:])
    half = "top" if row in "abcde" else "bottom"
    return f"col:{col}:{half}", (0, col, 0 if half == "top" else 1)


def first_hole(node):
    kind, *rest = node.split(":")
    if kind == "col":
        return ("a" if rest[1] == "top" else "f") + rest[0]
    if kind == "rail":
        return rest[0] + "1"
    return None


def canonical_hash(doc):
    return "sha256:" + hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def derive(breadboard):
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    order = {}

    def node(endpoint):
        n, key = strip(endpoint)
        order[n] = key
        find(n)
        return n

    for w in breadboard["wires"]:
        union(node(w["from"]), node(w["to"]))
    pin_node = {}
    for p in breadboard["parts"]:
        for pin, hole in p["legs"].items():
            pin_node[(p["ref"], pin)] = node(hole)

    groups = {}
    for n in order:
        groups.setdefault(find(n), []).append(n)
    attach = {}
    for (ref, pin), n in pin_node.items():
        attach.setdefault(find(n), []).append((ref, pin))
    nets, names = [], {}
    for root, members in sorted(groups.items(), key=lambda kv: min(order[m] for m in kv[1])):
        fixed = sorted({m.split(":", 1)[1] for m in members if m.startswith("fixed:")})
        pins = attach.get(root, [])
        if len(pins) + len(fixed) < 2 and not fixed:
            continue
        holes = sorted((h for h in (first_hole(m) for m in members) if h), key=lambda h: strip(h)[1])
        nets.append({"root": root, "fixed": fixed, "holes": holes})
    k = 0
    for net in nets:
        if "GND" in net["fixed"]:
            net["id"] = "GND"
        else:
            k += 1
            net["id"] = f"N{k}"
        names[net["root"]] = net["id"]
    elements = [{"ref": p["ref"], "component": p["component"],
                 "pins": {pin: names.get(find(pin_node[(p["ref"], pin)])) for pin in p["legs"]}}
                for p in breadboard["parts"]]
    out = {"schema": "remelec.netlist/1", "breadboard_hash": canonical_hash(breadboard),
           "nets": [{"id": n["id"], "fixed": n["fixed"], "holes": n["holes"]} for n in nets],
           "elements": elements, "sources": breadboard["sources"]}
    if "ranges" in breadboard:
        out["ranges"] = breadboard["ranges"]
    return out


def element_terminals(inventory, where):
    """Pin -> terminal of the inventory element at {position, slot}."""
    if where["slot"] == "op_amp":
        return dict(OPAMP_TERMINALS)
    return dict(inventory["positions"][where["position"]]["elements"][where["slot"]]["pins"])


def plan_connections(netlist, inventory, plan):
    """Relay connections a station plan must hold, from its netlist, the inventory and the plan's assignments."""
    want = set()
    for net in netlist["nets"]:
        for f in net["fixed"]:
            if f in INSTRUMENT_TERMINALS:
                want.add(f"{INSTRUMENT_TERMINALS[f]}:{plan['buses'][net['id']]}")
    for el in netlist["elements"]:
        where = plan["elements"][el["ref"]]
        terminals = element_terminals(inventory, where)
        for pin, net in el["pins"].items():
            if net is None or pin not in terminals:
                continue
            want.add(f"{where['position']}:{terminals[pin]}:{plan['buses'][net]}")
    return want
