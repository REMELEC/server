"""Adapter (station protocol v1): allocation, fencing, parameters, long poll, captures, events, keepalive, admin API.

The MQTT side is exercised through MQTTGateway.handle() with the messages a station publishes; nothing connects to a
broker. Redis is fakeredis; its three Lua scripts are emulated in Python (same semantics) so the tests need no lupa.

    pip install -r adapter/requirements.txt fakeredis pytest && python -m pytest tests/test_adapter.py
"""
import base64
import json
import struct
import sys

from pathlib import Path

import fakeredis
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "adapter"))

import app as adapter_app  # noqa: E402
from app import create_app, load_stations  # noqa: E402
from mqtt_gateway import MQTTGateway, sign, verify  # noqa: E402

ROOT = "remelec/v1/stations"
TOKEN, ADMIN = "lab-token-0123456789", "admin-token-9876543210"
SID, SID2 = "session-aaaaaaaaaaaaaaaa", "session-bbbbbbbbbbbbbbbb"


class Redis(fakeredis.FakeRedis):
    def eval(self, script, numkeys, *args):
        keys, argv = args[:numkeys], args[numkeys:]
        if script == adapter_app.RESERVE_SCRIPT:
            existing = self.get(keys[1])
            if existing:
                return [2, existing]
            if self.set(keys[0], argv[0], nx=True):
                self.set(keys[1], argv[1], ex=int(argv[2]))
                return [1, argv[1]]
            return [0, ""]
        if self.get(keys[0]) != argv[0]:
            return 0
        if script == adapter_app.HEARTBEAT_SCRIPT:
            self.expire(keys[1], int(argv[1]))
        else:
            self.delete(keys[0], keys[1])
        return 1


def station(sid="station-001", **extra):
    ops = {
        "system.safe": {"parameters": {}, "timeout_seconds": 5},
        "session.keepalive": {"parameters": {}, "timeout_seconds": 5},
        "circuit.apply": {"timeout_seconds": 5, "parameters": {"connections": {
            "type": "array", "maxItems": 60, "uniqueItems": True,
            "items": {"type": "string", "pattern": "^[0-8]:(TCH1|TCH2|TIP|TIM|AFG_OUT|PSU_OUT|T1|T2|T3|T4):([1-9]|10)$"}}}},
        "psu.set": {"timeout_seconds": 5, "parameters": {"voltage": {"type": "number", "minimum": 0, "maximum": 12},
                                                         "current_limit_ma": {"type": "number", "minimum": 1, "maximum": 150}}},
        "scope.capture": {"timeout_seconds": 15, "parameters": {"samples": {"type": "integer", "minimum": 2, "maximum": 8192}}},
        "system.scan": {"timeout_seconds": 10, "parameters": {}},
        "selftest.chain": {"timeout_seconds": 1, "parameters": {}},
        "selftest.paths": {"timeout_seconds": 1, "parameters": {}},
    }
    s = {"station_id": sid, "experiments": ["remelec-p1-ohm"], "safe_operation": "system.safe", "safe_parameters": {},
         "safe_timeout_seconds": 1, "operations": ops, "capabilities": ["R_1k", "R_10k"],
         "experiment_operations": {"remelec-p1-ohm": ["session.keepalive", "circuit.apply", "psu.set", "scope.capture"]}}
    s.update(extra)
    return s


KEYS = {"station-001": "11" * 32, "station-002": "22" * 32}


