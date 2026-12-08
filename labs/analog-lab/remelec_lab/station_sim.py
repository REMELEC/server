#!/usr/bin/env python3
"""Simulated REMELEC station speaking station protocol v1.1 (WP4 T4.2): MQTT 5 over TLS-PSK (or plain in development),
every message signed with the station key (HMAC-SHA256) and numbered (boot, msg) (S10).

It applies the firmware's rules, so the adapter and the laboratory application can be tested end to end without a
stack: clean start, retained status with a Last Will "offline", status every 30 s, a cache of the last 16 command_id,
fencing (bind, stale, revoked; system.safe accepted for a revoked token), sequence, parameter checks, fault state,
session lease of 180 s (session_lost), oscilloscope captures in chunks before their result, supply telemetry.

The values are plausible, not a circuit simulation: meters read a fraction of the supply when connections are closed,
the oscilloscope shows the generator's waveform on CH1 and an attenuated, delayed copy on CH2.

    python station_sim.py --host mqtt-broker --port 8884 --tls psk --station-id station-001 --keys station_keys.json --state boot.txt
    (--tls plain --port 1883: the development broker only; TLS-PSK needs Python 3.13 or later)
    options: --fault-after N (relay_fault after N circuit.apply), --reject OP (safety_refused for OP)
"""
import argparse
import base64
import hashlib
import hmac
import json
import math
import random
import struct
import threading
import time
from collections import OrderedDict

VERSION = "0.2.0-sim"
GROUND_BUS = 10            # WP2 W1: B10 tied to GND; no source on it
LEASE_S = 180
STATUS_PERIOD_S = 30
CHUNK = 2048
VPC = 25.0 / 4096            # high range: ±12.5 V over 12 bits, codes 0..4095 -> V = code * vpc - 12.5
VPC_LOW = 2.5 / 4096
CONNECTION = __import__("re").compile(r"^[0-8]:(TCH1|TCH2|TIP|TIM|AFG_OUT|PSU_OUT|T1|T2|T3|T4):([1-9]|10)$")

OPS = {
    "system.safe": {}, "session.keepalive": {}, "station.state": {}, "circuit.apply": {"connections": list},
    "circuit.clear": {}, "psu.set": {"voltage": (0, 12), "current_limit_ma": (1, 150)}, "psu.off": {},
    "psu.measure": {}, "afg.set": {"waveform": ("sine", "square", "triangle"), "frequency_hz": (0.1, 100000),
                                   "amplitude_vpp": (0, 10), "offset_v": (-5, 5)},
    "afg.off": {}, "channel.range": {"channel": (1, 2), "range": ("high", "low")}, "meter.voltage": {"channel": (1, 2)},
    "meter.current": {"range": ("auto", "low", "high")},
    "scope.capture": {"sample_rate": (1, 3777777), "samples": (2, 8192), "trigger_channel": (0, 2),
                      "trigger_level_v": (-12.5, 12.5), "trigger_edge": ("rising", "falling"), "pretrigger": (0, 8191)},
    "system.scan": {}, "selftest.chain": {}, "selftest.paths": {},
}
IN_FAULT = {"system.safe", "system.scan", "selftest.chain"}


class Rejected(Exception):
    def __init__(self, code, message, status="rejected", detail=None):
        super().__init__(message)
        self.code, self.message, self.status, self.detail = code, message, status, detail


