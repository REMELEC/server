"""T4.5 V8: fuzzing and performance of the validator.

Random breadboards (parts of the library on random holes, wires to random holes and header pins, random sources) and
random corruptions of valid documents: the validator must never raise, must always answer a report with a known
verdict, must be deterministic, and must stay fast enough to run on every pause of the student (stages 1, 2 and the
mapper) and on every Apply (with the electrical stage). Seeded: a failure is reproducible.
"""
import copy
import json
import random
import shutil
import time

import pytest

from remelec.validator import validate

HOLES = [f"{r}{c}" for r in "abcdefghij" for c in range(1, 31)] + [f"r{s}{c}" for s in "ab" for c in range(1, 31)]
HEADER = ["H.GND1", "H.GND2", "H.GND3", "H.GND4", "H.PSU", "H.VA+", "H.VA-", "H.AFG", "H.CH1", "H.CH2", "H.A+", "H.A-"]
VERDICTS = {"ok", "warnings", "refused"}


def random_breadboard(rng, library):
    parts = []
    comps = sorted(library)
    for i in range(rng.randint(0, 9)):
        comp = rng.choice(comps)
        pins = library[comp]["pins"]
        prefix = {"R": "R", "C": "C", "D": "D", "L": "D", "Q": "Q", "U": "U", "RV": "RV"}.get(comp.split("_")[0], "X")
        parts.append({"ref": f"{prefix}{i + 1}", "component": comp, "legs": {p: rng.choice(HOLES) for p in pins}})
    wires = [{"from": rng.choice(HOLES + HEADER), "to": rng.choice(HOLES + HEADER)} for _ in range(rng.randint(0, 12))]
    psu = {"enabled": rng.random() < 0.6, "voltage": round(rng.uniform(0, 12), 2), "current_limit_ma": rng.choice([5, 20, 100])}
    afg = {"enabled": rng.random() < 0.4, "waveform": rng.choice(["sine", "square", "triangle"]),
           "frequency_hz": rng.choice([10, 1000, 20000]), "amplitude_vpp": round(rng.uniform(0.1, 10), 2), "offset_v": 0.0}
    return {"schema": "remelec.breadboard/1", "board": "remelec-bb30", "parts": parts, "wires": wires,
            "sources": {"psu": psu, "afg": afg}}


def corrupt(rng, doc):
    """One random structural change: a missing key, a wrong type, a value out of its pattern, garbage."""
    d = copy.deepcopy(doc)
    choice = rng.randrange(7)
    if choice == 0 and d["parts"]:
        d["parts"][0]["legs"] = {"1": "z99"}
    elif choice == 1:
        d["wires"].append({"from": "a1"})
    elif choice == 2:
        d["sources"]["psu"]["voltage"] = "five"
    elif choice == 3:
        d["parts"].append({"ref": "R1" * 40, "component": "R_1k", "legs": {"1": "a1", "2": "a2"}})
    elif choice == 4:
        del d["schema"]
    elif choice == 5:
        d["parts"] = {"not": "a list"}
    else:
        d["wires"] = [{"from": "a1", "to": "a1"}] * 500
    return d


def check(outcome):
    r = outcome.report
    assert r["verdict"] in VERDICTS
    assert isinstance(r["issues"], list)
    for i in r["issues"]:
        assert i["severity"] in ("error", "warning", "info") and i["code"]
    json.dumps(r)                                      # serialisable, as sent to the browser


@pytest.mark.parametrize("mode", ["sim", "real"])
def test_random_breadboards_never_break_the_validator(library, inventory, mode):
    rng = random.Random(8 if mode == "sim" else 9)
    for _ in range(400):
        doc = random_breadboard(rng, library)
        out = validate(doc, library=library, mode=mode, inventory=inventory if mode == "real" else None, electrical=False)
        check(out)
        again = validate(copy.deepcopy(doc), library=library, mode=mode,
                         inventory=inventory if mode == "real" else None, electrical=False)
        assert again.report == out.report                                    # deterministic


def test_corrupted_documents_are_refused_not_raised(library, cfg):
    rng = random.Random(10)
    starts = [p.template(t["id"]) for p in cfg.practices.values() for t in p.data.get("templates", [])]
    assert starts
    for _ in range(300):
        out = validate(corrupt(rng, rng.choice(starts)), library=library, mode="sim", electrical=False)
        check(out)
        assert out.report["verdict"] in VERDICTS


def test_speed_without_the_electrical_stage(library, inventory):
    """What runs on every pause in real mode: stages 1-2 and the mapper. Budget: 20 ms per circuit on average."""
    rng = random.Random(11)
    docs = [random_breadboard(rng, library) for _ in range(200)]
    t0 = time.perf_counter()
    for d in docs:
        validate(d, library=library, mode="real", inventory=inventory, electrical=False)
    per = (time.perf_counter() - t0) / len(docs)
    assert per < 0.020, f"{per * 1000:.1f} ms per circuit"


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice not installed")
def test_speed_with_the_electrical_stage(library, cfg, inventory):
    """What runs on Apply: the templates of every practice with ngspice. Budget: 2 s each."""
    for p in cfg.practices.values():
        for t in p.data.get("templates", []):
            t0 = time.perf_counter()
            out = validate(p.template(t["id"]), library=library, mode="sim", practice=p)
            check(out)
            assert time.perf_counter() - t0 < 2.0, (p.id, t["id"])
