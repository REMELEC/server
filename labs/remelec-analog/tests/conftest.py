import copy
import datetime
import json
import sys
from pathlib import Path

import fakeredis
import pytest
import redis

EXPERIMENT = Path(__file__).resolve().parents[1]
REPO = EXPERIMENT.parents[2]
T42 = REPO / "WP4-firmware-server-interface" / "T4.2-api"
sys.path.insert(0, str(EXPERIMENT))

_SERVER = fakeredis.FakeServer()


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    """labdiscoverylib and the app connect with from_url: send them to one in-memory server per test."""
    global _SERVER
    _SERVER = fakeredis.FakeServer()
    factory = lambda url, **kw: fakeredis.FakeStrictRedis(server=_SERVER, **kw)
    monkeypatch.setattr(redis.StrictRedis, "from_url", staticmethod(factory))
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(factory))
    yield


@pytest.fixture
def cfg():
    from remelec import config
    return config.load(EXPERIMENT / "config", EXPERIMENT / "practices")


@pytest.fixture
def library(cfg):
    return cfg.components


@pytest.fixture
def inventory(cfg):
    return copy.deepcopy(cfg.inventories["station-001"])


@pytest.fixture
def grounded(inventory):
    """The example station with its ground rail (WP2 W1: B10)."""
    inv = copy.deepcopy(inventory)
    inv["ground_bus"] = 10
    return inv


@pytest.fixture
def ungrounded(inventory):
    """A station with no bus tied to ground (before WP2 W1, or a board stack without the rail)."""
    inv = copy.deepcopy(inventory)
    inv["ground_bus"] = None
    return inv


def load_example(name):
    return json.loads((T42 / "examples-data" / name).read_text())


class FakeAdapter:
    """Stands in for the platform adapter: records commands and answers like a station."""

    def __init__(self, station="station-001", fail_op=None):
        self.station, self.fail_op = station, fail_op
        self.commands, self.disposed, self.events_out = [], [], []
        self.capture_codes = {"ch1": [2048, 2148, 2248], "ch2": [2048, 1948, 1848]}

    def reserve(self, sid, experiment, requirements=()):
        self.reserved = (sid, experiment, list(requirements))
        return {"success": True, "station_id": self.station, "fencing_token": 1, "operations": []}

    def command(self, sid, op, params=None, wait=10):
        self.commands.append((op, params or {}))
        if op == self.fail_op:
            return {"state": "failed", "result": {"status": "failed", "error": {"code": "hardware_error", "message": "relay fault"}}}
        results = {"meter.voltage": {"channel": (params or {}).get("channel", 1), "voltage": 1.2345, "range": "high", "overload": False},
                   "meter.current": {"current_ma": 4.98, "range": "low", "overload": False},
                   "psu.measure": {"voltage": 5.0, "current_ma": 4.99, "limited": False, "on": True},
                   "scope.capture": {"capture_id": 7, "sample_rate": 100000, "samples": 3, "chunks": 1, "trigger_index": 1,
                                     "range": ["high", "high"], "volts_per_code": [0.006103516, 0.006103516], "offset_v": [-12.5, -12.5]},
                   "circuit.apply": {"closed": len((params or {}).get("connections", [])), "coils": 1}}
        return {"state": "completed", "result": {"status": "completed", "result": results.get(op, {}), "error": None}}

    def capture(self, sid, capture_id):
        return {"success": True, "capture_id": capture_id, **self.capture_codes}

    def events(self, sid, after=0):
        out = [e for e in self.events_out if e["event_id"] > after]
        return {"success": True, "events": out}

    def status(self, sid):
        return {"success": True, "status": {"state": "busy"}}

    def heartbeat(self, sid):
        return {"success": True}

    def dispose(self, sid):
        self.disposed.append(sid)
        return {"success": True, "state": "released"}

    def stations(self):
        return {"success": True,
                "stations": [{"station_id": self.station, "state": "ready", "in_service": True, "quarantine": None,
                              "connections": {"connected": "2"},
                              "selftest": {"state": "failed", "operator": "tmm", "started_at": "2026-11-15T10:00:00",
                                           "finished_at": "2026-11-15T10:01:00", "released": True,
                                           "selftest.paths": {"state": "completed", "result": {"paths": 70, "failed": 1,
                                               "failures": [{"path": "2:T1:3", "voltage": None}]}}}}],
                "broker": {"refused": 3, "log": [{"kind": "refused", "text": "OpenSSL Error psk", "at": 1794777480},
                                                 {"kind": "connected", "station_id": "station-001", "address": "10.0.0.5:1",
                                                  "at": 1794777470}]}}

    def selftest(self, station_id, operator):
        self.selftests = getattr(self, "selftests", []) + [(station_id, operator)]
        return {"success": True, "state": "running"}

    def clear_quarantine(self, station_id, operator, note):
        return {"success": True}


SETTINGS = {"SECRET_KEY": "test-secret", "WEBLAB_PASSWORD": "lab-password", "WEBLAB_USERNAME": "remelec_lab",
            "REMELEC_PUBLIC_URL": "http://localhost", "REMELEC_STAFF_PASSWORD": "staff-pass", "TESTING": True,
            "REMELEC_RATE_LIMITS": False}


class Lab:
    def __init__(self, app, adapter):
        self.app, self.adapter, self.client = app, adapter, app.test_client()
        self.csrf, self.sid = None, None

    def start(self, laboratory, locale="es"):
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        body = {"request": {"locale": locale, "user": {}, "server": {}, "backUrl": "http://lde/"},
                "laboratory": {"name": laboratory}, "user": {"username": "ana", "unique": "ana@uni", "fullName": "Ana"},
                "schedule": {"start": now, "length": 600}}
        r = self.client.post("/ldl/sessions/", json=body, auth=("remelec_lab", "lab-password"))
        data = r.get_json()
        assert "url" in data, data
        self.sid = data["session_id"]
        url = data["url"].replace("http://localhost", "")
        r = self.client.get(url)
        assert r.status_code in (200, 302), r.status_code
        s = self.client.get("/api/v1/session").get_json()
        self.csrf = s.get("csrf")
        return s

    def call(self, method, path, body=None):
        return getattr(self.client, method)("/api/v1" + path, json=body, headers={"X-CSRF-Token": self.csrf or ""})

    def dispose(self):
        return self.client.delete(f"/ldl/sessions/{self.sid}", auth=("remelec_lab", "lab-password"))


@pytest.fixture
def make_lab():
    def make(adapter=None, mongo=None, **settings):
        from remelec_lab import create_app
        app = create_app(dict(SETTINGS, **settings), adapter=adapter, mongo_db=mongo)
        return Lab(app, adapter)
    return make