class Station:
    security = "psk"
    def __init__(self, client, station_id, key, boot, fault_after=None, reject=None):
        self.c, self.id, self.key, self.boot, self.msg = client, station_id, key, boot, 0
        self.psu_trips = self.relay_faults = 0
        self.root = f"remelec/v1/stations/{station_id}"
        self.t0 = time.monotonic()
        self.lock = threading.RLock()
        self.cache = OrderedDict()
        self.max_token, self.revoked, self.bound, self.last_seq = 0, set(), None, 0
        self.last_cmd = time.monotonic()
        self.event_id, self.capture_id = 0, 0
        self.fault, self.fault_after, self.reject, self.applies = False, fault_after, reject, 0
        self.lost_connection = False
        self._safe_values()
        c = client
        c.on_connect, c.on_message, c.on_disconnect = self.on_connect, self.on_message, self.on_disconnect

    # --- state -----------------------------------------------------------------------------------------------------

    def _safe_values(self):
        self.connections = []
        self.psu = {"on": False, "voltage": 0.0, "current_limit_ma": 0.0}
        self.afg = {"on": False, "waveform": "sine", "frequency_hz": 1000.0, "amplitude_vpp": 0.0, "offset_v": 0.0}
        self.ranges = {1: "high", 2: "high"}

    def uptime(self):
        return int((time.monotonic() - self.t0) * 1000)

    def state(self):
        return "fault" if self.fault else ("busy" if self.bound else "ready")

    def frame(self, topic, payload):
        body = json.dumps(payload, separators=(",", ":")).encode()
        return hmac.new(self.key, topic.encode() + b"\n" + body, hashlib.sha256).hexdigest().encode() + b"\n" + body

    def publish(self, kind, payload, qos=1, retain=False):
        self.msg += 1
        body = {"schema_version": 1, "station_id": self.id, "boot": self.boot, "msg": self.msg, **payload}
        topic = f"{self.root}/{kind}"
        self.c.publish(topic, self.frame(topic, body), qos=qos, retain=retain)

    def will(self):
        topic = f"{self.root}/status"
        return topic, self.frame(topic, {"schema_version": 1, "station_id": self.id, "boot": self.boot, "msg": 0,
                                         "message_type": "status", "state": "offline", "uptime_ms": 0})

    def status(self):
        self.publish("status", {"message_type": "status", "state": self.state(), "uptime_ms": self.uptime(),
                                "firmware": {"version": VERSION, "target": "ACQ", "api": 1, "security": self.security,
                                             "key_source": "flash"},
                                "session": ({"session_id": self.bound[0], "fencing_token": self.bound[1]} if self.bound else None),
                                "stack": ["ok", "ok", "ok", "ok", "ok", "absent", "absent", "absent", "absent"],
                                "relay_outputs": not self.fault, "psu_on": self.psu["on"], "afg_on": self.afg["on"],
                                "last_event": "none", "psu_trips": self.psu_trips, "relay_faults": self.relay_faults,
                                "relay_fault_age_s": None}, retain=True)

    def event(self, type_, severity="info", message="", **detail):
        self.event_id += 1
        self.publish("events", {"message_type": "event", "event_id": self.event_id, "uptime_ms": self.uptime(),
                                "severity": severity, "type": type_,
                                "session_id": self.bound[0] if self.bound else None,
                                "message": message or type_, "detail": detail or None})

    def go_safe(self, cause):
        self._safe_values()
        self.event("safe_state", message=f"safe state: {cause}", cause=cause)

    # --- MQTT ------------------------------------------------------------------------------------------------------

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code != 0:
            print(f"connect rejected: {reason_code}", flush=True)
            return
        client.subscribe(f"{self.root}/commands", qos=1)
        print(f"{self.id}: connected", flush=True)
        with self.lock:
            if self.event_id == 0:
                self.event("boot", message="boot: stack scanned", stack="ACQ GEN C10 C10 C10")
            if self.lost_connection:
                self.event("connection_lost", "warning", "broker lost with a session bound: safe state")
                self.lost_connection = False
            self.status()

    def on_disconnect(self, client, userdata, flags, reason_code, properties):
        with self.lock:
            if self.bound:
                self.revoked.add(self.bound[1])
                self.bound = None
                self._safe_values()
                self.lost_connection = True

    def on_message(self, client, userdata, message):
        with self.lock:
            raw = message.payload
            want = hmac.new(self.key, message.topic.encode() + b"\n" + raw[65:], hashlib.sha256).hexdigest().encode()
            if len(raw) < 66 or raw[64:65] != b"\n" or not hmac.compare_digest(want, raw[:64]):
                self.event("command_rejected", "warning", "a message without a usable command was dropped", reason="bad_mac")
                return
            out = self.process(raw[65:])
            if out is not None:
                self.publish("results", out)
                self.status()

    def tick(self):
        """Every second: session lease, status period, supply telemetry."""
        last_status = 0.0
        while True:
            time.sleep(1)
            with self.lock:
                now = time.monotonic()
                if self.bound and now - self.last_cmd > LEASE_S:
                    self.revoked.add(self.bound[1])
                    self.event("session_lost", "warning", "no command for 180 s: safe state, token revoked")
                    self.bound = None
                    self.go_safe("session_lost")
                    self.status()
                if now - last_status >= STATUS_PERIOD_S:
                    self.status()
                    last_status = now
                if self.psu["on"]:
                    v, i = self.psu_reading()
                    self.publish("telemetry", {"message_type": "telemetry", "kind": "psu", "uptime_ms": self.uptime(),
                                               "voltage": v, "current_ma": i, "limited": False}, qos=0)

    # --- command processing (firmware order) -----------------------------------------------------------------------

    def process(self, raw):
        if len(raw) > 2048:
            self.event("command_rejected", "warning", "command larger than 2 KB")
            return None
        try:
            cmd = json.loads(raw)
            if not isinstance(cmd, dict):
                raise ValueError
        except ValueError:
            self.event("command_rejected", "warning", "invalid JSON")
            return None
        cid = cmd.get("command_id")
        if not isinstance(cid, str):
            self.event("command_rejected", "warning", "command without command_id")
            return None
        if cid in self.cache and cmd.get("station_boot") == self.boot:
            return dict(self.cache[cid], duplicate=True)
        base = {"message_type": "command_result", "command_id": cid, "session_id": cmd.get("session_id"),
                "fencing_token": cmd.get("fencing_token"), "sequence": cmd.get("sequence"),
                "operation": cmd.get("operation")}
        try:
            result = self.execute(cmd)
            out = dict(base, status="completed", uptime_ms=self.uptime(), result=result, error=None)
        except Rejected as r:
            out = dict(base, status=r.status, uptime_ms=self.uptime(), result=None,
                       error={"code": r.code, "message": r.message, "detail": r.detail})
        self.cache[cid] = out
        while len(self.cache) > 16:
            self.cache.popitem(last=False)
        return out

    def execute(self, cmd):
        if cmd.get("schema_version") != 1 or cmd.get("message_type") != "command":
            raise Rejected("invalid_message", "wrong schema_version or message_type")
        if cmd.get("station_id") != self.id:
            raise Rejected("wrong_station", "not this station")
        if cmd.get("station_boot") != self.boot:
            raise Rejected("stale_boot", "command for another start-up of the station")
        op, sid, token, seq = cmd.get("operation"), cmd.get("session_id"), cmd.get("fencing_token"), cmd.get("sequence")
        if not isinstance(token, int) or not isinstance(seq, int):
            raise Rejected("invalid_message", "fencing_token and sequence must be integers")
        if token in self.revoked:
            if op != "system.safe":
                raise Rejected("stale_session", "token revoked")
        elif token < self.max_token:
            raise Rejected("stale_session", "older token")
        elif self.bound and token == self.bound[1] and sid != self.bound[0]:
            raise Rejected("stale_session", "same token, another session")
        elif token > self.max_token:
            if self.bound:
                self.revoked.add(self.bound[1])
                self.go_safe("newer_session")
            self.max_token, self.bound = token, (sid, token)
            self.event("session_bound", message=f"session bound (token {token})")
        if seq <= self.last_seq:
            raise Rejected("stale_sequence", f"sequence {seq} not above {self.last_seq}")
        if op not in OPS:
            raise Rejected("unknown_operation", f"unknown operation {op}")
        params = cmd.get("parameters") or {}
        self.check(op, params)
        if self.fault and op not in IN_FAULT:
            raise Rejected("station_fault", "station in fault")
        self.last_seq = seq
        self.last_cmd = time.monotonic()
        if op == self.reject:
            raise Rejected("safety_refused", "refused by the simulated firmware", detail={"rule": "sources_together"})
        return getattr(self, "op_" + op.replace(".", "_"))(params, cmd)

    @staticmethod
    def check(op, params):
        spec = OPS[op]
        if set(params) - set(spec):
            raise Rejected("invalid_parameters", "extra parameters")
        for name, rule in spec.items():
            if name not in params:
                if op == "scope.capture" and name not in ("sample_rate", "samples"):
                    continue
                raise Rejected("invalid_parameters", f"missing {name}")
            v = params[name]
            if rule is list:
                if not isinstance(v, list) or len(v) > 60 or not all(isinstance(x, str) and CONNECTION.match(x) for x in v):
                    raise Rejected("invalid_parameters", f"bad {name}")
            elif isinstance(rule[0], str):
                if v not in rule:
                    raise Rejected("invalid_parameters", f"bad {name}")
            elif isinstance(v, bool) or not isinstance(v, (int, float)) or not rule[0] <= v <= rule[1]:
                raise Rejected("invalid_parameters", f"{name} out of range")

    # --- operations ------------------------------------------------------------------------------------------------

    def op_system_safe(self, p, cmd):
        released = self.bound
        if self.bound:
            self.revoked.add(self.bound[1])
            self.bound = None
        self._safe_values()
        if released:
            self.event("session_released", message="system.safe: session released")
        return {"safe": True}

    def op_session_keepalive(self, p, cmd):
        return {"lease_ms": LEASE_S * 1000}

    def op_station_state(self, p, cmd):
        return {"connections": self.connections, "psu": self.psu, "afg": self.afg,
                "ranges": {"ch1": self.ranges[1], "ch2": self.ranges[2]}}

    def op_circuit_apply(self, p, cmd):
        conns = p["connections"]
        buses = {}
        for c in conns:
            pos, term, bus = c.split(":")
            buses.setdefault(bus, set()).add(term)
        if any({"AFG_OUT", "PSU_OUT"} <= t for t in buses.values()):
            raise Rejected("safety_refused", "AFG_OUT and PSU_OUT on the same bus", detail={"rule": "sources_together"})
        if {"AFG_OUT", "PSU_OUT"} & buses.get(str(GROUND_BUS), set()):
            raise Rejected("safety_refused", "a source on the ground rail (B10)", detail={"rule": "source_on_ground", "bus": GROUND_BUS})
        self.applies += 1
        if self.fault_after and self.applies >= self.fault_after:
            self.fault = True
            self._safe_values()
            self.event("relay_fault", "critical", "readback mismatch: relay outputs disabled")
            raise Rejected("hardware_error", "readback mismatch", status="failed")
        self.connections = list(conns)
        return {"closed": len(conns), "coils": len(conns)}

    def op_circuit_clear(self, p, cmd):
        self.connections = []
        return {"closed": 0, "coils": 0}

    def op_psu_set(self, p, cmd):
        self.psu = {"on": True, "voltage": float(p["voltage"]), "current_limit_ma": float(p["current_limit_ma"])}
        return {"voltage": self.psu["voltage"], "current_limit_ma": self.psu["current_limit_ma"]}

    def op_psu_off(self, p, cmd):
        self.psu["on"] = False
        return {"on": False}

    def psu_reading(self):
        if not self.psu["on"]:
            return 0.0, 0.0
        load_ma = self.psu["voltage"] / 1.0 if any("PSU_OUT" in c for c in self.connections) else 0.0
        current = min(load_ma, self.psu["current_limit_ma"])
        return round(self.psu["voltage"] + random.gauss(0, 0.002), 4), round(current + random.gauss(0, 0.01), 3)

    def op_psu_measure(self, p, cmd):
        v, i = self.psu_reading()
        return {"voltage": v, "current_ma": i, "limited": False, "on": self.psu["on"]}

    def op_afg_set(self, p, cmd):
        self.afg = {"on": True, **{k: p[k] for k in ("waveform", "frequency_hz", "amplitude_vpp", "offset_v")}}
        return {k: self.afg[k] for k in ("waveform", "frequency_hz", "amplitude_vpp", "offset_v")} | {
            "range": "x17" if p["amplitude_vpp"] > 1.2 else "x2"}

    def op_afg_off(self, p, cmd):
        self.afg["on"] = False
        return {"on": False}

    def op_channel_range(self, p, cmd):
        self.ranges[p["channel"]] = p["range"]
        return {"full_scale_v": 12.5 if p["range"] == "high" else 1.25}

    def op_meter_voltage(self, p, cmd):
        ch = p["channel"]
        v = 0.0
        if self.psu["on"] and any(f"TCH{ch}" in c for c in self.connections):
            v = self.psu["voltage"] * (0.5 if ch == 2 else 1.0)
        full = 12.5 if self.ranges[ch] == "high" else 1.25
        over = abs(v) > full
        return {"channel": ch, "voltage": round(max(-full, min(full, v)) + random.gauss(0, 0.003), 4),
                "range": self.ranges[ch], "overload": over}

    def op_meter_current(self, p, cmd):
        _, i = self.psu_reading()
        rng = "low" if p["range"] == "auto" and i < 10 else ("high" if p["range"] == "auto" else p["range"])
        return {"current_ma": i if any("TIP" in c for c in self.connections) else 0.0, "range": rng, "overload": False}

    def op_scope_capture(self, p, cmd):
        n, fs = p["samples"], p["sample_rate"]
        self.capture_id += 1
        cid = self.capture_id
        a = self.afg if self.afg["on"] else {"waveform": "sine", "frequency_hz": 1000, "amplitude_vpp": 0, "offset_v": 0}
        f, amp, off = a["frequency_hz"], a["amplitude_vpp"] / 2, a["offset_v"]
        wc = 2 * math.pi * 1591.5
        h = 1 / math.sqrt(1 + (2 * math.pi * f / wc) ** 2)
        ph = -math.atan(2 * math.pi * f / wc)

        def wave(t, phase=0.0):
            x = 2 * math.pi * f * t + phase
            if a["waveform"] == "square":
                return 1.0 if math.sin(x) >= 0 else -1.0
            if a["waveform"] == "triangle":
                return 2 / math.pi * math.asin(math.sin(x))
            return math.sin(x)

        vpc = [VPC if self.ranges[k] == "high" else VPC_LOW for k in (1, 2)]
        offs = [-12.5 if self.ranges[k] == "high" else -1.25 for k in (1, 2)]

        def code(v, k):
            return max(0, min(4095, int(round((v - offs[k]) / vpc[k] + random.gauss(0, 0.6)))))

        ch1 = [code(off + amp * wave(i / fs), 0) for i in range(n)]
        ch2 = [code(off * h + amp * h * wave(i / fs, ph), 1) for i in range(n)]
        chunks = math.ceil(n / CHUNK)
        enc = lambda xs: base64.b64encode(struct.pack(f"<{len(xs)}h", *xs)).decode()  # noqa: E731
        for k in range(chunks):
            s = slice(k * CHUNK, min(n, (k + 1) * CHUNK))
            self.publish("telemetry", {"message_type": "telemetry", "kind": "scope_chunk", "uptime_ms": self.uptime(),
                                       "session_id": cmd["session_id"], "capture_id": cid, "command_id": cmd["command_id"],
                                       "chunk": k, "chunks": chunks, "first_sample": k * CHUNK, "count": len(ch1[s]),
                                       "ch1": enc(ch1[s]), "ch2": enc(ch2[s])})
        return {"capture_id": cid, "sample_rate": fs, "samples": n, "chunks": chunks,
                "trigger_index": p.get("pretrigger", 0), "range": [self.ranges[1], self.ranges[2]],
                "volts_per_code": vpc, "offset_v": offs}

    def op_system_scan(self, p, cmd):
        self.fault = False
        self.event("scan", message="scan: stack ok")
        return {"stack": ["ok"] * 5 + ["absent"] * 4, "relay_outputs": True}

    op_selftest_chain = op_system_scan

    def op_selftest_paths(self, p, cmd):
        return {"paths": 150, "failed": 0, "failures": []}


