import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def compose_config(tmp_path, overlays=(), image="remelec-analog-test:1.0.0"):
    env_file = tmp_path / "test.env"
    settings = {name: "test-value" for name in (
        "SQL_DB_PASSWORD", "SQL_ROOT_PASSWORD", "MONGO_ROOT_PASSWORD", "MONGO_APP_PASSWORD",
        "REMELEC_LAB_SECRET_KEY", "REMELEC_LAB_PASSWORD", "REMELEC_LOG_KEY",
        "REMELEC_STAFF_PASSWORD", "LDE_ADMIN_PASSWORD",
    )}
    settings["DOMAIN"] = "localhost"
    settings["REMELEC_ANALOG_IMAGE"] = image
    env_file.write_text("\n".join(f"{name}={value}" for name, value in settings.items()) + "\n")
    command = ["docker", "compose", "--env-file", str(env_file), "-f", str(ROOT / "compose.yaml")]
    for overlay in overlays:
        command.extend(["-f", str(ROOT / overlay)])
    command.extend(["-f", str(ROOT / "deployment/compose/analog-image.yaml"), "config", "--format", "json"])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, env={**os.environ, **settings})


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose is required")
@pytest.mark.parametrize("overlays", [
    (),
    ("compose.production.yaml",),
    ("compose.hardware.yaml",),
    ("compose.production.yaml", "compose.hardware.yaml"),
])
def test_image_override_disables_build_and_uses_selected_image(tmp_path, overlays):
    result = compose_config(tmp_path, overlays)
    assert result.returncode == 0, result.stderr
    services = json.loads(result.stdout)["services"]
    lab = services["remelec-lab"]
    assert lab["image"] == "remelec-analog-test:1.0.0"
    assert "build" not in lab
    assert lab["pull_policy"] == "never"
    assert "build" in services["web"]
    assert lab["healthcheck"]
    assert lab["read_only"] is True
    assert {"redis", "mongo"}.issubset(lab["depends_on"])
    assert any(volume["type"] == "volume" and volume["target"] == "/srv/static"
               for volume in lab["volumes"])
    if "compose.production.yaml" in overlays:
        assert "caddy" in services
    if "compose.hardware.yaml" in overlays:
        assert "remelec-adapter" in services


@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker Compose is required")
def test_image_override_requires_an_explicit_image(tmp_path):
    result = compose_config(tmp_path, image="")
    assert result.returncode != 0
    assert "REMELEC_ANALOG_IMAGE" in result.stderr