class Station:
    """Answers like the firmware: one call publishes what a station would, signed and numbered (v1.1)."""

    def __init__(self, gateway, sid="station-001", boot=7):
        self.gw, self.sid, self.event_id, self.boot, self.msg = gateway, sid, 0, boot, 0
        self.key = bytes.fromhex(KEYS[sid])

    def send(self, kind, payload):
        if payload.get("state") == "offline":
            payload = dict(payload, boot=self.boot, msg=0)
        else:
            self.msg += 1
            payload = dict(payload, boot=self.boot, msg=self.msg)
        topic = f"{ROOT}/{self.sid}/{kind}"
        self.gw.handle(topic, sign(self.key, topic, payload))

    def status(self, state="ready", **extra):
        self.send("status", {"schema_version": 1, "message_type": "status", "station_id": self.sid, "state": state,
                             "uptime_ms": 1000, "firmware": {"version": "0.2.0", "target": "ACQ", "api": 1}, **extra})

    def answer(self, command, status="completed", result=None, error=None, **extra):
        self.send("results", {"schema_version": 1, "message_type": "command_result", "command_id": command["command_id"],
                              "session_id": command["session_id"], "station_id": self.sid,
                              "fencing_token": command["fencing_token"], "sequence": command["sequence"],
                              "operation": command["operation"], "status": status, "uptime_ms": 2000,
                              "result": result if status == "completed" else None, "error": error, **extra})

    def event(self, type_, severity="info", **extra):
        self.event_id += 1
        self.send("events", {"schema_version": 1, "message_type": "event", "station_id": self.sid,
                             "event_id": self.event_id, "uptime_ms": 3000, "severity": severity, "type": type_,
                             "message": type_, **extra})

    def chunk(self, command, capture_id, chunk, chunks, first, ch1, ch2):
        enc = lambda codes: base64.b64encode(struct.pack(f"<{len(codes)}h", *codes)).decode()  # noqa: E731
        self.send("telemetry", {"schema_version": 1, "message_type": "telemetry", "station_id": self.sid,
                                "kind": "scope_chunk", "uptime_ms": 2500, "session_id": command["session_id"],
                                "capture_id": capture_id, "command_id": command["command_id"], "chunk": chunk,
                                "chunks": chunks, "first_sample": first, "count": len(ch1), "ch1": enc(ch1), "ch2": enc(ch2)})


class Gateway(MQTTGateway):
    """The real gateway minus the broker: publish_command records, and an optional responder answers at once."""

    def __init__(self, store, ids):
        super().__init__(store, ids, None, None, None, status_ttl=90, event_ttl=90, result_ttl=300, connect=False,
                         station_keys=KEYS)
        self.published, self.responder, self.up = [], None, True

    @property
    def connected(self):
        return self.up

    def publish_command(self, station_id, payload, expiry_seconds):
        if station_id not in self.station_ids:
            raise ValueError("unknown")
        if not self.up:
            raise ConnectionError("broker down")
        self.published.append((station_id, payload, expiry_seconds))
        if self.responder:
            self.responder(payload)


@pytest.fixture
def env():
    store = Redis(decode_responses=True)
    stations = [station(), station("station-002", capabilities=["R_1k"])]
    gw = Gateway(store, [s["station_id"] for s in stations])
    app = create_app({"STATIONS": stations, "ADAPTER_TOKEN": TOKEN, "ADAPTER_ADMIN_TOKEN": ADMIN, "KEEPALIVE_AFTER": 60},
                     redis_client=store, mqtt_gateway=gw)
    st1, st2 = Station(gw), Station(gw, "station-002")
    st1.status(); st2.status()
    return app.test_client(), gw, st1, st2, store


def call(client, method, path, body=None, token=TOKEN):
    return getattr(client, method)(path, json=body, headers={"Authorization": f"Bearer {token}"})


def reserve(client, sid=SID, requirements=None):
    return call(client, "post", "/v1/sessions", {"session_id": sid, "experiment_id": "remelec-p1-ohm",
                                                 "requirements": requirements or []})


def test_tokens_are_separate(env):
    client = env[0]
    assert call(client, "get", "/v1/admin/stations", token=TOKEN).status_code == 401
    assert reserve(client).status_code == 201
    assert call(client, "post", f"/v1/sessions/{SID}/heartbeat", {}, token=ADMIN).status_code == 401
    assert call(client, "get", "/v1/admin/stations", token=ADMIN).status_code == 200
    assert client.get("/health").status_code == 200


def test_allocation_requirements_and_fencing(env):
    client, gw, st1, st2, store = env
    r = reserve(client, requirements=["R_10k"])
    assert r.status_code == 201 and r.get_json()["station_id"] == "station-001"
    assert r.get_json()["operations"] == ["session.keepalive", "circuit.apply", "psu.set", "scope.capture"]
    assert reserve(client, SID2, ["R_10k"]).get_json()["code"] == "no_station_available"
    assert reserve(client, SID2, ["L_10m"]).get_json()["code"] == "no_capable_station"
    assert reserve(client, SID2).get_json()["station_id"] == "station-002"
    assert reserve(client).status_code == 200                      # idempotent for the same session


