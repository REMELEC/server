"""scripts/provision_station.py: random K per station, the broker's psk_file from the registry, revocation."""
import hashlib
import hmac
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import provision_station as ps  # noqa: E402


def setup(tmp_path, monkeypatch, modes):
    reg = tmp_path / "stations.d"
    reg.mkdir()
    (reg / "lab.json").write_text(json.dumps({"stations": [{"station_id": k, "security": v} for k, v in modes.items()]}))
    for name, value in (("ROOT", tmp_path), ("KEYS", tmp_path / "secrets/station_keys.json"),
                        ("PSK", tmp_path / "secrets/mqtt/stations.psk"), ("PASSWD", tmp_path / "secrets/mqtt/stations.passwd"),
                        ("PROVISION", tmp_path / "secrets/provision"), ("REGISTRY", reg)):
        monkeypatch.setattr(ps, name, value)


def test_provision_rotate_revoke(tmp_path, monkeypatch, capsys):
    setup(tmp_path, monkeypatch, {"station-001": "psk", "station-002": "plain"})
    ps.main(["station-001", "--broker", "203.0.113.10"])
    ps.main(["station-002", "--broker", "203.0.113.10"])
    out = capsys.readouterr().out
    keys = json.loads(ps.KEYS.read_text())
    k1 = keys["station-001"]
    assert k1 not in out and len(k1) == 64                                    # only the fingerprint on screen
    assert (ps.KEYS.stat().st_mode & 0o777) == 0o600 and (ps.PSK.stat().st_mode & 0o777) == 0o600
    psk = hmac.new(bytes.fromhex(k1), b"tls-psk", hashlib.sha256).hexdigest()
    assert ps.PSK.read_text() == f"station-001:{psk}\n"                       # plain stations stay out (B5)
    assert ps.PASSWD.read_text().count("$7$101$") == 2
    cmds = (ps.PROVISION / "station-001.txt").read_text()
    assert f"NET:KEY {k1}" in cmds and "NET:BROKER 203.0.113.10 8884" in cmds and "NET:SEC psk" in cmds
    assert "SE:PROVISION YES" in cmds

    try:
        ps.main(["station-001", "--broker", "203.0.113.10"])
        assert False, "a second key without --rotate"
    except SystemExit:
        pass
    ps.main(["station-001", "--broker", "203.0.113.10", "--rotate"])
    assert json.loads(ps.KEYS.read_text())["station-001"] != k1
    ps.main(["station-001", "--revoke"])
    assert "station-001" not in json.loads(ps.KEYS.read_text()) and ps.PSK.read_text() == ""


