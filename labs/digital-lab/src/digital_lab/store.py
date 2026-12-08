"""Small isolated SQLite store for standalone circuit sessions and contract records."""

import json
import os
import secrets
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path


class LocalStore:
    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            self.path = str(Path(self.path).expanduser().absolute())
            _create_private_directories(Path(self.path).parent)
            self._uri = False
            self._anchor = None
            try:
                descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(descriptor)
        else:
            self.path = f"file:remelec_digital_{id(self)}?mode=memory&cache=shared"
            self._uri = True
            self._anchor = sqlite3.connect(self.path, uri=True, timeout=5)
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    actor_id TEXT,
                    context_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS circuits (
                    session_id TEXT PRIMARY KEY REFERENCES sessions(session_id) ON DELETE CASCADE,
                    circuit_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activities (
                    activity_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    occurred_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS activities_by_session
                    ON activities(session_id, occurred_at);
                CREATE TABLE IF NOT EXISTS results (
                    result_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS results_by_session
                    ON results(session_id, created_at);
            """)
    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, uri=self._uri, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def check(self):
        with self._connect() as connection:
            connection.execute("SELECT 1").fetchone()

    def load_or_create_secret(self):
        if self._uri:
            return secrets.token_bytes(48)
        secret_path = Path(self.path).expanduser().resolve().with_name(
            Path(self.path).name + ".secret"
        )
        try:
            descriptor = os.open(secret_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if stat.S_IMODE(secret_path.stat().st_mode) & 0o077:
                raise ValueError(f"El secreto existente {secret_path} debe tener permisos privados (0600).")
            secret = secret_path.read_bytes()
        else:
            secret = secrets.token_bytes(48)
            with os.fdopen(descriptor, "wb") as secret_file:
                secret_file.write(secret)
        if len(secret) < 32:
            raise ValueError(f"El secreto de sesión {secret_path} debe tener al menos 32 bytes.")
        return secret

    def ensure_session(self, session_id, created_at):
        with self._connect() as connection:
            connection.execute(
                """INSERT OR IGNORE INTO sessions
                   (session_id, created_at, status, actor_id, context_json)
                   VALUES (?, ?, 'active', NULL, '{}')""",
                (session_id, created_at),
            )
            row = connection.execute(
                "SELECT session_id, created_at, status, actor_id, context_json FROM sessions WHERE session_id=?",
                (session_id,),
            ).fetchone()
            return self._session(row)

    @staticmethod
    def _session(row):
        return {
            "schema_version": "1.0",
            "session_id": row["session_id"],
            "laboratory_id": "remelec-digital",
            "status": row["status"],
            "created_at": row["created_at"],
            **({"actor_id": row["actor_id"]} if row["actor_id"] else {}),
            "context": json.loads(row["context_json"]),
            "metadata": {"storage": "standalone"},
        }

    def get_circuit(self, session_id):
        with self._connect() as connection:
            row = connection.execute("SELECT circuit_json FROM circuits WHERE session_id=?",
                                     (session_id,)).fetchone()
        return json.loads(row["circuit_json"]) if row else {
            "schema_version": "1.0", "nodes": [], "connections": []
        }

    def save_circuit(self, session_id, circuit, updated_at):
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO circuits (session_id, circuit_json, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(session_id) DO UPDATE SET
                   circuit_json=excluded.circuit_json, updated_at=excluded.updated_at""",
                (session_id, json.dumps(circuit, separators=(",", ":"), sort_keys=True), updated_at),
            )

    def add_activity(self, activity):
        with self._connect() as connection:
            connection.execute("INSERT INTO activities VALUES (?, ?, ?, ?)",
                               (activity["activity_id"], activity["session_id"],
                                activity["occurred_at"],
                                json.dumps(activity, separators=(",", ":"), sort_keys=True)))

    def list_activities(self, session_id):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM activities WHERE session_id=? ORDER BY occurred_at, activity_id",
                (session_id,),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def add_result(self, result):
        with self._connect() as connection:
            connection.execute("INSERT INTO results VALUES (?, ?, ?, ?)",
                               (result["result_id"], result["session_id"], result["created_at"],
                                json.dumps(result, separators=(",", ":"), sort_keys=True)))

    def list_results(self, session_id):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM results WHERE session_id=? ORDER BY created_at, result_id",
                (session_id,),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]


def _create_private_directories(target):
    missing = []
    current = target
    while not current.exists():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    if current.exists() and not current.is_dir():
        raise NotADirectoryError(current)
    for directory in reversed(missing):
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            if not directory.is_dir():
                raise NotADirectoryError(directory)