def test_offline_and_fault_stations_are_not_allocated(env):
    client, gw, st1, st2, store = env
    st1.status("offline"); st2.status("fault")
    assert reserve(client).get_json()["code"] == "no_station_available"
    st2.status("ready")
    assert reserve(client).get_json()["station_id"] == "station-002"
    st2.status("offline")
    r = call(client, "post", f"/v1/sessions/{SID}/commands", {"operation": "psu.set", "parameters": {"voltage": 5, "current_limit_ma": 20}})
    assert r.status_code == 503 and r.get_json()["code"] == "station_offline"


def test_parameters_arrays_and_operations_per_experiment(env):
    client, gw, st1, *_ = env
    reserve(client, requirements=["R_10k"])
    post = lambda op, params: call(client, "post", f"/v1/sessions/{SID}/commands", {"operation": op, "parameters": params})  # noqa: E731
    assert post("circuit.apply", {"connections": ["2:T1:3", "0:TCH1:3"]}).status_code == 202
    assert post("circuit.apply", {"connections": ["2:T1:3", "2:T1:3"]}).get_json()["code"] == "invalid_parameters"
    assert post("circuit.apply", {"connections": ["9:T1:3"]}).get_json()["code"] == "invalid_parameters"
    assert post("circuit.apply", {"connections": [f"2:T1:{1 + k % 10}" for k in range(61)]}).status_code == 400
    assert post("circuit.apply", {"connections": "2:T1:3"}).status_code == 400
    assert post("psu.set", {"voltage": 13, "current_limit_ma": 20}).status_code == 400
    assert post("system.scan", {}).get_json()["code"] == "operation_not_allowed"       # maintenance only
    assert post("system.safe", {}).status_code == 403
    sent = gw.published[0]
    assert sent[1]["parameters"] == {"connections": ["2:T1:3", "0:TCH1:3"]} and sent[2] == 5   # Message Expiry = timeout


def test_long_poll_result_error_and_duplicate(env):
    client, gw, st1, *_ = env
    reserve(client, requirements=["R_10k"])
    gw.responder = lambda cmd: st1.answer(cmd, result={"voltage": 5.0, "current_limit_ma": 20.0})
    r = call(client, "post", f"/v1/sessions/{SID}/commands?wait=5", {"operation": "psu.set", "parameters": {"voltage": 5, "current_limit_ma": 20}})
    cmd = r.get_json()["command"]
    assert r.status_code == 200 and cmd["state"] == "completed" and cmd["result"]["result"]["voltage"] == 5.0
    st1.answer(cmd, status="rejected", error={"code": "stale_sequence", "message": "x"}, duplicate=True)
    again = call(client, "get", f"/v1/sessions/{SID}/commands/{cmd['command_id']}").get_json()["command"]
    assert again["state"] == "completed"                                   # a later duplicate changes nothing
    gw.responder = lambda c: st1.answer(c, status="rejected", error={"code": "safety_refused", "message": "AFG and PSU",
                                                                      "detail": {"rule": "sources_together"}})
    cmd = call(client, "post", f"/v1/sessions/{SID}/commands?wait=5", {"operation": "circuit.apply", "parameters": {"connections": []}}).get_json()["command"]
    assert cmd["state"] == "rejected" and cmd["error"]["detail"]["rule"] == "sources_together"


def test_wrong_correlation_is_ignored_and_timeout_expires(env, monkeypatch):
    client, gw, st1, *_ = env
    reserve(client, requirements=["R_10k"])
    gw.responder = lambda c: st1.answer(dict(c, fencing_token=c["fencing_token"] + 1))
    r = call(client, "post", f"/v1/sessions/{SID}/commands?wait=0.3", {"operation": "psu.set", "parameters": {"voltage": 1, "current_limit_ma": 5}})
    assert r.status_code == 202 and r.get_json()["command"]["state"] == "pending"
    cid = r.get_json()["command"]["command_id"]
    monkeypatch.setattr(adapter_app, "_now", lambda: adapter_app.datetime.now(adapter_app.timezone.utc) + adapter_app.timedelta(seconds=60))
    cmd = call(client, "get", f"/v1/sessions/{SID}/commands/{cid}").get_json()["command"]
    assert cmd["state"] == "expired" and cmd["error"]["code"] == "timeout"


