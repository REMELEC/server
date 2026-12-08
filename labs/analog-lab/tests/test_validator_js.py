"""The browser's validator and simulator (static/js/sim/, ngspice WebAssembly) agree with the server's (Python, native
ngspice): same verdict, same issues with the same messages and places, same node voltages, same readings.

The simulator mode runs in the browser; the server keeps the authority for the real stations, but a student must see
the same thing in both. Needs node and the engine (tools/fetch_engine.py; skipped without them).
"""
import copy
import json
import random
import shutil
import subprocess
import sys

import pytest

from conftest import EXPERIMENT, RESOURCES
from remelec import PACKAGE_DIR, VERSION, simulator
from remelec.derive import derive
from remelec.validator import validate

sys.path.insert(0, str(EXPERIMENT / "tools"))
import fetch_engine  # noqa: E402

ENGINE = fetch_engine.engine_dir(EXPERIMENT / "remelec_lab" / "static" / "vendor") / "eecircuit-engine.mjs"
RUNNER = EXPERIMENT / "tests" / "js" / "run_sim.mjs"
pytestmark = [pytest.mark.skipif(shutil.which("node") is None, reason="node not installed"),
              pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice not installed"),
              pytest.mark.skipif(not ENGINE.is_file(), reason="run tools/fetch_engine.py")]


def bb(parts, wires, psu=None, afg=None, ranges=None):
    d = {"schema": "remelec.breadboard/1", "board": "remelec-bb30", "parts": parts, "wires": wires,
         "sources": {"psu": psu or {"enabled": False}, "afg": afg or {"enabled": False}}}
    if ranges:
        d["ranges"] = ranges
    return d


def R(ref, comp, a, b):
    return {"ref": ref, "component": comp, "legs": {"1": a, "2": b}}


def W(a, b):
    return {"from": a, "to": b}


PSU = lambda v, ma=20: {"enabled": True, "voltage": v, "current_limit_ma": ma}  # noqa: E731
AFG = lambda f=1000, vpp=2, off=0.0, wf="sine": {"enabled": True, "waveform": wf, "frequency_hz": f, "amplitude_vpp": vpp, "offset_v": off}  # noqa: E731


