import json
import re
import shutil
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from remelec_lab import create_app
from remelec_lab.adapter_client import AdapterError
from remelec_lab.local_station import LocalStationAdapter
from remelec_lab.local_store import LocalStore


def test_standalone_session_and_circuit_persist_without_services(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("standalone must not initialize LDE or Redis")

    monkeypatch.setattr("remelec_lab.WebLab", forbidden)
    monkeypatch.setattr("redis.Redis.from_url", forbidden)
    monkeypatch.setattr("redis.StrictRedis.from_url", forbidden)
    settings = {"TESTING": True, "SECRET_KEY": "test-key", "REMELEC_MODE": "standalone",
                "REMELEC_LOCAL_DB": str(tmp_path / "local.sqlite3"), "REMELEC_MONGO_URI": None,
                "REMELEC_HARDWARE_ENABLED": False}
    app = create_app(settings)
    client = app.test_client()
    assert client.get("/local", headers={"Host": "not-local.example"}).status_code == 403
    assert client.get("/api/v1/session").status_code == 401
    catalog = client.get("/local")
    csrf = re.search(rb'name="csrf" value="([^"]+)"', catalog.data).group(1).decode()
    assert client.post("/local/start", data={"practice": "p1-ohm-sim"}).status_code == 403
    assert client.post("/local/start", data={"csrf": csrf, "practice": "p1-ohm"}).status_code == 400
    assert client.post("/local/start", data={"csrf": csrf, "practice": "analog-lab-sim"}).status_code == 302
    assert client.get("/experiment").status_code == 200
    data = client.get("/api/v1/session").get_json()
    assert data["practice"]["id"] == "analog-lab-sim"
    assert data["engine"] is None
    if not shutil.which("ngspice"):
        pytest.skip("ngspice is required to apply and simulate circuits")
    template = client.get("/api/v1/templates/start?practice=p1-ohm").get_json()["breadboard"]
    response = client.post("/api/v1/circuit/check", json=template, headers={"X-CSRF-Token": data["csrf"]})
    assert response.status_code == 200
    response = client.put("/api/v1/circuit", json=template, headers={"X-CSRF-Token": data["csrf"]})
    assert response.status_code == 200
    response = client.post("/api/v1/measure/voltage", json={"channel": 1},
                           headers={"X-CSRF-Token": data["csrf"]})
    assert response.status_code == 200
    assert response.get_json()["success"]
    cookie = client.get_cookie("remelec_lab_session")
    restarted = create_app(settings).test_client()
    restarted.set_cookie(cookie.key, cookie.value)
    restored = restarted.get("/api/v1/session").get_json()
    assert restored["practice"]["id"] == "analog-lab-sim"
    assert restored["applied"] == template
    with sqlite3.connect(settings["REMELEC_LOCAL_DB"]) as db:
        assert db.execute("SELECT COUNT(*) FROM activity WHERE kind = 'apply'").fetchone()[0] == 1


def test_standalone_rejects_external_hardware(tmp_path):
    with pytest.raises(RuntimeError, match="Standalone mode"):
        create_app({"SECRET_KEY": "test-key", "REMELEC_MODE": "standalone",
                    "REMELEC_LOCAL_DB": str(tmp_path / "local.sqlite3"), "REMELEC_HARDWARE_ENABLED": True})


def test_local_store_expiry_and_limits(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("remelec_lab.local_store.time", SimpleNamespace(time=lambda: clock[0]))
    store = LocalStore(tmp_path / "local.sqlite3")
    store.put("session", {"mode": "sim"}, ttl=2)
    assert store.get("session") == {"mode": "sim"}
    assert [store.allow("session", "command", 2) for _ in range(3)] == [True, True, False]
    assert store.once_every("session", "allocate", 5)
    assert not store.once_every("session", "allocate", 5)
    clock[0] += 1
    store.put("session", {"mode": "sim"}, ttl=100)
    clock[0] += 5
    assert store.get("session") is None
    assert store.once_every("session", "allocate", 5)


def test_simulated_station_reservation_is_atomic_and_expires(tmp_path, cfg, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("remelec_lab.local_station.time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr("remelec_lab.local_store.time", SimpleNamespace(time=lambda: clock[0]))
    store = LocalStore(tmp_path / "station.sqlite3")
    adapters = [LocalStationAdapter(store, cfg), LocalStationAdapter(store, cfg)]
    barrier = threading.Barrier(2)

    def reserve(item):
        index, adapter = item
        barrier.wait()
        try:
            adapter.reserve(f"session-{index}", "remelec-analog")
            return index
        except AdapterError as error:
            assert error.status == 409
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, enumerate(adapters)))
    assert sum(index is not None for index in results) == 1
    winner = next(index for index in results if index is not None)
    store.put(f"session-{winner}", {"mode": "real"}, ttl=2)
    clock[0] += 1
    store.put(f"session-{winner}", {"mode": "real"}, ttl=100)
    clock[0] += 2
    assert adapters[1 - winner].reserve("replacement", "remelec-analog")["success"]
    with pytest.raises(AdapterError, match="No active"):
        adapters[winner].command(f"session-{winner}", "psu.off")


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is required to validate circuits")
def test_standalone_simulated_station_lifecycle_and_restart(tmp_path):
    settings = {"TESTING": True, "SECRET_KEY": "test-key", "REMELEC_MODE": "standalone",
                "REMELEC_LOCAL_DB": str(tmp_path / "station.sqlite3"), "REMELEC_MONGO_URI": None,
                "REMELEC_HARDWARE_ENABLED": False}

    def start(client):
        catalog = client.get("/local")
        csrf = re.search(rb'name="csrf" value="([^"]+)"', catalog.data).group(1).decode()
        return client.post("/local/start", data={"csrf": csrf, "practice": "analog-lab"})

    app = create_app(settings)
    client = app.test_client()
    assert start(client).status_code == 302
    data = client.get("/api/v1/session").get_json()
    assert data["station_simulated"] is True
    assert data["mode"] == "real" and data["station_id"] == "station-001"

    second = app.test_client()
    assert start(second).status_code == 409
    template = client.get("/api/v1/templates/start?practice=p1-ohm").get_json()["breadboard"]
    headers = {"X-CSRF-Token": data["csrf"]}
    applied = client.put("/api/v1/circuit", json=template, headers=headers)
    assert applied.status_code == 200, applied.get_json()
    voltage = client.post("/api/v1/measure/voltage", json={"channel": 1}, headers=headers)
    assert voltage.status_code == 200 and voltage.get_json()["voltage"] > 4
    assert voltage.get_json()["simulated"] is True
    with client.session_transaction() as session:
        sid = session["local_sid"]
    rejected = app.extensions["remelec"]["adapter"].command(sid, "psu.set", {"voltage": 99, "current_limit_ma": 20})
    assert rejected["state"] == "failed" and rejected["result"]["error"]["code"] == "invalid_parameters"
    capture = client.post("/api/v1/scope/capture", json={"sample_rate": 100000, "samples": 32}, headers=headers)
    assert capture.status_code == 200 and len(capture.get_json()["ch1"]) == 32
    assert capture.get_json()["simulated"] is True

    cookie = client.get_cookie("remelec_lab_session")
    restarted = create_app(settings).test_client()
    restarted.set_cookie(cookie.key, cookie.value)
    restored = restarted.get("/api/v1/session").get_json()
    assert restored["applied"] == template and restored["station_simulated"]
    voltage = restarted.post("/api/v1/measure/voltage", json={"channel": 1}, headers={"X-CSRF-Token": restored["csrf"]})
    assert voltage.status_code == 200 and voltage.get_json()["voltage"] > 4
    assert restarted.post("/local/end").status_code == 403
    assert restarted.post("/local/end", data={"csrf": restored["csrf"]}).status_code == 302
    with sqlite3.connect(settings["REMELEC_LOCAL_DB"]) as db:
        station = json.loads(db.execute("SELECT data FROM local_station WHERE id = 1").fetchone()[0])
    assert station["owner"] is None and not station["station"]["psu"]["on"]
    assert station["station"]["connections"] == []
    assert start(second).status_code == 302
