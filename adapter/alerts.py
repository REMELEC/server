"""Alerts by email to the staff (T4.3 O4).

What is worth an email (each one at most once per station every ALERT_REPEAT_S, so a station flapping does not flood):
  quarantined          a session ended without the station confirming its safe state
  station_offline      a station in service went offline (Last Will) while not in a session's planned end
  station_fault        the station reported fault, or a critical event (supply trip, relay chain failure...)
  selftest_failed      a staff self-test found failing paths, or could not run
  firmware_api         a station speaks a firmware API this adapter does not (never allocated)
  broker_refusals      ALERT_REFUSALS_PER_H refused connections at the broker within an hour (B4): someone is
                       trying keys or certificates

Configuration (environment of remelec-adapter): ALERT_SMTP_HOST, ALERT_SMTP_PORT (587 STARTTLS, 465 TLS, 25 plain on
a trusted relay), ALERT_SMTP_USER, ALERT_SMTP_PASSWORD_FILE (a Docker secret), ALERT_FROM, ALERT_TO (comma-separated).
Without ALERT_SMTP_HOST and ALERT_TO, alerts are only logged. Sending happens in a thread: a slow mail server never
delays a command. The last alerts are kept in remelec:alerts for the staff page.
"""
import json
import logging
import os
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage

LOGGER = logging.getLogger(__name__)
ALERT_REPEAT_S = 1800
ALERT_REFUSALS_PER_H = 20
SUBJECTS = {
    "quarantined": "Estación en cuarentena",
    "station_offline": "Estación desconectada",
    "station_fault": "Estación en fallo",
    "selftest_failed": "Autotest con fallos",
    "firmware_api": "Firmware con una API no soportada",
    "broker_refusals": "Conexiones rechazadas en el broker",
}

_store = None
_config = {}
sent = []                     # (kind, station, subject, body): what was handed to the mail server (for the tests)


def configure(store, config=None):
    global _store, _config
    env = os.environ.get
    _store = store
    _config = {
        "host": env("ALERT_SMTP_HOST", ""), "port": int(env("ALERT_SMTP_PORT", "587")),
        "user": env("ALERT_SMTP_USER", ""), "password_file": env("ALERT_SMTP_PASSWORD_FILE", ""),
        "from": env("ALERT_FROM", "remelec@localhost"),
        "to": [a.strip() for a in env("ALERT_TO", "").split(",") if a.strip()],
        "sync": False,
    }
    _config.update(config or {})


def enabled():
    return bool(_config.get("host") and _config.get("to"))


def notify(kind, station_id, text):
    """Record an alert and mail it, unless the same kind for the same station went out recently."""
    if _store is None:
        return False
    if not _store.set(f"remelec:alert:{kind}:{station_id or '-'}", "1", nx=True, ex=ALERT_REPEAT_S):
        return False
    entry = {"at": time.time(), "kind": kind, "station_id": station_id, "text": text}
    pipe = _store.pipeline()
    pipe.lpush("remelec:alerts", json.dumps(entry))
    pipe.ltrim("remelec:alerts", 0, 199)
    pipe.execute()
    LOGGER.warning("ALERTA %s %s: %s", kind, station_id or "", text)
    if enabled():
        subject = f"[REMELEC] {SUBJECTS.get(kind, kind)}" + (f": {station_id}" if station_id else "")
        if _config.get("sync"):
            _send(kind, station_id, subject, text)
        else:
            threading.Thread(target=_send, args=(kind, station_id, subject, text), daemon=True).start()
    return True


def refusal_seen():
    """Count a refused connection (B4); alert when they pile up within an hour."""
    if _store is None:
        return
    key = f"remelec:alert:refusals:{int(time.time() // 3600)}"
    n = _store.incr(key)
    _store.expire(key, 7200)
    if n == ALERT_REFUSALS_PER_H:
        notify("broker_refusals", None, f"{n} conexiones rechazadas por el broker en la última hora "
                                        "(claves o certificados incorrectos). Revisa la página del personal.")


def _send(kind, station_id, subject, text):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = _config["from"], ", ".join(_config["to"]), subject
    msg.set_content(text + "\n\nPágina del personal: /lab/staff\n-- remelec-adapter\n")
    try:
        password = ""
        if _config.get("password_file"):
            with open(_config["password_file"]) as fh:
                password = fh.read().strip()
        port = _config["port"]
        if port == 465:
            server = smtplib.SMTP_SSL(_config["host"], port, context=ssl.create_default_context(), timeout=15)
        else:
            server = smtplib.SMTP(_config["host"], port, timeout=15)
            if port == 587:
                server.starttls(context=ssl.create_default_context())
        with server:
            if _config.get("user"):
                server.login(_config["user"], password)
            server.send_message(msg)
        sent.append((kind, station_id, subject, text))
    except (OSError, smtplib.SMTPException) as error:
        LOGGER.error("No se pudo enviar la alerta %s: %s", kind, error)
