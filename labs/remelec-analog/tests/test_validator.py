"""Validator rules, electrical stage and station mapper."""
import copy
import shutil

import pytest

from remelec.validator import validate

needs_spice = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice not installed")


def bb(parts, wires, psu=None, afg=None):
    return {"schema": "remelec.breadboard/1", "board": "remelec-bb30", "parts": parts, "wires": wires,
            "sources": {"psu": psu or {"enabled": False}, "afg": afg or {"enabled": False}}}


R = lambda ref, comp, a, b: {"ref": ref, "component": comp, "legs": {"1": a, "2": b}}
PSU5 = {"enabled": True, "voltage": 5.0, "current_limit_ma": 20}


def codes(outcome):
    return {i["code"] for i in outcome.report["issues"]}


def run(doc, library, mode="sim", **kw):
    return validate(doc, library=library, mode=mode, electrical=kw.pop("electrical", False), **kw)


def test_schema_and_unknown_part(library):
    assert codes(run({"schema": "remelec.breadboard/1"}, library)) == {"BB_SCHEMA"}
    o = run(bb([R("R1", "R_47k", "a1", "a5")], []), library)
    assert "BB_PART_UNKNOWN" in codes(o) and o.report["verdict"] == "refused"


def test_hole_conflict_and_shorted_part(library):
    o = run(bb([R("R1", "R_1k", "a1", "a5")], [{"from": "a1", "to": "H.PSU"}]), library)
    assert "BB_HOLE_CONFLICT" in codes(o)
    o = run(bb([R("R1", "R_1k", "a1", "b1")], [{"from": "c1", "to": "H.PSU"}]), library)
    assert "BB_PART_SHORTED" in codes(o)


def test_unconnected_pin_is_a_warning(library):
    o = run(bb([R("R1", "R_1k", "a1", "a5")], [{"from": "b1", "to": "H.PSU"}], PSU5), library)
    assert "PIN_UNCONNECTED" in codes(o) and o.report["verdict"] == "warnings"
    issue = next(i for i in o.report["issues"] if i["code"] == "PIN_UNCONNECTED")
    assert issue["where"]["pins"] == ["R1.2"] and "R1" in issue["message"]


def test_sources_and_supplies(library):
    o = run(bb([R("R1", "R_1k", "a1", "a5")], [{"from": "H.PSU", "to": "b1"}, {"from": "H.AFG", "to": "c1"}, {"from": "b5", "to": "H.GND1"}]), library)
    assert "SRC_TOGETHER" in codes(o)
    o = run(bb([R("R1", "R_1k", "a1", "a5")], [{"from": "H.PSU", "to": "b1"}, {"from": "H.GND1", "to": "c1"}]), library)
    assert "SRC_SHORT_GND" in codes(o)
    o = run(bb([R("R1", "R_1k", "a1", "a5")], [{"from": "H.VA+", "to": "b1"}, {"from": "b5", "to": "H.GND1"}]), library)
    assert "VA_MISUSE" in codes(o)


def test_opamp_rules(cfg, library):
    tpl = cfg.practices["p3-inverting-amp-sim"].template("start")
    assert run(tpl, library).report["verdict"] == "ok"
    no_supply = copy.deepcopy(tpl)
    no_supply["wires"] = [w for w in no_supply["wires"] if w["to"] != "H.VA+"]
    assert "OPAMP_SUPPLY" in codes(run(no_supply, library))
    afg_on_out = copy.deepcopy(tpl)
    afg_on_out["wires"].append({"from": "H.AFG", "to": "i17"})
    c = codes(run(afg_on_out, library))
    assert "SRC_ON_OPAMP_OUTPUT" in c


def test_ammeter_rules(library):
    base = [R("R1", "R_1k", "a1", "a5")]
    o = run(bb(base, [{"from": "H.PSU", "to": "b1"}, {"from": "H.A+", "to": "c1"}, {"from": "H.A-", "to": "d1"}, {"from": "b5", "to": "H.GND1"}], PSU5), library)
    assert "AMM_SAME_NET" in codes(o)
    o = run(bb(base, [{"from": "H.PSU", "to": "b1"}, {"from": "H.A+", "to": "c1"}, {"from": "H.A-", "to": "H.GND2"}, {"from": "b5", "to": "H.GND1"}], PSU5), library)
    assert "AMM_ACROSS_SOURCE" in codes(o)
    o = run(bb(base, [{"from": "H.PSU", "to": "b1"}, {"from": "H.A+", "to": "c1"}, {"from": "b5", "to": "H.GND1"}], PSU5), library)
    assert "AMM_OPEN" in codes(o)


def test_floating_and_practice_limit(cfg, library):
    o = run(bb([R("R1", "R_1k", "a1", "a5"), R("R2", "R_1k", "a10", "a14")],
               [{"from": "H.PSU", "to": "b1"}, {"from": "b5", "to": "H.GND1"}, {"from": "b10", "to": "b14"}], PSU5), library)
    assert "NET_FLOATING" in codes(o)
    p1 = cfg.practices["p1-ohm-sim"]
    doc = p1.template("start")
    doc["sources"]["psu"]["voltage"] = 11.0
    assert "STRUCT_PRACTICE_LIMIT" in codes(run(doc, library, practice=p1))


def test_palette_of_practice(cfg, library):
    p1 = cfg.practices["p1-ohm-sim"]
    o = run(bb([{"ref": "U1", "component": "U_TL071", "legs": {"IN-": "e16", "IN+": "e17", "V-": "e18", "OUT": "f17", "V+": "f16"}}], []), library, practice=p1)
    assert "BB_PART_UNKNOWN" in codes(o)