def test_certificate_mode_signs_the_station_request(tmp_path, monkeypatch, capsys):
    """--csr: the request must be for the station and signed by its key; the commands carry the certificate and the
    server CA in base64 chunks that the firmware accepts (a multiple of 4 characters each)."""
    import base64
    import shutil
    import subprocess
    if not shutil.which("openssl"):
        import pytest
        pytest.skip("openssl not installed")
    setup(tmp_path, monkeypatch, {"station-002": "cert"})
    mqtt = tmp_path / "secrets/mqtt"
    mqtt.mkdir(parents=True)
    monkeypatch.setattr(ps, "MQTT", mqtt)

    def run(*args):
        subprocess.run(["openssl", *args], check=True, capture_output=True, cwd=tmp_path)

    for ca in ("client-ca", "server-ca"):
        run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2",
            "-keyout", f"secrets/mqtt/{ca}.key", "-out", f"secrets/mqtt/{ca}.crt", "-subj", f"/CN={ca}",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    for cn in ("station-002", "station-003"):
        run("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", f"{cn}.key",
            "-out", f"{cn}.csr", "-subj", f"/CN={cn}")

    import pytest
    with pytest.raises(SystemExit):        # no key for the station yet
        ps.main(["station-002", "--broker", "192.0.2.1", "--csr", str(tmp_path / "station-002.csr")])
    ps.main(["station-002", "--broker", "192.0.2.1"])
    with pytest.raises(SystemExit):        # a request for another station
        ps.main(["station-002", "--broker", "192.0.2.1", "--csr", str(tmp_path / "station-003.csr")])
    ps.main(["station-002", "--broker", "192.0.2.1", "--csr", str(tmp_path / "station-002.csr")])
    assert "sha256" in capsys.readouterr().out
    cmds = (ps.PROVISION / "station-002-cert.txt").read_text().splitlines()
    assert "NET:BROKER 192.0.2.1 8883" in cmds and "NET:SEC cert" in cmds and "NET:CERT END" in cmds and "NET:CA END" in cmds
    cert_b64 = "".join(c.split(" ", 1)[1] for c in cmds if c.startswith("NET:CERT ") and c not in ("NET:CERT END", "NET:CERT CLEAR"))
    assert all(len(c.split(" ", 1)[1]) % 4 == 0 for c in cmds if c.startswith(("NET:CERT ", "NET:CA ")) and not c.endswith(("END", "CLEAR")))
    der = base64.b64decode(cert_b64)
    text = subprocess.run(["openssl", "x509", "-inform", "DER", "-noout", "-subject", "-ext", "extendedKeyUsage"],
                          input=der, capture_output=True, check=True).stdout.decode()
    assert "CN=station-002" in text.replace(" ", "") and "TLS Web Client Authentication" in text
    assert (mqtt / "stations/station-002.crt").stat().st_mode & 0o777 == 0o600


def test_certificate_revocation_list(tmp_path, monkeypatch, capsys):
    """B2: --credentials makes a CRL; --revoke-cert puts the station's serial in it."""
    import shutil
    import subprocess
    import pytest
    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")
    setup(tmp_path, monkeypatch, {"station-002": "cert"})
    mqtt = tmp_path / "secrets/mqtt"
    mqtt.mkdir(parents=True)
    monkeypatch.setattr(ps, "MQTT", mqtt)
    for ca in ("client-ca", "server-ca"):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                        "-days", "2", "-keyout", str(mqtt / f"{ca}.key"), "-out", str(mqtt / f"{ca}.crt"), "-subj",
                        f"/CN={ca}", "-addext", "basicConstraints=critical,CA:TRUE",
                        "-addext", "keyUsage=critical,keyCertSign,cRLSign"], check=True, capture_output=True)
    subprocess.run(["openssl", "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                    "-keyout", str(tmp_path / "s.key"), "-out", str(tmp_path / "s.csr"), "-subj", "/CN=station-002"],
                   check=True, capture_output=True)
    monkeypatch.setattr(ps, "PROVISION", tmp_path / "secrets/provision")
    ps.main(["--credentials"])
    def revoked():
        return subprocess.run(["openssl", "crl", "-in", str(mqtt / "client-ca.crl"), "-noout", "-text"],
                              capture_output=True, check=True).stdout.decode()
    assert "No Revoked Certificates" in revoked()
    ps.main(["station-002", "--broker", "192.0.2.1"])
    ps.main(["station-002", "--broker", "192.0.2.1", "--csr", str(tmp_path / "s.csr")])
    serial = subprocess.run(["openssl", "x509", "-in", str(mqtt / "stations/station-002.crt"), "-noout", "-serial"],
                            capture_output=True, check=True).stdout.decode().strip().split("=")[1]
    ps.main(["station-002", "--revoke-cert"])
    assert f"Serial Number: {serial}" in revoked().replace(" ", "").replace("SerialNumber:", "Serial Number: ")
    assert not (mqtt / "stations/station-002.crt").exists()
    # verification against the CA with the CRL now fails for that certificate
    r = subprocess.run(["openssl", "verify", "-crl_check", "-CAfile", str(mqtt / "client-ca.crt"), "-CRLfile",
                        str(mqtt / "client-ca.crl"), str(mqtt / "stations/station-002.revoked")], capture_output=True)
    assert r.returncode != 0 and b"revoked" in r.stdout + r.stderr