def test_capture_assembly(env):
    client, gw, st1, *_ = env
    reserve(client, requirements=["R_10k"])
    ch1, ch2 = list(range(-2048, 2048, 1)), list(range(4095, -1, -1))

    def respond(cmd):
        for k in range(2):
            st1.chunk(cmd, 17, k, 2, k * 2048, ch1[k * 2048:(k + 1) * 2048], ch2[k * 2048:(k + 1) * 2048])
        st1.answer(cmd, result={"capture_id": 17, "samples": 4096, "chunks": 2})
    gw.responder = respond
    cmd = call(client, "post", f"/v1/sessions/{SID}/commands?wait=5", {"operation": "scope.capture", "parameters": {"samples": 4096}}).get_json()["command"]
    assert cmd["state"] == "completed"
    cap = call(client, "get", f"/v1/sessions/{SID}/captures/17").get_json()
    assert cap["ch1"] == ch1 and cap["ch2"] == ch2 and cap["samples"] == 4096
    gw.responder = lambda c: st1.chunk(c, 18, 1, 2, 2048, [1, 2], [3, 4])
    call(client, "post", f"/v1/sessions/{SID}/commands", {"operation": "scope.capture", "parameters": {"samples": 4}})
    r = call(client, "get", f"/v1/sessions/{SID}/captures/18")
    assert r.status_code == 409 and r.get_json()["code"] == "capture_incomplete"
    assert call(client, "get", f"/v1/sessions/{SID}/captures/99").status_code == 404


def test_events_are_renumbered_and_scoped_to_the_session(env):
    client, gw, st1, *_ = env
    st1.event("boot")                                   # before the session: not shown to it
    reserve(client, requirements=["R_10k"])
    st1.event("session_bound"); st1.event("psu_trip", "warning", session_id=SID)
    st1.event_id = 0                                    # the station rebooted: its numbers restart
    st1.event("boot")
    ev = call(client, "get", f"/v1/sessions/{SID}/events?after=0").get_json()["events"]
    assert [e["type"] for e in ev] == ["session_bound", "psu_trip", "boot"]
    assert [e["event_id"] for e in ev] == [2, 3, 4] and ev[2]["station_event_id"] == 1
    assert [e["type"] for e in call(client, "get", f"/v1/sessions/{SID}/events?after=3").get_json()["events"]] == ["boot"]


def test_heartbeat_sends_keepalive_only_when_idle(env):
    client, gw, st1, *_ = env
    reserve(client, requirements=["R_10k"])
    out = call(client, "post", f"/v1/sessions/{SID}/heartbeat", {}).get_json()
    assert out["keepalive"] and gw.published[-1][1]["operation"] == "session.keepalive"
    n = len(gw.published)
    assert call(client, "post", f"/v1/sessions/{SID}/heartbeat", {}).get_json()["keepalive"] is None
    assert len(gw.published) == n


