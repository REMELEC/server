"""MQTT side of the adapter (station protocol v1.1, WP4 T4.2).

v1.1: every payload is `<64 hex HMAC-SHA256>\n<JSON>`, the HMAC taken with the station's key over
`<topic>\n<JSON>`. Station messages carry (boot, msg): the adapter keeps the highest pair per station and drops
anything not above it (replays); the Last Will (msg 0, state offline) is accepted for the current boot or a newer
one. Commands are signed with the same key and carry the station's boot (station_boot). Messages with a bad HMAC,
from an unknown station or replayed are dropped and counted (remelec:station:{id}:rejected).

Subscribes to every station's status, telemetry, events and results, and keeps in Redis what the HTTP side needs:

  remelec:station:{id}:status          last status (TTL STATUS_TTL); "offline" from the Last Will counts as unavailable
  remelec:station:{id}:telemetry       last telemetry other than oscilloscope chunks (TTL)
  remelec:station:{id}:events          last event (TTL)
  remelec:station:{id}:eventlog        list of events, newest first, renumbered by the adapter (A9, A12)
  remelec:capture:{id}:{capture_id}    hash chunk -> telemetry message, for the HTTP side to assemble (A7)
  remelec:command:{command_id}         command record; the result sets state, result, error, duplicate (A6)

The firmware's event_id restarts at boot, so each stored event gets a per-station adapter sequence in event_id and keeps
the station's number in station_event_id. Generic: nothing here knows what an operation does.

Also (T4.3):
  - a station whose status reports a firmware.api the adapter does not speak is stored but never allocated;
  - B3: at most RATE_BURST messages at once and RATE_PER_S per second from each station; the rest is dropped and
    counted as "rate" (Mosquitto limits packet size and connections, not the rate of a client);
  - B4: the broker publishes its log on $SYS/broker/log/# (log_dest topic); connections, disconnections and
    authentication failures go to remelec:broker:log (newest first) and per-station counters, for the staff page.
"""
import hashlib
import hmac
import json
import logging
import re
import ssl
import threading
import time

import paho.mqtt.client as mqtt

import alerts
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties


LOGGER = logging.getLogger(__name__)
TOPIC_ROOT = "remelec/v1/stations"
MAX_MQTT_PAYLOAD_BYTES = 16384
STATES = ("ready", "busy", "fault", "offline")
RESULT_STATES = ("completed", "rejected", "failed")
EVENT_LOG_LENGTH = 500
CAPTURE_TTL = 120
SUPPORTED_APIS = (1,)              # firmware.api values this adapter speaks (T4.2 Versioning)
RATE_BURST, RATE_PER_S = 60, 20    # B3: a capture is 4 chunks; status, telemetry and events are a few per second
BROKER_LOG = "remelec:broker:log"
BROKER_LOG_LENGTH = 300
_CONNECTED = re.compile(r"New client connected from (\S+) as (\S+) .*u'([^']*)'")
_REFUSED = re.compile(r"(?:Client (\S+) disconnected, not authori[sz]ed|"
                      r"OpenSSL Error|Bad socket read/write|Client connection from (\S+) denied|"
                      r"psk|PSK|certificate verify failed|unknown psk identity)", re.I)
_DISCONNECTED = re.compile(r"Client (\S+) (?:closed its connection|disconnected)")


def sign(key, topic, payload):
    """Frame a message: `<hex HMAC>\n<JSON>`, the HMAC over `<topic>\n<JSON>` (compact JSON, UTF-8)."""
    body = json.dumps(payload, separators=(",", ":")).encode()
    mac = hmac.new(key, topic.encode() + b"\n" + body, hashlib.sha256).hexdigest().encode()
    return mac + b"\n" + body


def verify(key, topic, raw):
    """The JSON of a framed message whose HMAC checks out, or None."""
    if len(raw) < 66 or raw[64:65] != b"\n" or key is None:
        return None
    want = hmac.new(key, topic.encode() + b"\n" + raw[65:], hashlib.sha256).hexdigest().encode()
    if not hmac.compare_digest(want, raw[:64].lower()):
        return None
    return json.loads(raw[65:])


def mqtt_password(key):
    """The broker password of a station: derived from its key, so the key itself never travels."""
    return hmac.new(key, b"mqtt-password", hashlib.sha256).hexdigest()


