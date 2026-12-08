"""In-process station simulator backed by the local SQLite database."""
import base64
import json
import secrets
import struct
import time

from .adapter_client import AdapterError
from .station_sim import Station


class _Client:
    def __init__(self):
        self.messages = []

    def publish(self, topic, payload, qos=1, retain=False):
        self.messages.append(json.loads(payload[65:]))


class LocalStationAdapter:
    """Run the existing simulated firmware locally, without a broker or hardware."""

    def __init__(self, store, cfg):
        self.store = store
        self.cfg = cfg

    def _station_id(self, requirements=()):
        ids = sorted(sid for sid, station in self.cfg.stations.items()
                     if station.get("in_service") and sid in self.cfg.inventories
                     and all(self.cfg.inventory_parts(sid).get(part, 0) >= 1 for part in requirements))
        if not ids:
            raise AdapterError(503, "No simulated station inventory is available")
        return ids[0]

    @staticmethod
    def _read(db):
        row = db.execute("SELECT data FROM local_station WHERE id = 1").fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _write(db, data):
        db.execute("INSERT INTO local_station VALUES (1, ?) "
                   "ON CONFLICT(id) DO UPDATE SET data = excluded.data", (json.dumps(data),))

    @staticmethod
    def _active(db, data, now):
        row = db.execute("SELECT expires FROM sessions WHERE id = ?", (data["owner"],)).fetchone()
        return row[0] > now if row else data["reserved_at"] + 5 > now

    def reserve(self, sid, experiment, requirements=()):
        practice = self.cfg.practice_for_laboratory(experiment)
        if practice is None or practice.mode != "real":
            raise AdapterError(400, "Unknown station experiment")
        station_id = self._station_id(requirements)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = self._read(db)
            now = time.time()
            if previous and previous.get("owner") and self._active(db, previous, now):
                if previous["owner"] != sid:
                    raise AdapterError(409, "Simulated station is already reserved")
                return {"success": True, "station_id": previous["station_id"]}
            token = (previous or {}).get("token", 0) + 1
            data = {"owner": sid, "station_id": station_id, "token": token, "sequence": 0,
                    "reserved_at": now, "station": None, "events": [], "captures": {}}
            self._write(db, data)
        return {"success": True, "station_id": station_id}

    @staticmethod
    def _require_owner(db, sid):
        data = LocalStationAdapter._read(db)
        if not data or data.get("owner") != sid or not LocalStationAdapter._active(db, data, time.time()):
            raise AdapterError(404, "No active simulated station session")
        return data

    @staticmethod
    def _restore(data, client):
        station = Station(client, data["station_id"], b"", 1)
        saved = data.get("station")
        if saved:
            for name in ("connections", "psu", "afg", "max_token", "last_seq", "event_id", "capture_id",
                         "fault", "applies"):
                setattr(station, name, saved[name])
            station.ranges = {int(key): value for key, value in saved["ranges"].items()}
            station.bound = tuple(saved["bound"]) if saved["bound"] else None
            station.revoked = set(saved["revoked"])
        return station

    @staticmethod
    def _save(data, station, client):
        names = ("connections", "psu", "afg", "ranges", "max_token", "last_seq", "event_id", "capture_id",
                 "fault", "applies", "bound")
        data["station"] = {name: getattr(station, name) for name in names}
        data["station"]["revoked"] = sorted(station.revoked)
        chunks = {}
        for message in client.messages:
            if message["message_type"] == "event":
                data["events"].append(message)
            elif message.get("kind") == "scope_chunk":
                chunks[message["chunk"]] = message
        data["events"] = data["events"][-100:]
        if chunks:
            capture_id = str(next(iter(chunks.values()))["capture_id"])
            channels = {"ch1": [], "ch2": []}
            for index in sorted(chunks):
                chunk = chunks[index]
                for channel in channels:
                    raw = base64.b64decode(chunk[channel], validate=True)
                    channels[channel].extend(struct.unpack(f"<{chunk['count']}h", raw))
            data["captures"] = {capture_id: channels}

    def _command(self, db, data, operation, parameters):
        client = _Client()
        station = self._restore(data, client)
        data["sequence"] += 1
        command = {"schema_version": 1, "message_type": "command", "station_id": data["station_id"],
                   "station_boot": 1, "command_id": secrets.token_hex(16), "session_id": data["owner"],
                   "fencing_token": data["token"], "sequence": data["sequence"],
                   "operation": operation, "parameters": parameters or {}}
        result = station.process(json.dumps(command, separators=(",", ":")).encode())
        self._save(data, station, client)
        self._write(db, data)
        if result is None:
            raise AdapterError(502, "Simulated station rejected the command")
        return {"state": "completed" if result["status"] == "completed" else "failed", "result": result}

    def command(self, sid, operation, parameters=None, wait=10):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._command(db, self._require_owner(db, sid), operation, parameters)

    def capture(self, sid, capture_id):
        with self.store.connect() as db:
            data = self._require_owner(db, sid)
            capture = data["captures"].get(str(capture_id))
            if capture is None:
                raise AdapterError(404, "Simulated capture not found")
            return {"success": True, "capture_id": capture_id, **capture}

    def events(self, sid, after=0):
        with self.store.connect() as db:
            data = self._require_owner(db, sid)
            return {"success": True, "events": [event for event in data["events"] if event["event_id"] > after]}

    def status(self, sid):
        with self.store.connect() as db:
            self._require_owner(db, sid)
        return {"success": True, "status": {"state": "busy"}}

    def heartbeat(self, sid):
        result = self.command(sid, "session.keepalive")
        if result["state"] != "completed":
            raise AdapterError(502, "Simulated station heartbeat failed", result["result"])
        return {"success": True}

    def dispose(self, sid):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            data = self._require_owner(db, sid)
            result = self._command(db, data, "system.safe", {})
            if result["state"] != "completed":
                raise AdapterError(502, "Simulated station could not enter its safe state", result["result"])
            data["owner"] = None
            self._write(db, data)
        return {"success": True, "state": "released"}

    def stations(self):
        station_id = self._station_id()
        with self.store.connect() as db:
            data = self._read(db)
            busy = bool(data and data.get("owner") and self._active(db, data, time.time()))
            if busy:
                station_id = data["station_id"]
        return {"success": True, "stations": [{"station_id": station_id, "state": "busy" if busy else "ready",
                                                 "in_service": True, "quarantine": None}]}