def test_dispose_releases_or_quarantines_and_admin_clears(env):
    client, gw, st1, st2, store = env
    reserve(client, requirements=["R_10k"])
    gw.responder = lambda c: st1.answer(c, result={"safe": True}) if c["operation"] == "system.safe" else None
    assert call(client, "delete", f"/v1/sessions/{SID}").get_json()["state"] == "released"
    reserve(client, SID2, ["R_10k"])
    gw.responder = None                                 # the station does not confirm the safe state
    r = call(client, "delete", f"/v1/sessions/{SID2}")
    assert r.status_code == 202 and r.get_json()["state"] == "quarantined"
    assert reserve(client, "session-cccccccccccccccc", ["R_10k"]).get_json()["code"] == "no_station_available"
    stations = {s["station_id"]: s for s in call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"]}
    assert stations["station-001"]["quarantine"]["session_id"] == SID2 and stations["station-001"]["state"] == "ready"
    assert stations["station-001"]["firmware"]["version"] == "0.2.0" and stations["station-001"]["status_age_s"] is not None
    path = "/v1/admin/stations/station-001/quarantine/clear"
    assert call(client, "post", path, {"operator": "tmm"}, token=ADMIN).status_code == 400
    assert call(client, "post", path, {"operator": "tmm", "note": "relays checked with DMM"}, token=ADMIN).status_code == 200
    assert reserve(client, "session-cccccccccccccccc", ["R_10k"]).status_code == 201
    audit = call(client, "get", "/v1/admin/audit", token=ADMIN).get_json()["audit"]
    assert [a["kind"] for a in audit][:3] == ["session_allocated", "quarantine_cleared", "quarantined"]


def test_out_of_service(env):
    client, *_ = env
    path = "/v1/admin/stations/station-001/service"
    assert call(client, "post", path, {"in_service": False, "operator": "tmm", "note": "bench"}, token=ADMIN).status_code == 200
    assert reserve(client, requirements=["R_10k"]).get_json()["code"] == "no_station_available"
    call(client, "post", path, {"in_service": True, "operator": "tmm", "note": "back"}, token=ADMIN)
    assert reserve(client, requirements=["R_10k"]).status_code == 201


def test_lease_lost_after_expiry(env):
    client, gw, st1, st2, store = env
    reserve(client, requirements=["R_10k"])
    store.delete("remelec:lease:station-001")
    r = call(client, "post", f"/v1/sessions/{SID}/commands", {"operation": "psu.set", "parameters": {"voltage": 1, "current_limit_ma": 5}})
    assert r.status_code == 409 and r.get_json()["code"] == "lease_lost"


def test_stations_directory(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"stations": [station()]}))
    (tmp_path / "b.json").write_text(json.dumps({"stations": [station("station-009", experiments=["other-lab"])]}))
    assert sorted(load_stations(tmp_path)) == ["station-001", "station-009"]
    (tmp_path / "c.json").write_text(json.dumps({"stations": [station()]}))
    with pytest.raises(RuntimeError):
        load_stations(tmp_path)                         # one station id, two experiments: refused


def test_admin_token_must_differ():
    with pytest.raises(RuntimeError):
        create_app({"STATIONS": [station()], "ADAPTER_TOKEN": TOKEN, "ADAPTER_ADMIN_TOKEN": TOKEN},
                   redis_client=Redis(decode_responses=True), mqtt_gateway=Gateway(Redis(), ["station-001"]))


def test_example_export_of_the_experiment_loads():
    """The stations file an experiment exports is accepted as is (labs/remelec-analog/remelec_lab/export.py)."""
    exported = Path(__file__).resolve().parent.parent / "adapter" / "stations.d" / "remelec-analog.json"
    if not exported.is_file():
        pytest.skip("run scripts/sync-labs.sh first")
    stations = load_stations(exported.parent)
    assert all(s["operations"][s["safe_operation"]] for s in stations.values())


def test_orphaned_lease_is_released_when_the_station_confirms_safe(env):
    client, gw, st1, st2, store = env
    reserve(client, requirements=["R_10k"])
    store.delete(f"remelec:session:{SID}")              # the session record expired: no heartbeat
    gw.responder = lambda c: st1.answer(c, result={"safe": True}) if c["operation"] == "system.safe" else None
    out = call(client, "delete", f"/v1/sessions/{SID}").get_json()
    assert out["state"] == "released" and gw.published[-1][1]["fencing_token"] == 1
    assert store.get("remelec:lease:station-001") is None and store.get("remelec:quarantine:station-001") is None
    reserve(client, SID2, ["R_10k"])
    store.delete(f"remelec:session:{SID2}")
    gw.responder = None                                  # no confirmation: quarantine, as before
    assert call(client, "delete", f"/v1/sessions/{SID2}").get_json()["state"] == "quarantined"


