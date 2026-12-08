#!/usr/bin/env python3
"""Provision a station (T4.2 Security, "Keys"), rotate its key or revoke it; and rebuild the broker's credentials.

    python3 scripts/provision_station.py station-001 --broker 203.0.113.10 [--ip 192.168.50.101 --gateway 192.168.50.1]
    python3 scripts/provision_station.py station-001 --broker ... --rotate     # a new K (the station needs a new chip
                                                                              # if K was locked into its ATECC608B)
    python3 scripts/provision_station.py station-001 --revoke                 # remove its key: the adapter drops its
                                                                              # messages, the broker refuses it
    python3 scripts/provision_station.py --credentials                        # only rebuild the broker's files
    python3 scripts/provision_station.py --list
    python3 scripts/provision_station.py station-002 --broker ... --csr station-002.csr   # certificate mode (F18):
                                                                              # sign the request of SE:CSR with the
                                                                              # client CA (development PKI)
    python3 scripts/provision_station.py station-002 --broker ... --cert station-002.crt  # or a certificate issued
                                                                              # by the production CA, offline
    python3 scripts/provision_station.py station-002 --revoke-cert            # B2: into the CRL of the client CA

K is random (256 bits), one per station. Files, all under secrets/ (never in Git, never in an image; mode 600):
  station_keys.json         {station_id: K hex}: the adapter's secret (it signs and verifies every message)
  mqtt/stations.psk         the broker's psk_file (B5): station_id:HMAC(K, "tls-psk") hex, for the stations whose
                            registry entry (adapter/stations.d, exported from labs/*/config/stations) says psk
  mqtt/stations.passwd      development broker only (B6): station_id:hash of HMAC(K, "mqtt-password"), plain mode
  provision/<station>.txt   the console commands for the station: NET:SET, NET:ID, NET:KEY, NET:BROKER, NET:SEC,
                            SE:PROVISION, CAL:SAVE, SYS:RESET. Paste them over USB, then delete the file.

Certificate mode: the station keeps K (the signature of every message) and adds a certificate for its ATECC608B key.
  mqtt/stations/<station>.crt   the station's certificate (its SHA-256 goes in station.yaml, certificate_sha256)
  provision/<station>-cert.txt  NET:CERT and NET:CA in base64 chunks, NET:BROKER <ip> 8883, NET:SEC cert
The server CA sent to the station is mqtt/server-ca.crt, the CA of the broker's certificate.
  mqtt/client-ca.crl            B2: the revocation list of the client CA, loaded by the broker (crlfile, 8883).
                                Rebuilt by --credentials and --revoke-cert, valid CRL_DAYS: rebuild it before then
                                (an expired CRL makes the broker refuse every client certificate). With an offline
                                production CA, the CRL is made there and copied here.
  mqtt/client-ca.index          the revoked serials (openssl ca index format)

The screen shows only fingerprints (first 8 bytes of SHA-256 of K, as NET:KEY? prints it on the station).
Recreate the broker and the adapter afterwards. Standard library only.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ROOT / "secrets"
KEYS = SECRETS / "station_keys.json"
PSK = SECRETS / "mqtt" / "stations.psk"
PASSWD = SECRETS / "mqtt" / "stations.passwd"
PROVISION = SECRETS / "provision"
REGISTRY = ROOT / "adapter" / "stations.d"
STATION_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
PSK_PORT = 8884
CERT_PORT = 8883
MQTT = SECRETS / "mqtt"
CRL_DAYS = 365


def fingerprint(key_hex):
    return hashlib.sha256(bytes.fromhex(key_hex)).hexdigest()[:16]


def derived(key_hex, label):
    return hmac.new(bytes.fromhex(key_hex), label.encode(), hashlib.sha256).hexdigest()


def mosquitto_hash(password, iterations=101):
    """Mosquitto 2 password file entry: $7$<iterations>$<salt b64>$<PBKDF2-SHA512 b64>."""
    salt = secrets.token_bytes(12)
    dk = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, iterations, dklen=64)
    return f"$7${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def write_private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.chmod(path, 0o600)


def registry():
    """Transport mode of every station (adapter/stations.d, written by scripts/sync-labs.sh --hardware)."""
    modes = {}
    for f in sorted(REGISTRY.glob("*.json")) if REGISTRY.is_dir() else []:
        for st in json.loads(f.read_text()).get("stations", []):
            modes[st["station_id"]] = st.get("security", "psk")
    return modes


def credentials(keys):
    modes = registry()
    psk = [f"{sid}:{derived(k, 'tls-psk')}" for sid, k in sorted(keys.items()) if modes.get(sid, "psk") == "psk"]
    write_private(PSK, "\n".join(psk) + ("\n" if psk else ""))
    write_private(PASSWD, "".join(f"{sid}:{mosquitto_hash(derived(k, 'mqtt-password'))}\n" for sid, k in sorted(keys.items())))
    unknown = sorted(set(keys) - set(modes))
    if unknown:
        print(f"  note: not in the registry yet (taken as psk): {', '.join(unknown)}")
    return len(psk)


def openssl(*args, data=None):
    r = subprocess.run(["openssl", *args], input=data, capture_output=True)
    if r.returncode:
        sys.exit("openssl " + args[0] + ": " + r.stderr.decode(errors="replace").strip().splitlines()[-1])
    return r.stdout


def chunks(der, name):
    b64 = base64.b64encode(der).decode()
    return [f"{name} {b64[i:i + 64]}" for i in range(0, len(b64), 64)] + [f"{name} END"]


def crl(ca_cert, ca_key):
    """B2: a CRL with the serials in client-ca.index, signed by the client CA. False if the CA key is not here."""
    if not (ca_cert.is_file() and ca_key.is_file()):
        return False
    index = MQTT / "client-ca.index"
    if not index.exists():
        write_private(index, "")
    with tempfile.TemporaryDirectory() as tmp:
        conf = Path(tmp) / "ca.cnf"
        conf.write_text(f"[ca]\ndefault_ca=c\n[c]\ndatabase={index}\ncrlnumber={tmp}/n\ndefault_md=sha256\n"
                        f"default_crl_days={CRL_DAYS}\n")
        (Path(tmp) / "n").write_text(f"{int(time.time()):X}\n")
        out = openssl("ca", "-gencrl", "-batch", "-config", str(conf), "-cert", str(ca_cert), "-keyfile", str(ca_key))
    write_private(MQTT / "client-ca.crl", out.decode())
    os.chmod(MQTT / "client-ca.crl", 0o644)    # public by nature; the broker reads it as a secret anyway
    return True


def revoke_certificate(station_id, ca_cert, ca_key):
    path = MQTT / "stations" / f"{station_id}.crt"
    if not path.is_file():
        sys.exit(f"no certificate of {station_id} in {path.parent}")
    pem = path.read_bytes()
    serial = openssl("x509", "-noout", "-serial", data=pem).decode().strip().split("=", 1)[1]
    end = openssl("x509", "-noout", "-enddate", "-dateopt", "iso_8601", data=pem).decode().strip().split("=", 1)[1]
    expiry = time.strftime("%y%m%d%H%M%SZ", time.strptime(end.replace("Z", "").strip(), "%Y-%m-%d %H:%M:%S"))
    index = MQTT / "client-ca.index"
    lines = index.read_text().splitlines() if index.exists() else []
    if not any(f"\t{serial}\t" in l for l in lines):
        lines.append("\t".join(["R", expiry, time.strftime("%y%m%d%H%M%SZ", time.gmtime()), serial, "unknown",
                                 f"/CN={station_id}"]))
        write_private(index, "\n".join(lines) + "\n")
    path.rename(path.with_suffix(".revoked"))
    if not crl(ca_cert, ca_key):
        sys.exit("serial recorded, but the client CA key is not here: make the CRL with the offline CA")
    print(f"{station_id}: certificate {serial} revoked; recreate the broker to load the new CRL")


def certificate(a, ca_cert, ca_key):
    """Certificate mode: sign the station's CSR (or take a certificate issued elsewhere) and write its commands."""
    out_crt = MQTT / "stations" / f"{a.station_id}.crt"
    if a.csr:
        csr = Path(a.csr).read_bytes()
        openssl("req", "-verify", "-noout", data=csr)                      # signed by the key it carries (the chip)
        subject = openssl("req", "-noout", "-subject", "-nameopt", "RFC2253", data=csr).decode().strip()
        if subject != f"subject=CN={a.station_id}":
            sys.exit(f"the request is for {subject[8:]}, not CN={a.station_id}")
        if not (ca_cert.is_file() and ca_key.is_file()):
            sys.exit(f"no client CA in {ca_cert.parent} (development PKI: scripts/generate-dev-pki.sh); in production sign "
                     "the request with the offline CA and use --cert")
        with tempfile.TemporaryDirectory() as tmp:
            ext = Path(tmp) / "ext"
            ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                           "extendedKeyUsage=clientAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n")
            pem = openssl("x509", "-req", "-CA", str(ca_cert), "-CAkey", str(ca_key), "-set_serial",
                          "0x" + secrets.token_hex(16), "-days", str(a.days), "-sha256", "-extfile", str(ext), data=csr)
    else:
        pem = Path(a.cert).read_bytes()
        subject = openssl("x509", "-noout", "-subject", "-nameopt", "RFC2253", data=pem).decode().strip()
        if subject != f"subject=CN={a.station_id}":
            sys.exit(f"the certificate is for {subject[8:]}, not CN={a.station_id}")
    openssl("verify", "-CAfile", str(ca_cert), "-purpose", "sslclient", data=pem) if ca_cert.is_file() else None
    der = openssl("x509", "-outform", "DER", data=pem)
    server_ca = openssl("x509", "-outform", "DER", "-in", str(MQTT / "server-ca.crt"))
    out_crt.parent.mkdir(parents=True, exist_ok=True)
    write_private(out_crt, pem.decode())
    lines = ["NET:CERT CLEAR", *chunks(der, "NET:CERT"), *chunks(server_ca, "NET:CA"), "NET:CERT?",
             f"NET:BROKER {a.broker} {a.port if a.port != PSK_PORT else CERT_PORT}", "NET:SEC cert", "CAL:SAVE", "SYS:RESET"]
    out = PROVISION / f"{a.station_id}-cert.txt"
    write_private(out, "\n".join(lines) + "\n")
    sha = hashlib.sha256(der).hexdigest()
    print(f"{a.station_id}: certificate {'issued' if a.csr else 'taken'}, sha256 {sha}")
    print(f"  put it in config/stations/{a.station_id}/station.yaml as certificate_sha256, with security: cert")
    print(f"  console commands in {out.relative_to(ROOT)}: paste them over USB, then delete the file")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("station_id", nargs="?")
    ap.add_argument("--broker", help="address of the broker as the station reaches it")
    ap.add_argument("--port", type=int, default=PSK_PORT)
    ap.add_argument("--ip", help="station address (NET:SET)")
    ap.add_argument("--mask", default="255.255.255.0")
    ap.add_argument("--gateway", help="default gateway of the station's network")
    ap.add_argument("--rotate", action="store_true", help="new key for a station that has one")
    ap.add_argument("--revoke", action="store_true", help="remove the station's key")
    ap.add_argument("--credentials", action="store_true", help="only rebuild the broker's files")
    ap.add_argument("--list", action="store_true", help="stations and fingerprints")
    ap.add_argument("--csr", help="certificate mode: the request printed by SE:CSR, to sign with the client CA")
    ap.add_argument("--cert", help="certificate mode: a certificate issued by the production CA for this station")
    ap.add_argument("--days", type=int, default=825, help="validity of a certificate signed with --csr")
    ap.add_argument("--client-ca", default=str(MQTT / "client-ca.crt"))
    ap.add_argument("--client-ca-key", default=str(MQTT / "client-ca.key"))
    ap.add_argument("--revoke-cert", action="store_true", help="B2: revoke the station's certificate (CRL)")
    a = ap.parse_args(argv)

    keys = json.loads(KEYS.read_text()) if KEYS.is_file() else {}
    modes = registry()
    if a.list:
        for sid, k in sorted(keys.items()):
            print(f"{sid}  {modes.get(sid, '(not in registry)'):18s} fingerprint {fingerprint(k)}")
        return
    if a.credentials:
        print(f"broker: {credentials(keys)} PSK entries")
        print("broker: CRL of the client CA " + ("rebuilt" if crl(Path(a.client_ca), Path(a.client_ca_key))
                                                  else "not rebuilt (no client CA key here)"))
        return
    if not a.station_id or not STATION_ID.fullmatch(a.station_id):
        ap.error("station_id (a-z, 0-9, -) is required")

    if a.revoke_cert:
        revoke_certificate(a.station_id, Path(a.client_ca), Path(a.client_ca_key))
        return
    if a.revoke:
        if keys.pop(a.station_id, None) is None:
            sys.exit(f"{a.station_id} has no key")
        write_private(KEYS, json.dumps(keys, indent=2, sort_keys=True) + "\n")
        credentials(keys)
        print(f"{a.station_id}: key removed; recreate the broker and the adapter")
        return

    if not a.broker:
        ap.error("--broker is required")
    if a.csr or a.cert:
        if a.station_id not in keys:
            sys.exit(f"{a.station_id} has no key yet: provision it first (K signs every message in both modes)")
        certificate(a, Path(a.client_ca), Path(a.client_ca_key))
        return
    if a.station_id in keys and not a.rotate:
        sys.exit(f"{a.station_id} already has a key (fingerprint {fingerprint(keys[a.station_id])}); --rotate to replace it")
    keys[a.station_id] = secrets.token_hex(32)
    write_private(KEYS, json.dumps(keys, indent=2, sort_keys=True) + "\n")
    credentials(keys)

    mode = modes.get(a.station_id, "psk")
    lines = []
    if a.ip:
        lines.append(f"NET:SET {a.ip} {a.mask} {a.gateway or a.broker}")
    lines += [f"NET:ID {a.station_id}", f"NET:KEY {keys[a.station_id]}", f"NET:BROKER {a.broker} {a.port}",
              f"NET:SEC {mode}", "CAL:SAVE",
              "# with the ATECC608B fitted (SE? says blank): moves K into the chip and out of the flash, irreversibly",
              "SE:PROVISION YES", "NET:KEY?", "SYS:RESET"]
    out = PROVISION / f"{a.station_id}.txt"
    write_private(out, "\n".join(lines) + "\n")
    print(f"{a.station_id}: key {'rotated' if a.rotate else 'created'}, fingerprint {fingerprint(keys[a.station_id])}, transport {mode}")
    print(f"  console commands in {out.relative_to(ROOT)} (mode 600): paste them over USB, check NET:KEY?, delete the file")
    print("  then: docker compose ... up -d --force-recreate mqtt-broker remelec-adapter")


if __name__ == "__main__":
    main()
