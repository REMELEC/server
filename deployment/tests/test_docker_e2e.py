"""Opt-in isolated Docker lifecycle test; never uses an existing project."""
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import jwt
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "deployment/remelec.py"
pytestmark = pytest.mark.skipif(os.environ.get("REMELEC_DOCKER_E2E") != "1", reason="opt-in Docker test")


def command(*args, check=True):
    return subprocess.run(args, check=check, text=True, capture_output=True)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def docker_secret(tmp_path):
    key = secrets.token_hex(48)
    secret = tmp_path / "key"
    secret.write_text(key)
    secret.chmod(0o600)
    try:
        yield secret, key
    finally:
        secret.unlink(missing_ok=True)


def test_status_detects_replaced_healthy_container(tmp_path, docker_secret):
    secret, _ = docker_secret
    config = tmp_path / "remelec.yaml"

    def cli(*args):
        return command(sys.executable, str(CLI), "--file", str(config), *args, check=False)

    assert cli("init", "status-test", "--secret-file", str(secret)).returncode == 0
    data = yaml.safe_load(config.read_text())
    project = data["installation"]["project"]
    data["core"]["port"] = free_port()
    config.write_text(yaml.safe_dump(data))
    state = tmp_path / ".remelec"
    applied = state / "applied.json"
    image = None
    try:
        result = cli("deploy")
        assert result.returncode == 0, result.stderr
        result = cli("status")
        assert result.returncode == 0, result.stderr
        container = command("docker", "compose", "-f", str(applied), "ps", "-q", "core").stdout.strip()
        image = command("docker", "commit", "--change", f"LABEL test.project={project}", container).stdout.strip()
        divergent = json.loads(applied.read_text())
        divergent["services"]["core"]["image"] = image
        override = tmp_path / "divergent.json"
        override.write_text(json.dumps(divergent))
        command("docker", "compose", "-f", str(override), "up", "-d", "--no-deps",
                "--force-recreate", "--pull", "never", "--wait", "--wait-timeout", "90", "core")
        result = cli("status")
        assert result.returncode != 0
        assert "image differs" in result.stderr, result.stderr
        result = cli("update")
        assert result.returncode == 0, result.stderr
        result = cli("status")
        assert result.returncode == 0, result.stderr
    finally:
        compose = applied if applied.exists() else state / "candidate.json"
        if compose.exists():
            command("docker", "compose", "-p", project, "-f", str(compose), "down", "--volumes", "--remove-orphans")
        if image is not None:
            command("docker", "image", "rm", image)