class MQTTGateway:
    def __init__(self, redis_client, station_ids, ca_file, certificate_file, key_file, status_ttl, event_ttl,
                 result_ttl, client_id="remelec-adapter", connect=True, station_keys=None):
        self.redis = redis_client
        self.station_ids = set(station_ids)
        self.keys = {sid: bytes.fromhex(k) for sid, k in (station_keys or {}).items()}
        self.status_ttl = status_ttl
        self.event_ttl = event_ttl
        self.result_ttl = result_ttl
        self._waiters = {}
        self._waiters_lock = threading.Lock()
        self._buckets = {}                  # station -> (tokens, last time): B3
        self._client = None
        if connect:
            self._client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                                       protocol=mqtt.MQTTv5)
            self._client.tls_set(ca_certs=ca_file, certfile=certificate_file, keyfile=key_file,
                                 tls_version=ssl.PROTOCOL_TLS_CLIENT)
            self._client.tls_insecure_set(False)
            self._client.reconnect_delay_set(min_delay=1, max_delay=30)
            self._client.on_connect = self._on_connect
            self._client.on_subscribe = self._on_subscribe
            self._client.on_disconnect = self._on_disconnect
            self._client.on_message = self._on_message

    @property
    def connected(self):
        return self._client is not None and self._client.is_connected()

    def start(self, host, port):
        self._client.connect_async(host, port, keepalive=30, clean_start=True)
        self._client.loop_start()

    def close(self):
        if self._client is None:
            return
        if self._client.is_connected():
            self._client.disconnect()
        self._client.loop_stop()

    def publish_command(self, station_id, payload, expiry_seconds):
        if station_id not in self.station_ids:
            raise ValueError("Estacion no configurada.")
        if station_id not in self.keys:
            raise ConnectionError("Estacion sin clave: provisionarla (scripts/provision_station.py).")
        if not self.connected:
            raise ConnectionError("El adaptador no esta conectado al broker MQTT.")
        props = Properties(PacketTypes.PUBLISH)
        props.MessageExpiryInterval = max(1, int(expiry_seconds))          # A5: the broker drops it if late
        topic = f"{TOPIC_ROOT}/{station_id}/commands"
        info = self._client.publish(topic, sign(self.keys[station_id], topic, payload), qos=1, retain=False,
                                    properties=props)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError("No se pudo publicar el comando MQTT.")
        info.wait_for_publish(timeout=2)
        if not info.is_published():
            raise TimeoutError("El broker no confirmo la publicacion MQTT.")

    def wait_for_result(self, command_id, timeout):
        deadline = time.monotonic() + timeout
        while True:
            raw_record = self.redis.get(f"remelec:command:{command_id}")
            if raw_record is None or json.loads(raw_record).get("state") != "pending":
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            with self._waiters_lock:
                waiter = self._waiters.setdefault(command_id, threading.Event())
            waiter.wait(min(remaining, 0.2))
            waiter.clear()
            with self._waiters_lock:
                if self._waiters.get(command_id) is waiter:
                    self._waiters.pop(command_id, None)

    # --- MQTT callbacks -------------------------------------------------------------------------------------------

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code != 0:
            LOGGER.error("Conexion MQTT rechazada: %s", reason_code)
            return
        for suffix in ("status", "telemetry", "events", "results"):
            client.subscribe(f"{TOPIC_ROOT}/+/{suffix}", qos=1)
        client.subscribe("$SYS/broker/log/#", qos=0)          # B4 (no-op if the broker does not publish it)
        LOGGER.info("Adaptador conectado al broker MQTT")

    @staticmethod
    def _on_subscribe(client, userdata, mid, reason_code_list, properties):
        failures = [reason for reason in reason_code_list if reason.is_failure]
        if failures:
            LOGGER.error("Suscripcion MQTT denegada: %s", failures)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        if reason_code != 0:
            LOGGER.warning("Conexion MQTT cerrada: %s", reason_code)

    def _on_message(self, client, userdata, message):
        self.handle(message.topic, message.payload)

    def handle(self, topic, raw):
        """Process one message from a station (also the entry point of the tests)."""
        if topic.startswith("$SYS/broker/log/"):
            self._broker_log(topic.rsplit("/", 1)[-1], raw.decode("utf-8", "replace"))
            return
        if len(raw) > MAX_MQTT_PAYLOAD_BYTES:
            LOGGER.warning("Se descarto un mensaje MQTT demasiado grande en %s", topic)
            return
        try:
            parts = topic.split("/")
            if len(parts) != 5 or parts[:3] != ["remelec", "v1", "stations"]:
                return
            station_id, message_type = parts[3], parts[4]
            if station_id not in self.station_ids:
                return
            if not self._within_rate(station_id):
                self._reject(station_id, "rate")
                return
            payload = verify(self.keys.get(station_id), topic, raw)
            if payload is None:
                self._reject(station_id, "bad_mac")
                return
            expected = {"status": "status", "telemetry": "telemetry", "events": "event", "results": "command_result"}
            if (not isinstance(payload, dict) or payload.get("schema_version") != 1
                    or payload.get("station_id") != station_id or payload.get("message_type") != expected.get(message_type)):
                return
            if not self._fresh(station_id, payload):
                self._reject(station_id, "replay")
                return
            if message_type == "status":
                self._store_status(station_id, payload)
            elif message_type == "telemetry":
                self._store_telemetry(station_id, payload)
            elif message_type == "events":
                self._store_event(station_id, payload)
            else:
                self._store_result(station_id, payload)
        except ValueError:
            LOGGER.warning("Se descarto un mensaje MQTT malformado en %s", topic)

    # --- replay protection (v1.1) -----------------------------------------------------------------------------------

    def _reject(self, station_id, why):
        n = self.redis.hincrby(f"remelec:station:{station_id}:rejected", why, 1)
        if why != "rate" or n % 100 == 1:                     # a flood logs once per hundred
            LOGGER.warning("Mensaje de %s descartado: %s", station_id, why)

    def _within_rate(self, station_id, now=None):
        """Token bucket per station (B3)."""
        now = time.monotonic() if now is None else now
        tokens, last = self._buckets.get(station_id, (RATE_BURST, now))
        tokens = min(RATE_BURST, tokens + (now - last) * RATE_PER_S)
        if tokens < 1:
            self._buckets[station_id] = (tokens, now)
            return False
        self._buckets[station_id] = (tokens - 1, now)
        return True

    # --- broker log (B4) --------------------------------------------------------------------------------------------

    def _broker_log(self, level, line):
        """Keep what the staff need from the broker's log: who connected, who was refused."""
        text = line.split(": ", 1)[-1].strip()
        entry = None
        m = _CONNECTED.search(text)
        if m:
            entry = {"kind": "connected", "address": m.group(1), "client_id": m.group(2), "user": m.group(3)}
        elif level in ("E", "W", "N") and _REFUSED.search(text):
            entry = {"kind": "refused", "text": text[:200]}
        elif _DISCONNECTED.search(text) and level in ("N", "I"):
            entry = {"kind": "disconnected", "client_id": _DISCONNECTED.search(text).group(1)}
        if entry is None:
            return
        entry["at"] = time.time()
        user = entry.get("user") or entry.get("client_id") or ""
        sid = next((s for s in self.station_ids if user == s or user.startswith(s + "-")), None)
        if sid:
            entry["station_id"] = sid
            self.redis.hincrby(f"remelec:station:{sid}:connections", entry["kind"], 1)
        pipe = self.redis.pipeline()
        pipe.lpush(BROKER_LOG, json.dumps(entry))
        pipe.ltrim(BROKER_LOG, 0, BROKER_LOG_LENGTH - 1)
        if entry["kind"] == "refused":
            pipe.incr("remelec:broker:refused")
        pipe.execute()
        if entry["kind"] == "refused":
            alerts.refusal_seen()

    def _fresh(self, station_id, payload):
        """(boot, msg) above the last accepted pair; the Will (msg 0, offline) for the current boot or a newer one."""
        boot, msg = payload.get("boot"), payload.get("msg")
        if not isinstance(boot, int) or not isinstance(msg, int) or boot < 1 or msg < 0:
            return False
        key = f"remelec:station:{station_id}:seen"
        last = self.redis.get(key)
        lb, lm = (int(x) for x in last.split(":")) if last else (0, 0)
        if msg == 0:
            return payload.get("state") == "offline" and boot >= lb
        if (boot, msg) <= (lb, lm):
            return False
        self.redis.set(key, f"{boot}:{msg}")
        self.redis.set(f"remelec:station:{station_id}:boot", boot)
        return True

    # --- storage --------------------------------------------------------------------------------------------------

    def _set(self, station_id, kind, payload, ttl):
        record = dict(payload)
        record["received_at"] = time.time()
        self.redis.set(f"remelec:station:{station_id}:{kind}", json.dumps(record), ex=ttl)

    def _store_status(self, station_id, payload):
        if payload.get("state") not in STATES:
            return
        # offline (Last Will, retained) is kept as long as any status: the station is known to be gone (A2)
        api = (payload.get("firmware") or {}).get("api")
        if payload.get("state") != "offline" and api not in SUPPORTED_APIS:
            payload = dict(payload, api_supported=False)       # stored for the staff, never allocated
            LOGGER.warning("%s habla la API de firmware %r, no soportada", station_id, api)
            alerts.notify("firmware_api", station_id, f"La estación habla la API de firmware {api!r}; el adaptador no "
                                                      "la usará hasta actualizarlo o reinstalar el firmware.")
        previous = self.redis.get(f"remelec:station:{station_id}:status")
        before = json.loads(previous).get("state") if previous else None
        state = payload.get("state")
        if state == "offline" and before in ("ready", "busy", "fault"):        # O4
            alerts.notify("station_offline", station_id, "La estación se ha desconectado del broker (Last Will).")
        elif state == "fault" and before != "fault":
            alerts.notify("station_fault", station_id, f"La estación informa de fallo: {payload.get('fault') or ''}")
        self._set(station_id, "status", payload, self.status_ttl)

    def _store_telemetry(self, station_id, payload):
        if payload.get("kind") == "scope_chunk":
            cid, chunk = payload.get("capture_id"), payload.get("chunk")
            if not isinstance(cid, int) or not isinstance(chunk, int):
                return
            key = f"remelec:capture:{station_id}:{cid}"
            pipe = self.redis.pipeline()
            pipe.hset(key, str(chunk), json.dumps(payload))
            pipe.expire(key, CAPTURE_TTL)
            pipe.execute()
            return
        self._set(station_id, "telemetry", payload, self.event_ttl)

    def _store_event(self, station_id, payload):
        if payload.get("severity") == "critical":                              # O4
            alerts.notify("station_fault", station_id, f"Evento crítico {payload.get('type')}: {payload.get('message')}")
        record = dict(payload)
        record["station_event_id"] = payload.get("event_id")
        record["event_id"] = self.redis.incr(f"remelec:station:{station_id}:eventseq")
        record["received_at"] = time.time()
        pipe = self.redis.pipeline()
        pipe.lpush(f"remelec:station:{station_id}:eventlog", json.dumps(record))
        pipe.ltrim(f"remelec:station:{station_id}:eventlog", 0, EVENT_LOG_LENGTH - 1)
        pipe.set(f"remelec:station:{station_id}:events", json.dumps(record), ex=self.event_ttl)
        pipe.execute()
        if payload.get("severity") == "critical":
            LOGGER.warning("Evento critico de %s: %s", station_id, payload.get("type"))

    def _store_result(self, station_id, payload):
        if payload.get("status") not in RESULT_STATES:
            return
        command_id = payload.get("command_id")
        if not isinstance(command_id, str):
            return
        key = f"remelec:command:{command_id}"
        raw_record = self.redis.get(key)
        if raw_record is None:
            return
        record = json.loads(raw_record)
        if (record.get("station_id") != station_id or record.get("session_id") != payload.get("session_id")
                or record.get("fencing_token") != payload.get("fencing_token")
                or record.get("sequence") != payload.get("sequence")):
            LOGGER.warning("Se descarto un resultado MQTT con correlacion incorrecta")
            return
        if record.get("state") in RESULT_STATES:
            return                                  # a duplicate after the first answer changes nothing (A6)
        record["state"] = payload["status"]
        record["result"] = payload
        record["error"] = payload.get("error")
        record["duplicate"] = bool(payload.get("duplicate"))
        self.redis.set(key, json.dumps(record), ex=self.result_ttl)
        with self._waiters_lock:
            waiter = self._waiters.pop(command_id, None)
        if waiter is not None:
            waiter.set()