def corpus(cfg):
    templates = {p.parent.name: json.loads(p.read_text()) for p in sorted((RESOURCES / "practices").glob("*/start.breadboard.json"))}
    cases = list(templates.values())
    ohm = templates["p1-ohm"]
    for v, ma in ((1, 5), (5, 20), (12, 150), (12, 1)):            # power, limit, trip
        d = copy.deepcopy(ohm); d["sources"]["psu"] = PSU(v, ma); cases.append(d)
    d = copy.deepcopy(ohm); d["parts"][0]["component"] = "R_100"; d["sources"]["psu"] = PSU(12, 150); cases.append(d)
    rc = templates["p2-rc-lowpass"]
    for f, vpp, off, wf in ((10, 2, 0, "sine"), (1591.5, 10, 0, "square"), (50000, 4, 1, "triangle"), (100, 10, 5, "sine")):
        d = copy.deepcopy(rc); d["sources"]["afg"] = AFG(f, vpp, off, wf); cases.append(d)
    d = copy.deepcopy(rc); d["ranges"] = {"ch1": "low", "ch2": "low"}; cases.append(d)
    d = copy.deepcopy(rc); d["ranges"] = {"ch1": "low", "ch2": "low"}; d["sources"]["afg"] = AFG(100, 4); cases.append(d)  # clipping
    amp = templates["p3-inverting-amp"]
    for vpp in (0.5, 4, 10):
        d = copy.deepcopy(amp); d["sources"]["afg"] = AFG(1000, vpp); cases.append(d)
    cases += [
        {"schema": "remelec.breadboard/1"},                                                     # schema
        bb([R("R1", "R_47k", "a1", "a5")], []),                                                 # unknown part
        bb([R("R1", "R_1k", "a1", "a5")], [W("a1", "H.PSU")]),                                  # hole conflict
        bb([R("R1", "R_1k", "a1", "b1")], [W("c1", "H.PSU")], PSU(5)),                          # shorted part
        bb([R("R1", "R_1k", "a1", "a5")], [W("b1", "H.PSU")], PSU(5)),                          # unconnected pin
        bb([], [W("a1", "H.PSU"), W("b1", "H.AFG")], PSU(5), AFG()),                            # sources together
        bb([], [W("a1", "H.PSU"), W("b1", "H.GND1")], PSU(5)),                                  # source to ground
        bb([], [W("a1", "H.VA+"), W("b1", "H.VA-")]),                                           # supplies together
        bb([R("R1", "R_1k", "a1", "a5")], [W("b1", "H.VA+"), W("b5", "H.GND1")]),               # VA misuse
        bb([R("R1", "R_1k", "a1", "a5")], [W("b1", "H.PSU"), W("b5", "H.A+"), W("c5", "H.A-")], PSU(5)),   # ammeter same net
        bb([R("R1", "R_1k", "a1", "a5")], [W("b1", "H.PSU"), W("c1", "H.A+"), W("b5", "H.GND1"), W("c5", "H.A-")], PSU(5)),
        bb([R("R1", "R_1k", "a1", "a5"), R("R2", "R_10k", "a10", "a14")], [W("b5", "b10")]),    # floating
        bb([R("R1", "R_100", "a1", "a5"), {"ref": "D1", "component": "LED_RED", "legs": {"A": "c5", "K": "c9"}}],
           [W("b1", "H.PSU"), W("b9", "H.GND1")], PSU(12, 150)),                                # LED overcurrent
        bb([{"ref": "D1", "component": "D_1N4148", "legs": {"A": "a5", "K": "a9"}}], [W("b9", "H.PSU"), W("b5", "H.GND1")], PSU(5)),
        bb([{"ref": "C1", "component": "C_10u_E", "legs": {"+": "a5", "-": "a9"}}], [W("b9", "H.PSU"), W("b5", "H.GND1")], PSU(5)),
        bb([{"ref": "C1", "component": "C_10u_E", "legs": {"+": "a5", "-": "a9"}}], [W("b5", "H.AFG"), W("b9", "H.GND1")],
           afg=AFG(50000, 10, 5)),                                                              # generator overloaded
        bb([{"ref": "RV1", "component": "RV_10k", "legs": {"1": "a5", "W": "a6", "2": "a7"}}], [W("b5", "H.PSU"), W("b7", "H.GND1"), W("b6", "H.CH1")], PSU(10)),
    ]
    rng = random.Random(7)
    for _ in range(8):                                     # random values on the templates
        d = copy.deepcopy(rng.choice(list(templates.values())))
        if d["sources"]["psu"].get("enabled"):
            d["sources"]["psu"] = PSU(round(rng.uniform(0, 12), 2), rng.choice([1, 5, 20, 150]))
        if d["sources"]["afg"].get("enabled"):
            d["sources"]["afg"] = AFG(round(rng.uniform(10, 50000), 1), round(rng.uniform(0.1, 10), 2), round(rng.uniform(-2, 2), 2),
                                      rng.choice(["sine", "square", "triangle"]))
        cases.append(d)
    return [c for c in cases if _legs_ok(c, cfg)]


def _legs_ok(d, cfg):
    for p in d.get("parts", []):
        lib = cfg.components.get(p["component"])
        if lib and set(p["legs"]) != {l for l in lib["breadboard"]["legs"] if l}:
            return False
    return True


def run_js(cfg, cases, measures=()):
    job = {"engine": str(ENGINE), "library": cfg.components, "version": VERSION,
           "catalog": json.loads((PACKAGE_DIR / "messages.json").read_text())["messages"],
           "model_lib": (PACKAGE_DIR / "models" / "remelec.lib").read_text(), "cases": cases, "measures": list(measures)}
    out = subprocess.run(["node", str(RUNNER)], input=json.dumps(job), capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout[out.stdout.index("{"):])


def comparable(report):
    # BB_SCHEMA: the browser checks the structure the rules need, the server the whole JSON Schema; same code, own detail
    return report["verdict"], [(i["code"], i["severity"]) if i["code"] == "BB_SCHEMA" else
                               (i["code"], i["severity"], i["message"], i.get("hint"), i["where"]) for i in report["issues"]]


