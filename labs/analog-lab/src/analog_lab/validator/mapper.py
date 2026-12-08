"""Stage 4 of the validator: map a netlist onto one station (T4.5). Real mode only.

Parts go to inventory elements of the same library part; nets to buses (GND to the ground bus; VA+- to none, they
are hard-wired to the op amp boards); the result is a station plan (remelec.station-plan/1). Among valid mappings,
the one closest to the previous plan is kept, so that an edit moves as few relays as possible.
"""
from ..derive import INSTRUMENT_TERMINALS, canonical_hash, element_terminals, plan_connections
from . import firmware_rules
from .report import Issue

MAX_COILS = 60
RANGE_RELAY = 1          # ammeter range relay of ACQ, energised at power-up (high range)


def _elements_by_part(inventory):
    out = {}
    for pos, p in sorted(inventory["positions"].items()):
        if p["variant"] == "A":
            out.setdefault(p["op_amp"], []).append({"position": pos, "slot": "op_amp"})
        elif p["variant"] == "P":
            for k, el in enumerate(p["elements"]):
                out.setdefault(el["component"], []).append({"position": pos, "slot": k})
    return out


def _previous_attachment_buses(previous, inventory):
    """(ref, pin) or header name -> bus, from the previous plan's connections."""
    if not previous:
        return {}
    by_conn = {}
    for c in previous["connections"]:
        pos, term, bus = c.split(":")
        by_conn[(pos, term)] = int(bus)
    out = {}
    for ref, where in previous["elements"].items():
        try:
            terms = element_terminals(inventory, where)
        except (KeyError, IndexError):
            continue
        for pin, term in terms.items():
            if (where["position"], term) in by_conn:
                out[(ref, pin)] = by_conn[(where["position"], term)]
    for name, term in INSTRUMENT_TERMINALS.items():
        pos, t = term.split(":")
        if (pos, t) in by_conn:
            out[name] = by_conn[(pos, t)]
    return out


def map_netlist(netlist, inventory, library, previous=None):
    """Returns (issues, plan or None)."""
    issues = []
    label = lambda comp: library.get(comp, {}).get("label", comp)
    available = _elements_by_part(inventory)
    taken, elements = set(), {}
    prev_el = (previous or {}).get("elements", {})
    wanted = {}
    for el in netlist["elements"]:
        wanted.setdefault(el["component"], []).append(el)
    for comp, els in wanted.items():
        pool = available.get(comp, [])
        if len(els) > len(pool):
            issues.append(Issue("MAP_PART_UNAVAILABLE", "error", {"available": len(pool), "part": label(comp), "used": len(els)},
                                {"parts": [e["ref"] for e in els]}))
            continue
        # keep previous assignments first, then the free elements in board order
        for el in sorted(els, key=lambda e: e["ref"] not in prev_el):
            prev = prev_el.get(el["ref"])
            choice = prev if prev in pool and (prev["position"], str(prev["slot"])) not in taken else \
                next(w for w in pool if (w["position"], str(w["slot"])) not in taken)
            taken.add((choice["position"], str(choice["slot"])))
            elements[el["ref"]] = choice
    if issues:
        return issues, None

    ground_bus = inventory.get("ground_bus")
    nets = {n["id"]: n for n in netlist["nets"]}
    need_bus = []
    pins_on = {}
    for el in netlist["elements"]:
        for pin, net in el["pins"].items():
            if net:
                pins_on.setdefault(net, []).append((el["ref"], pin))
    for nid, n in nets.items():
        if "VA+" in n["fixed"] or "VA-" in n["fixed"]:
            continue                                   # hard-wired to the op amps, no bus
        if nid == "GND":
            if ground_bus is None:
                issues.append(Issue("MAP_GND_UNAVAILABLE", "error", {}, {"header": ["H.GND1", "H.GND2", "H.GND3", "H.GND4"], "nets": ["GND"]}))
            continue
        relevant = [p for p in pins_on.get(nid, []) if p[1] not in ("V+", "V-")] or \
            [f for f in n["fixed"] if f in INSTRUMENT_TERMINALS]
        if relevant:
            need_bus.append(nid)
    free = [b for b in range(1, 11) if b != ground_bus]
    if len(need_bus) > len(free):
        issues.append(Issue("MAP_TOO_MANY_NETS", "error", {"nets": len(need_bus), "limit": len(free)}, {"nets": need_bus}))
    if issues:
        return issues, None

    prev_bus = _previous_attachment_buses(previous, inventory)
    buses, used = {}, set()
    if "GND" in nets and ground_bus is not None:
        buses["GND"] = ground_bus
    for nid in need_bus:
        attachments = pins_on.get(nid, []) + [f for f in nets[nid]["fixed"] if f in INSTRUMENT_TERMINALS]
        votes = {}
        for a in attachments:
            b = prev_bus.get(a)
            if b in free and b not in used:
                votes[b] = votes.get(b, 0) + 1
        if votes:
            bus = max(sorted(votes), key=lambda b: votes[b])
        else:
            bus = next(b for b in free if b not in used)
        buses[nid] = bus
        used.add(bus)

    plan = {"schema": "remelec.station-plan/1", "station_id": inventory["station_id"],
            "inventory_version": inventory["version"], "netlist_hash": canonical_hash(netlist),
            "buses": buses, "elements": elements, "connections": [], "sources": netlist["sources"]}
    if "ranges" in netlist:
        plan["ranges"] = netlist["ranges"]
    plan["connections"] = sorted(plan_connections(netlist, inventory, plan))
    coils = len(plan["connections"]) + RANGE_RELAY
    if coils > MAX_COILS:
        issues.append(Issue("MAP_TOO_MANY_RELAYS", "error", {"coils": coils, "limit": MAX_COILS}))
        return issues, None
    # V4: last line before the station: the firmware's own rules (they should never fire after the stages above)
    present = {int(p) for p in inventory.get("positions", {})} | {0, 1}
    rule, detail = firmware_rules.check(plan["connections"], present, ground_bus, RANGE_RELAY)
    if rule != "ok":
        issues.append(Issue("MAP_FIRMWARE_RULE", "error", {"rule": rule, "detail": detail}))
        return issues, None
    return issues, plan
