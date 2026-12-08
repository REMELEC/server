"""T4.3 L3: anonymised export of a course's log."""
import csv
import json
from datetime import datetime, timedelta, timezone

import mongomock

from remelec_lab.export_log import collect, write
from remelec_lab.log import LabLog


def test_export_is_anonymous_and_complete(tmp_path):
    db = mongomock.MongoClient().db
    log = LabLog(db, key="server-secret")
    base = datetime(2026, 10, 5, 9, 30, tzinfo=timezone.utc)
    for i, user in enumerate(["ana@uni", "bea@uni", "ana@uni", "carl@uni"]):
        sid = f"lde-session-{i}"
        log.session_start(sid, user, "p1-ohm", "sim")
        db.remelec_sessions.update_one({"_id": sid}, {"$set": {"start": base + timedelta(days=i),
                                                                "end": base + timedelta(days=i, minutes=20)}})
        log.action(sid, "apply", "sim", verdict="ok", codes=[], netlist_hash=f"h{i % 2}")
        db.remelec_actions.update_one({"session": sid}, {"$set": {"at": base + timedelta(days=i, seconds=90)}})
        log.circuit({"parts": []}, {"nets": []}, {"netlist_hash": f"h{i % 2}", "verdict": "ok"})
    log.session_start("other", "dan@uni", "p3-inverting-amp", "sim")       # another practice: not exported

    sess, acts, circuits, n = collect(db, ["p1-ohm"], base - timedelta(days=1), base + timedelta(days=30), seed=1)
    assert n == 3 and len(sess) == 4 and len(acts) == 4 and {c["netlist_hash"] for c in circuits} == {"h0", "h1"}
    assert sess[0]["student"] == sess[2]["student"] != sess[1]["student"]     # the same student keeps one number
    assert {s["day"] for s in sess} == {"2026-10-05", "2026-10-06", "2026-10-07", "2026-10-08"}
    assert all(s["duration_s"] == 1200 for s in sess) and all(a["t_s"] == 90.0 for a in acts)

    out = tmp_path / "export"
    write(out, sess, acts, circuits, n, {"practices": ["p1-ohm"]})
    text = "".join(p.read_text() for p in out.iterdir())
    pseudonym = log.pseudonym("ana@uni")
    for secret in ("ana@uni", "bea@uni", pseudonym, "lde-session-0", "09:30"):
        assert secret not in text                                           # no user, pseudonym, id or time of day
    rows = list(csv.DictReader(open(out / "sessions.csv")))
    assert rows[0]["student"].startswith("S") and rows[0]["session"] == "X0001"
    assert json.loads((out / "actions.json").read_text())[0]["session"].startswith("X")