def test_messages_are_signed_and_ordered(env):
    """v1.1: a bad HMAC, another station's key, a replay or an old boot are dropped; the Will is accepted."""
    client, gw, st1, st2, store = env
    topic = f"{ROOT}/station-001/status"
    good = {"schema_version": 1, "message_type": "status", "station_id": "station-001", "state": "fault", "uptime_ms": 5}
    frame = sign(st1.key, topic, dict(good, boot=7, msg=50))
    gw.handle(topic, frame[:10] + (b"0" if frame[10:11] != b"0" else b"1") + frame[11:])     # tampered HMAC
    gw.handle(topic, sign(bytes.fromhex(KEYS["station-002"]), topic, dict(good, boot=7, msg=51)))   # wrong key
    assert call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"][0]["state"] == "ready"
    gw.handle(topic, frame)                                                                      # the real one
    assert store.get("remelec:station:station-001:seen") == "7:50"
    gw.handle(topic, sign(st1.key, topic, dict(good, state="ready", boot=7, msg=50)))           # replay of (7, 50)
    gw.handle(topic, sign(st1.key, topic, dict(good, state="ready", boot=6, msg=900)))          # an older boot
    s = call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"][0]
    assert s["state"] == "fault" and s["rejected"] == {"bad_mac": "2", "replay": "2"} and s["boot"] == 7 and s["keyed"]
    st1.boot, st1.msg = 7, 50
    st1.status("offline")                                                                         # the Will: msg 0
    assert call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"][0]["state"] == "offline"
    st1.boot, st1.msg = 8, 0                                                                      # restarted
    st1.status()
    assert store.get("remelec:station:station-001:boot") == "8"


def test_commands_are_signed_for_the_current_boot(env):
    client, gw, st1, *_ = env
    reserve(client, requirements=["R_10k"])
    call(client, "post", f"/v1/sessions/{SID}/commands", {"operation": "psu.set", "parameters": {"voltage": 1, "current_limit_ma": 5}})
    cmd = gw.published[-1][1]
    assert cmd["station_boot"] == 7
    topic = f"{ROOT}/station-001/commands"
    assert verify(st1.key, topic, sign(st1.key, topic, cmd)) == cmd
    assert verify(bytes.fromhex(KEYS["station-002"]), topic, sign(st1.key, topic, cmd)) is None


def test_replay_reset_after_a_counter_reset(env):
    client, gw, st1, st2, store = env
    st1.boot, st1.msg = 1, 0                                    # the boot counter came back to 1
    st1.status("fault")
    assert call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"][0]["state"] == "ready"
    path = "/v1/admin/stations/station-001/replay/reset"
    assert call(client, "post", path, {"operator": "tmm", "note": "flash counter erased, station checked"}, token=ADMIN).status_code == 200
    st1.status("fault")
    assert call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"][0]["state"] == "fault"


