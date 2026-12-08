"""Export a course's experiment log, anonymised, for the analyses of T5.5 (T4.3 L3).

    python -m remelec_lab.export_log --practice p1-ohm --practice p2-rc-lowpass \\
        --from 2026-09-01 --to 2027-02-01 --out export/2026-27-fall

A course is a set of practices over a period (the log does not know LDE's groups). In the container:
    docker compose ... exec remelec-lab python -m remelec_lab.export_log ... --out /tmp/export
    docker compose ... cp remelec-lab:/tmp/export ./export

What comes out (CSV and JSON, UTF-8):
  sessions.csv / .json   one row per session: student S001..., practice, mode, station, day, duration, how it ended
  actions.csv / .json    one row per action: session, kind, mode, seconds from the session start, verdict, codes,
                         netlist hash, instrument results (no waveforms)
  circuits.json          the netlists and validator reports of the circuits in the actions (no personal data)
  README.txt             what each field means, the query, the counts

Anonymised, not just pseudonymous:
  - each student gets a number valid only in this export (the log's HMAC pseudonym never leaves the server, so two
    exports cannot be joined and nobody can recompute who it is);
  - no times of day: the session's day, and each action as seconds from the session's start;
  - session ids are renumbered; LDE usernames, IPs and browser data are not in the log to begin with;
  - an export with fewer than MIN_STUDENTS students is refused (small groups are identifiable), unless --allow-small.
Research logging (full actions, no 90-day expiry) applies only to groups with consent (L2): the export takes what the
log holds.
"""
import argparse
import csv
import json
import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

MIN_STUDENTS = 5
ACTION_FIELDS = ["session", "kind", "mode", "t_s", "verdict", "codes", "netlist_hash", "checked_in", "error", "result"]


def _day(dt):
    return dt.astimezone(timezone.utc).date().isoformat() if dt else ""


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def collect(db, practices, start, end, seed=None):
    """The anonymised rows; pure (the tests call it on a mongomock database)."""
    rng = random.Random(seed)
    query = {"practice": {"$in": list(practices)}, "start": {"$gte": start, "$lt": end}}
    sessions = list(db.remelec_sessions.find(query).sort("start", 1))
    users = sorted({s["user"] for s in sessions})
    rng.shuffle(users)                                   # numbering does not follow the pseudonym's order
    student = {u: f"S{i + 1:03d}" for i, u in enumerate(users)}
    sess_rows, sess_id = [], {}
    for i, s in enumerate(sessions):
        sid = f"X{i + 1:04d}"
        sess_id[s["_id"]] = (sid, _aware(s["start"]))
        st, en = _aware(s.get("start")), _aware(s.get("end"))
        sess_rows.append({"session": sid, "student": student[s["user"]], "practice": s["practice"], "mode": s["mode"],
                          "station": s.get("station") or "", "day": _day(st),
                          "duration_s": round((en - st).total_seconds()) if en and st else "",
                          "ended_by": s.get("ended_by") or ""})
    act_rows, hashes = [], set()
    for a in db.remelec_actions.find({"session": {"$in": list(sess_id)}}).sort([("session", 1), ("at", 1)]):
        sid, st = sess_id[a["session"]]
        row = {"session": sid, "kind": a.get("kind"), "mode": a.get("mode"),
               "t_s": round((_aware(a["at"]) - st).total_seconds(), 1) if a.get("at") and st else "",
               "verdict": a.get("verdict", ""), "codes": a.get("codes") or [], "netlist_hash": a.get("netlist_hash", ""),
               "checked_in": a.get("checked_in", ""), "error": a.get("error", ""), "result": a.get("result") or {}}
        if row["netlist_hash"]:
            hashes.add(row["netlist_hash"])
        act_rows.append(row)
    act_rows.sort(key=lambda r: (r["session"], r["t_s"] if r["t_s"] != "" else 0))
    circuits = [{k: c.get(k) for k in ("netlist_hash", "netlist", "report", "plan")}
                for c in db.remelec_circuits.find({"netlist_hash": {"$in": sorted(hashes)}})]
    return sess_rows, act_rows, circuits, len(users)


def write(out, sess_rows, act_rows, circuits, n_students, query):
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "sessions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["session", "student", "practice", "mode", "station", "day", "duration_s", "ended_by"])
        w.writeheader()
        w.writerows(sess_rows)
    with open(out / "actions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ACTION_FIELDS)
        w.writeheader()
        for r in act_rows:
            w.writerow(dict(r, codes=" ".join(r["codes"]), result=json.dumps(r["result"], sort_keys=True) if r["result"] else ""))
    for name, rows in (("sessions", sess_rows), ("actions", act_rows), ("circuits", circuits)):
        (out / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (out / "README.txt").write_text(
        "REMELEC experiment log, anonymised export (T4.3 L3)\n"
        f"query: {json.dumps(query)}\nexported: {datetime.now(timezone.utc).date().isoformat()}\n"
        f"students: {n_students}, sessions: {len(sess_rows)}, actions: {len(act_rows)}, circuits: {len(circuits)}\n\n"
        "student S###: a number valid only in this export. session X####: renumbered.\n"
        "day: date of the session (UTC). duration_s: seconds from start to end. t_s: seconds from the session start.\n"
        "kind: apply, clear, measurement or check events; verdict and codes: the validator's (T4.5 messages.json).\n"
        "netlist_hash: key into circuits.json (netlist, report, station plan).\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--practice", action="append", required=True, help="practice id (repeat for several)")
    ap.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD, included")
    ap.add_argument("--to", dest="end", required=True, help="YYYY-MM-DD, excluded")
    ap.add_argument("--out", required=True)
    ap.add_argument("--allow-small", action="store_true", help=f"allow fewer than {MIN_STUDENTS} students")
    a = ap.parse_args(argv)
    uri = os.environ.get("REMELEC_MONGO_URI")
    if not uri:
        sys.exit("REMELEC_MONGO_URI is not set (run it inside the remelec-lab container)")
    from pymongo import MongoClient
    db = MongoClient(uri).get_default_database()
    start = datetime.fromisoformat(a.start).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(a.end).replace(tzinfo=timezone.utc)
    sess, acts, circuits, n = collect(db, a.practice, start, end)
    if n < MIN_STUDENTS and not a.allow_small:
        sys.exit(f"only {n} students: too few to export anonymously (--allow-small to override, with care)")
    write(Path(a.out), sess, acts, circuits, n, {"practices": a.practice, "from": a.start, "to": a.end})
    print(f"{n} students, {len(sess)} sessions, {len(acts)} actions, {len(circuits)} circuits -> {a.out}")


if __name__ == "__main__":
    main()
