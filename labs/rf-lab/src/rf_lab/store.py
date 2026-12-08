"""Small SQLite store for standalone session, activity and result contracts."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any


class LocalStore:
    def __init__(self, path: str | Path):
        self._path = str(path)
        if self._path != ":memory:":
            parent = Path(self._path).parent
            missing = []
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir(mode=0o700, exist_ok=True)
            try:
                fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self._path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS activities (
                activity_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                FOREIGN KEY(session_id) REFERENCES sessions(session_id)
            );
            CREATE TABLE IF NOT EXISTS results (
                result_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                FOREIGN KEY(session_id) REFERENCES sessions(session_id)
            );
            """
        )
        self._db.commit()

    def create_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._db:
            self._db.execute("INSERT INTO sessions VALUES (?, ?)",
                             (payload["session_id"], json.dumps(payload, allow_nan=False)))
        return payload

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT payload FROM sessions WHERE session_id = ?",
                                   (session_id,)).fetchone()
        return json.loads(row["payload"]) if row else None

    def add_record(self, table: str, record_id: str, session_id: str,
                   payload: dict[str, Any]) -> dict[str, Any]:
        if table not in {"activities", "results"}:
            raise ValueError("unsupported record table")
        with self._lock, self._db:
            self._db.execute(f"INSERT INTO {table} VALUES (?, ?, ?)",
                             (record_id, session_id, json.dumps(payload, allow_nan=False)))
        return payload

    def list_records(self, table: str, session_id: str) -> list[dict[str, Any]]:
        if table not in {"activities", "results"}:
            raise ValueError("unsupported record table")
        with self._lock:
            rows = self._db.execute(
                f"SELECT payload FROM {table} WHERE session_id = ? ORDER BY rowid",
                (session_id,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()