def test_security_warnings_for_the_staff(env):
    """F20: the staff page is told about a station outside psk/cert, against its registry, or with K in flash."""
    client, gw, st1, st2, store = env
    st1.status(firmware={"version": "0.2.0", "target": "ACQ", "api": 1, "security": "plain", "key_source": "flash"})
    st2.status(firmware={"version": "0.2.0", "target": "ACQ", "api": 1, "security": "psk", "key_source": "secure_element"})
    rows = {s["station_id"]: s for s in call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"]}
    w1 = rows["station-001"]["warnings"]
    assert "transport plain" in w1 and "key in flash, not in the secure element" in w1
    assert any("registry says psk" in w for w in w1)
    assert rows["station-002"]["warnings"] == []


def test_unknown_firmware_api_is_never_allocated(env):
    """T4.2 Versioning: a station speaking an API this adapter does not know is shown to the staff, not used."""
    client, gw, st1, st2, store = env
    st1.status(firmware={"version": "9.0.0", "target": "ACQ", "api": 2})
    st2.status(firmware={"version": "9.0.0", "target": "ACQ", "api": 2})
    assert reserve(client).status_code == 409
    rows = {s["station_id"]: s for s in call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"]}
    assert any("API 2 not supported" in w for w in rows["station-001"]["warnings"])
    st1.status(firmware={"version": "0.2.0", "target": "ACQ", "api": 1})
    assert reserve(client).status_code == 201


def test_rate_limit_per_station(env):
    """B3: a station flooding the broker is cut at the adapter; the others are not affected."""
    client, gw, st1, st2, store = env
    import mqtt_gateway
    for _ in range(mqtt_gateway.RATE_BURST + 40):
        st1.status()
    assert int(store.hget("remelec:station:station-001:rejected", "rate")) >= 40
    st2.status()
    assert store.hget("remelec:station:station-002:rejected", "rate") is None
    rows = {s["station_id"]: s for s in call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"]}
    assert any("dropped for rate" in w for w in rows["station-001"]["warnings"])


def test_broker_log_connections_and_refusals(env):
    """B4: the broker's log on $SYS gives the staff who connected and who was refused."""
    client, gw, st1, st2, store = env
    gw.handle("$SYS/broker/log/N", b"1794777472: New client connected from 172.20.0.7:37043 as station-001 "
                                   b"(p2, c1, k30, u'station-001').")
    gw.handle("$SYS/broker/log/E", b"1794777480: OpenSSL Error[0]: error:0A000412:SSL routines::sslv3 alert bad record mac")
    gw.handle("$SYS/broker/log/N", b"1794777481: Client station-002 closed its connection.")
    gw.handle("$SYS/broker/log/I", b"1794777482: Saving in-memory database to /mosquitto/data/mosquitto.db.")
    body = call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()
    assert body["broker"]["refused"] == 1
    kinds = [e["kind"] for e in body["broker"]["log"]]
    assert kinds == ["disconnected", "refused", "connected"]
    rows = {s["station_id"]: s for s in body["stations"]}
    assert rows["station-001"]["connections"] == {"connected": "1"}
    assert rows["station-002"]["connections"] == {"disconnected": "1"}


def test_staff_selftest_runs_and_releases(env):
    """S8: the staff test one station (also a quarantined one); it is leased meanwhile and released after."""
    client, gw, st1, st2, store = env
    client.application.config["TESTING"] = True
    path = "/v1/admin/stations/station-001/selftest"
    assert call(client, "post", path, {}, token=ADMIN).status_code == 400                 # operator required
    answers = {"selftest.chain": {"positions": 3}, "selftest.paths": {"paths": 70, "failed": 1,
               "failures": [{"path": "2:T1:3", "voltage": None}]}, "system.safe": {"safe": True}}
    seen = []
    def respond(c):
        seen.append(c["operation"])
        st1.answer(c, result=answers[c["operation"]])
    gw.responder = respond
    assert call(client, "post", path, {"operator": "tmm"}, token=ADMIN).status_code == 202
    assert seen == ["selftest.chain", "selftest.paths", "system.safe"]
    rows = {s["station_id"]: s for s in call(client, "get", "/v1/admin/stations", token=ADMIN).get_json()["stations"]}
    t = rows["station-001"]["selftest"]
    assert t["state"] == "failed" and t["released"] and t["selftest.paths"]["result"]["failures"][0]["path"] == "2:T1:3"
    assert rows["station-001"]["lease"] is None
    # a station in a session is not tested
    reserve(client, requirements=["R_10k"])
    assert call(client, "post", path, {"operator": "tmm"}, token=ADMIN).get_json()["code"] == "station_busy"
    kinds = [a["kind"] for a in call(client, "get", "/v1/admin/audit", token=ADMIN).get_json()["audit"]]
    assert "selftest_finished" in kinds and "selftest_started" in kinds


def test_alerts_by_email_once_per_station(env, monkeypatch):
    """O4: quarantine, a station gone offline, a critical event; each kind once per station within the window."""
    import alerts
    client, gw, st1, st2, store = env
    mails = []
    monkeypatch.setattr(alerts, "_send", lambda kind, sid, subject, text: mails.append((kind, sid, subject)))
    alerts.configure(store, {"host": "smtp.example", "to": ["staff@example"], "sync": True})
    st1.status("offline")
    st1.status("ready"); st1.status("offline")                       # flapping: one mail
    st2.event("psu_trip", severity="critical", message="short")
    st1.status("ready")
    assert reserve(client, requirements=["R_10k"]).status_code == 201
    gw.responder = None
    call(client, "delete", f"/v1/sessions/{SID}")                     # no safe-state confirmation: quarantine
    kinds = [(k, s) for k, s, _ in mails]
    assert kinds.count(("station_offline", "station-001")) == 1
    assert ("station_fault", "station-002") in kinds
    assert any(k == "quarantined" for k, _ in kinds)
    assert all(subject.startswith("[REMELEC] ") for *_, subject in mails)
    for _ in range(alerts.ALERT_REFUSALS_PER_H):
        gw.handle("$SYS/broker/log/E", b"1: OpenSSL Error[0]: error:0A0000DF:SSL routines::psk identity not found")
    assert ("broker_refusals", None) in [(k, s) for k, s, _ in mails]
    alerts.configure(store, {"host": "", "to": []})