def boot_counter(path):
    """The firmware's flash counter: one more at every start-up, kept in a file."""
    try:
        n = int(open(path).read().strip() or 0) + 1
    except (OSError, ValueError):
        n = 1
    if path:
        with open(path, "w") as fh:
            fh.write(str(n))
    return n


def main(argv=None):
    import paho.mqtt.client as mqtt

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="mqtt-broker")
    ap.add_argument("--port", type=int, default=8884)
    ap.add_argument("--tls", choices=["psk", "plain"], default="psk", help="transport, as NET:SEC on the firmware")
    ap.add_argument("--station-id", default="station-001")
    ap.add_argument("--keys", required=True, help="station_keys.json (the adapter's secret) or a file with the hex key")
    ap.add_argument("--state", default="", help="file keeping the boot counter")
    ap.add_argument("--fault-after", type=int)
    ap.add_argument("--reject")
    a = ap.parse_args(argv)
    text = open(a.keys).read().strip()
    key = bytes.fromhex(json.loads(text)[a.station_id] if text.startswith("{") else text)
    password = hmac.new(key, b"mqtt-password", hashlib.sha256).hexdigest()
    boot = boot_counter(a.state)
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id=a.station_id,
                         protocol=mqtt.MQTTv5)
    if a.tls == "psk":
        # as the firmware (tls.c): TLS 1.2, ECDHE-PSK, PSK = HMAC(K, "tls-psk"), identity = station_id
        import ssl
        psk = hmac.new(key, b"tls-psk", hashlib.sha256).digest()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.maximum_version = ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.set_ciphers("ECDHE-PSK-CHACHA20-POLY1305:ECDHE-PSK-AES128-CBC-SHA256")
        ctx.set_psk_client_callback(lambda hint: (a.station_id, psk))
        client.tls_set_context(ctx)
        client.username_pw_set(a.station_id)
    else:
        client.username_pw_set(a.station_id, password)
    station = Station(client, a.station_id, key, boot, a.fault_after, a.reject)
    station.security = a.tls
    topic, will = station.will()
    client.will_set(topic, will, qos=1, retain=True)
    client.reconnect_delay_set(1, 30)
    print(f"{a.station_id}: boot {boot}, broker {a.host}:{a.port} ({a.tls})", flush=True)
    client.connect(a.host, a.port, keepalive=30, clean_start=True)
    threading.Thread(target=station.tick, daemon=True).start()
    client.loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    main()
