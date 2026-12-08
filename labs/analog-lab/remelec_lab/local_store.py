"""SQLite-backed session state and activity for local development."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class LocalStore:
    def __init__(self, path):
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, state TEXT NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, session TEXT NOT NULL, event TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS limits (
                    key TEXT PRIMARY KEY, value INTEGER NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activity (
                    id INTEGER PRIMARY KEY, session TEXT NOT NULL, kind TEXT NOT NULL,
                    at REAL NOT NULL, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS circuits (
                    hash TEXT PRIMARY KEY, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS local_station (
                    id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, sid):
        with self.connect() as db:
            row = db.execute("SELECT state FROM sessions WHERE id = ? AND expires > ?", (sid, time.time())).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, sid, state, ttl=4 * 3600):
        with self.connect() as db:
            db.execute("INSERT INTO sessions VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                       "state = excluded.state, expires = MIN(sessions.expires, excluded.expires)",
                       (sid, json.dumps(state), time.time() + ttl))

    def delete(self, sid):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            db.execute("DELETE FROM events WHERE session = ?", (sid,))

    def _increment(self, key, ttl):
        now = time.time()
        with self.connect() as db:
            db.execute("DELETE FROM limits WHERE expires <= ?", (now,))
            db.execute("INSERT INTO limits VALUES (?, 1, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = value + 1", (key, now + ttl))
            return db.execute("SELECT value FROM limits WHERE key = ?", (key,)).fetchone()[0]

    def allow(self, sid, kind, per_second):
        return self._increment(f"rate:{sid}:{kind}:{int(time.time())}", 2) <= per_second

    def once_every(self, sid, kind, seconds):
        return self._increment(f"once:{sid}:{kind}", seconds) == 1

    def push_event(self, sid, event):
        with self.connect() as db:
            db.execute("INSERT INTO events(session, event) VALUES (?, ?)", (sid, json.dumps(event)))
            db.execute("DELETE FROM events WHERE session = ? AND id NOT IN "
                       "(SELECT id FROM events WHERE session = ? ORDER BY id DESC LIMIT 100)", (sid, sid))

    def events(self, sid):
        with self.connect() as db:
            rows = db.execute("SELECT event FROM events WHERE session = ? ORDER BY id", (sid,)).fetchall()
        return [json.loads(row[0]) for row in rows]


class LocalLog:
    def __init__(self, store):
        self.store = store

    def _record(self, sid, kind, data):
        with self.store.connect() as db:
            db.execute("INSERT INTO activity(session, kind, at, data) VALUES (?, ?, ?, ?)",
                       (sid, kind, time.time(), json.dumps(data)))

    def session_start(self, sid, user, practice, mode, station=None, inventory_version=None):
        self._record(sid, "session_start", {"practice": practice, "mode": mode, "station": station})

    def session_end(self, sid, how):
        self._record(sid, "session_end", {"how": how})

    def action(self, sid, kind, mode, **fields):
        self._record(sid, kind, {"mode": mode, **fields})

    def circuit(self, breadboard, netlist, report, plan=None):
        if report:
            with self.store.connect() as db:
                db.execute("INSERT OR IGNORE INTO circuits VALUES (?, ?)",
                           (report["netlist_hash"], json.dumps({"breadboard": breadboard, "netlist": netlist,
                                                                "report": report, "plan": plan})))

    def station_event(self, sid, station, event):
        self._record(sid, "station_event", {"station": station, "event": event})

    def recent_sessions(self, limit=50):
        with self.store.connect() as db:
            rows = db.execute("SELECT session, at, data FROM activity WHERE kind = 'session_start' "
                              "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"_id": sid, "start": at, **json.loads(data)} for sid, at, data in rows]

    def refusals_by_code(self, days=30):
        with self.store.connect() as db:
            rows = db.execute("SELECT data FROM activity WHERE at >= ?", (time.time() - days * 86400,)).fetchall()
        counts = {}
        for (raw,) in rows:
            data = json.loads(raw)
            if data.get("verdict") == "refused":
                for code in data.get("codes", []):
                    counts[code] = counts.get(code, 0) + 1
        return [{"_id": code, "n": count} for code, count in sorted(counts.items(), key=lambda item: -item[1])]