@needs_spice
def test_electrical_limits(library):
    led = {"ref": "D1", "component": "LED_RED", "legs": {"A": "b5", "K": "b8"}}
    hot = bb([R("R1", "R_100", "a1", "a5"), led], [{"from": "H.PSU", "to": "b1"}, {"from": "c8", "to": "H.GND1"}],
             {"enabled": True, "voltage": 10.0, "current_limit_ma": 150})
    o = validate(hot, library=library, mode="sim")
    c = codes(o)
    assert "ELEC_DIODE_CURRENT" in c and "ELEC_POWER" in c and o.report["verdict"] == "refused"
    msg = next(i for i in o.report["issues"] if i["code"] == "ELEC_DIODE_CURRENT")["message"]
    assert "D1" in msg and "mA" in msg
    safe = copy.deepcopy(hot)
    safe["parts"][0]["component"] = "R_1k"
    safe["sources"]["psu"]["voltage"] = 5.0
    assert validate(safe, library=library, mode="sim").report["verdict"] == "ok"


@needs_spice
def test_opamp_load_and_psu_limit(library, cfg):
    tpl = cfg.practices["p3-inverting-amp-sim"].template("start")
    heavy = copy.deepcopy(tpl)
    heavy["parts"].append(R("R9", "R_100", "i17", "i25"))          # 100 ohm load on the output
    heavy["wires"].append({"from": "j25", "to": "H.GND3"})
    heavy["sources"]["afg"]["amplitude_vpp"] = 0.5
    assert "ELEC_OPAMP_LOAD" in codes(validate(heavy, library=library, mode="sim"))
    lim = bb([R("R1", "R_100", "a1", "a5")], [{"from": "H.PSU", "to": "b1"}, {"from": "b5", "to": "H.GND1"}],
             {"enabled": True, "voltage": 5.0, "current_limit_ma": 20})
    assert "ELEC_PSU_LIMIT" in codes(validate(lim, library=library, mode="sim"))


def test_mapping_needs_ground_bus(cfg, library, ungrounded, grounded):
    p = cfg.practices["p2-rc-lowpass"]
    tpl = p.template("start")
    o = run(tpl, library, "real", practice=p, inventory=ungrounded)
    assert codes(o) == {"MAP_GND_UNAVAILABLE"} and o.plan is None
    o = run(tpl, library, "real", practice=p, inventory=grounded)
    assert o.report["verdict"] == "ok"
    assert o.plan["connections"] == ["0:TCH1:1", "0:TCH2:2", "1:AFG_OUT:1", "2:T1:1", "2:T2:2", "2:T3:2", "2:T4:10"]
    assert {n["id"]: n.get("bus") for n in o.report["nets"]} == {"N1": 1, "N2": 2, "GND": 10}


def test_mapping_part_count_and_stability(cfg, library, grounded):
    p = cfg.practices["p1-ohm"]
    tpl = p.template("start")
    two = copy.deepcopy(tpl)
    two["parts"].append(R("R2", "R_1k", "a20", "a24"))
    assert "MAP_PART_UNAVAILABLE" in codes(run(two, library, "real", practice=p, inventory=grounded))
    first = run(tpl, library, "real", practice=p, inventory=grounded)
    moved = copy.deepcopy(tpl)        # the same circuit, built in other columns
    moved["parts"][0]["legs"] = {"1": "f20", "2": "f26"}
    moved["wires"] = [{"from": "H.PSU", "to": "j3"}, {"from": "H.A+", "to": "i3"}, {"from": "H.A-", "to": "j20"},
                      {"from": "H.CH1", "to": "i20"}, {"from": "j26", "to": "H.GND1"}]
    second = run(moved, library, "real", practice=p, inventory=grounded, previous_plan=first.plan)
    assert second.plan["connections"] == first.plan["connections"]


def test_mapping_too_many_nets(library, grounded):
    parts = [R(f"R{k}", "R_1k", f"a{k}", f"a{k + 1}") for k in (1, 3)]
    doc = bb(parts, [{"from": "H.PSU", "to": "b1"}], PSU5)
    inv = copy.deepcopy(grounded)
    inv["positions"]["6"] = {"variant": "P", "elements": [{"component": "R_1k", "pins": {"1": "T1", "2": "T2"}}]}
    o = run(doc, library, "real", inventory=inv)
    assert o.plan is not None


@needs_spice
def test_generator_current_is_not_a_false_alarm(cfg, library):
    """The generator's current comes from its internal node: 10 Vpp into the RC filter (about 5 mA) is not a 50 mA
    overload. Found by the browser parity test (test_validator_js)."""
    import json
    from conftest import EXPERIMENT
    doc = json.loads((EXPERIMENT / "practices" / "p2-rc-lowpass" / "start.breadboard.json").read_text())
    doc["sources"]["afg"] = {"enabled": True, "waveform": "sine", "frequency_hz": 100, "amplitude_vpp": 10, "offset_v": 0.0}
    assert "ELEC_AFG_LOAD" not in codes(run(doc, library, electrical=True))
    doc["parts"][0]["component"] = "R_100"                      # 10 V / (49.9 + 100) Ω peak: about 33 mA, still fine
    assert "ELEC_AFG_LOAD" not in codes(run(doc, library, electrical=True))