def test_isolated_lifecycle(tmp_path, docker_secret):
    peer = os.environ.get("REMELEC_TEST_RF_PEER")
    if not peer:
        pytest.fail("Set REMELEC_TEST_RF_PEER to a free private /24 gateway for this test")
    secret, key = docker_secret
    config = tmp_path / "remelec.yaml"

    def cli(*args):
        result = command(sys.executable, str(CLI), "--file", str(config), *args, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    cli("init", "phase7-test", "--secret-file", str(secret))
    data = yaml.safe_load(config.read_text())
    project = data["installation"]["project"]
    assert project.startswith("remelec-") and len(project) == 32
    data["core"]["port"] = free_port()
    config.write_text(yaml.safe_dump(data))
    digital_port, rf_port = free_port(), free_port()
    try:
        cli("add-lab", "digital", "--port", str(digital_port))
        cli("add-lab", "rf", "--port", str(rf_port), "--rf-peer", peer)
        cli("validate")
        cli("build")
        command("docker", "compose", "-f", str(tmp_path / "compose.generated.json"), "config", "--quiet")
        cli("deploy")
        cli("status")

        base = f"http://127.0.0.1:{data['core']['port']}"
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base + "/api/v1/laboratories")
        assert denied.value.code == 401
        now = int(time.time())
        token = jwt.encode({"iss": "remelec-local", "aud": "remelec-registry", "sub": "test",
                            "iat": now, "nbf": now, "exp": now + 300,
                            "scopes": ["laboratories:read", "laboratories:write"]}, key, algorithm="HS256")
        info = (ROOT / "labs/digital-lab/manifest/lab.json").read_bytes()
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        request = urllib.request.Request(base + "/api/v1/laboratories", info, headers, method="POST")
        assert urllib.request.urlopen(request).status == 201

        browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        digital = f"http://127.0.0.1:{digital_port}"
        session = json.load(browser.open(digital + "/api/v1/session"))
        circuit = {
            "schema_version": "1.0",
            "nodes": [{"node_id": "input", "type": "INPUT", "label": "A", "x": 20, "y": 20, "value": False},
                      {"node_id": "output", "type": "OUTPUT", "label": "Y", "x": 500, "y": 20}],
            "connections": [{"from": {"node_id": "input", "pin": 0},
                             "to": {"node_id": "output", "pin": 0}}],
        }
        request = urllib.request.Request(digital + "/api/v1/circuit", json.dumps(circuit).encode(),
                                         {"Content-Type": "application/json", "Origin": digital,
                                          "X-CSRF-Token": session["csrf"]}, method="PUT")
        assert browser.open(request).status == 200
        assert json.load(browser.open(digital + "/api/v1/circuit"))["circuit"] == circuit
        try:
            response = urllib.request.urlopen(f"http://127.0.0.1:{rf_port}/api/v1/health")
        except urllib.error.HTTPError as error:
            logs = command("docker", "compose", "-f", str(tmp_path / ".remelec/applied.json"),
                           "logs", "--no-color", "rf").stdout
            pytest.fail(f"RF rejected loopback-forwarded request ({error.code}); RF log:\n{logs}")
        assert json.load(response)["success"]
        rf = f"http://127.0.0.1:{rf_port}"
        request = urllib.request.Request(rf + "/api/v1/sessions", b'{"actor_id":"test"}',
                                         {"Content-Type": "application/json", "Origin": rf}, method="POST")
        rf_session = json.load(urllib.request.urlopen(request))
        bad_host = urllib.request.Request(rf + "/api/v1/health", headers={"Host": "not-local.example"})
        with pytest.raises(urllib.error.HTTPError) as forbidden:
            urllib.request.urlopen(bad_host)
        assert forbidden.value.code == 403

        cli("remove-lab", "digital")
        cli("remove-lab", "rf")
        cli("update")
        assert project + "_digital-data" in command("docker", "volume", "ls", "-q").stdout.splitlines()
        assert project + "_rf-data" in command("docker", "volume", "ls", "-q").stdout.splitlines()
        cli("add-lab", "digital", "--port", str(digital_port))
        cli("add-lab", "rf", "--port", str(rf_port), "--rf-peer", peer)
        cli("update")
        cli("status")
        request = urllib.request.Request(base + "/api/v1/laboratories/remelec-digital", headers=headers)
        assert json.load(urllib.request.urlopen(request))["id"] == "remelec-digital"
        assert json.load(browser.open(digital + "/api/v1/circuit"))["circuit"] == circuit
        assert json.load(urllib.request.urlopen(rf + "/api/v1/sessions/" + rf_session["session_id"])) == rf_session

        # A conflicting host listener causes a real failed update and exercises rollback.
        original = config.read_text()
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            changed = yaml.safe_load(original)
            changed["core"]["port"] = occupied.getsockname()[1]
            config.write_text(yaml.safe_dump(changed))
            failed = command(sys.executable, str(CLI), "--file", str(config), "update", check=False)
            assert failed.returncode != 0
            assert "previous deployment restored" in failed.stderr, failed.stderr
        config.write_text(original)
        cli("status")
        request = urllib.request.Request(base + "/api/v1/laboratories/remelec-digital", headers=headers)
        assert json.load(urllib.request.urlopen(request))["id"] == "remelec-digital"
    finally:
        # Only the randomly generated project and its own labeled volumes are removed.
        state = tmp_path / ".remelec"
        compose = state / "applied.json"
        if not compose.exists():
            compose = state / "candidate.json"
        if compose.exists():
            command("docker", "compose", "-p", project, "-f", str(compose), "down", "--volumes", "--remove-orphans")
