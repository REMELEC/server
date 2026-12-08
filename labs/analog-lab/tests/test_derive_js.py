"""The browser's derivation (static/js/derive.js) gives the same netlist as the server's on every vector (T4.4 U6)."""
import json
import random
import shutil
import subprocess

import pytest

from conftest import EXPERIMENT, RESOURCES
from remelec.derive import derive

JS = EXPERIMENT / "remelec_lab" / "static" / "js" / "derive.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def js_derive(docs):
    script = f"import {{ derive }} from {json.dumps(JS.as_uri())};\n" \
             "let input=''; process.stdin.on('data', d => input += d); process.stdin.on('end', () => {" \
             " console.log(JSON.stringify(JSON.parse(input).map(derive))); });"
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(docs), capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def comparable(nl):
    return {"nets": nl["nets"], "elements": nl["elements"]}


def random_board(rng, n_parts=4, n_wires=6):
    holes = [f"{r}{c}" for r in "abcdefghij" for c in range(1, 31)] + [f"r{x}{c}" for x in "ab" for c in range(1, 31)]
    header = ["H.GND1", "H.GND2", "H.PSU", "H.VA+", "H.VA-", "H.AFG", "H.CH1", "H.CH2", "H.A+", "H.A-"]
    rng.shuffle(holes)
    parts = [{"ref": f"R{k + 1}", "component": "R_1k", "legs": {"1": holes.pop(), "2": holes.pop()}} for k in range(n_parts)]
    wires = [{"from": rng.choice([holes.pop(), rng.choice(header)]), "to": rng.choice([holes.pop(), rng.choice(header)])} for _ in range(n_wires)]
    return {"schema": "remelec.breadboard/1", "board": "remelec-bb30", "parts": parts, "wires": wires,
            "sources": {"psu": {"enabled": False}, "afg": {"enabled": False}}}


def test_js_matches_python():
    docs = [json.loads((RESOURCES / "practices" / "p2-rc-lowpass" / "start.breadboard.json").read_text())]
    docs += [json.loads(p.read_text()) for p in sorted((RESOURCES / "practices").glob("*/start.breadboard.json"))]
    rng = random.Random(4)
    docs += [random_board(rng) for _ in range(40)]
    for doc, js in zip(docs, js_derive(docs)):
        assert comparable(js) == comparable(derive(doc))