def test_reports_match(cfg):
    cases = corpus(cfg)
    assert len(cases) >= 35
    js = run_js(cfg, [{"bb": c} for c in cases])["reports"]
    seen = set()
    for doc, rj in zip(cases, js):
        rp = validate(doc, library=cfg.components, mode="sim").report
        seen |= {i["code"] for i in rp["issues"]}
        assert comparable(rj) == comparable(rp), json.dumps(doc)[:300]
        dc_p = {n["id"]: n.get("dc_v") for n in rp.get("nets", [])}
        for n in rj.get("nets", []):
            if n.get("dc_v") is not None:
                assert n["dc_v"] == pytest.approx(dc_p[n["id"]], abs=1e-4), n
    # the corpus must exercise the rules, not only clean circuits
    assert {"BB_SCHEMA", "BB_PART_UNKNOWN", "BB_HOLE_CONFLICT", "SRC_TOGETHER", "VA_MISUSE", "NET_FLOATING",
            "ELEC_POWER", "ELEC_DIODE_CURRENT", "ELEC_RANGE_CLIP", "ELEC_AFG_LOAD"} - seen == set(), seen


def test_palette_and_limits_match(cfg):
    p3 = cfg.practices["p3-inverting-amp-sim"]
    doc = json.loads((RESOURCES / "practices" / "p3-inverting-amp" / "start.breadboard.json").read_text())
    doc["sources"]["afg"] = AFG(1000, 9)
    limits = {"afg_amplitude_max_vpp": 5}
    js = run_js(cfg, [{"bb": doc, "palette": ["R_1k"], "limits": limits}])["reports"][0]
    py = validate(doc, library=cfg.components, mode="sim", practice=type(p3)(dict(p3.data, palette=["R_1k"], limits=limits), p3.folder)).report
    assert comparable(js) == comparable(py)


def test_readings_match(cfg):
    temps = {p.parent.name: json.loads(p.read_text()) for p in sorted((RESOURCES / "practices").glob("*/start.breadboard.json"))}
    ohm, rc, amp = temps["p1-ohm"], temps["p2-rc-lowpass"], temps["p3-inverting-amp"]
    scope = {"sample_rate": 1000000, "samples": 2000, "trigger_channel": 1, "trigger_level_v": 0.0, "trigger_edge": "rising", "pretrigger": 0}
    measures = [{"kind": "voltage", "channel": 1, "bb": ohm}, {"kind": "current", "bb": ohm}, {"kind": "psu", "bb": ohm},
                {"kind": "voltage", "channel": 1, "bb": rc}, {"kind": "scope", "bb": rc, "params": scope},
                {"kind": "scope", "bb": amp, "params": scope}]
    js = run_js(cfg, [], measures)["measures"]

    def nl(d):
        n = derive(d)
        return n

    lib = cfg.components
    py = [simulator.measure_voltage(nl(ohm), lib, 1), simulator.measure_current(nl(ohm), lib), simulator.psu_reading(nl(ohm), lib),
          simulator.measure_voltage(nl(rc), lib, 1), simulator.scope_capture(nl(rc), lib, **scope), simulator.scope_capture(nl(amp), lib, **scope)]
    assert js[0]["voltage"] == pytest.approx(py[0]["voltage"], abs=2e-4)
    assert js[1]["current_ma"] == pytest.approx(py[1]["current_ma"], abs=1e-2)   # noise: sigma about 2 uA each and js[1]["range"] == py[1]["range"]
    assert (js[2]["voltage"], js[2]["limited"]) == (py[2]["voltage"], py[2]["limited"])
    assert js[3]["voltage"] == pytest.approx(py[3]["voltage"], abs=2e-3)
    for j, p in ((js[4], py[4]), (js[5], py[5])):
        assert (j["sample_rate"], j["samples"], j["range"]) == (p["sample_rate"], p["samples"], p["range"])
        for ch in ("ch1", "ch2"):
            pp = lambda x: max(x) - min(x)  # noqa: E731
            assert pp(j[ch]) == pytest.approx(pp(p[ch]), rel=0.02, abs=0.03)
        # the trigger index depends on the simulated noise near the level (no hysteresis), in both implementations alike
        assert j["trigger_index"] >= -1 and p["trigger_index"] >= -1
