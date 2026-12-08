import json
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from remelec_lab import create_app


LAB = Path(__file__).resolve().parents[1]
ROOT = LAB.parents[1]


@pytest.fixture(params=["remelec", "standalone"])
def public_client(request, make_lab, tmp_path):
    if request.param == "remelec":
        return make_lab().client
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-key",
        "REMELEC_MODE": "standalone",
        "REMELEC_LOCAL_DB": str(tmp_path / "local.sqlite3"),
        "REMELEC_MONGO_URI": None,
        "REMELEC_HARDWARE_ENABLED": False,
    })
    return app.test_client()


def test_public_manifest_is_packaged_versioned_and_matches_source(public_client):
    response = public_client.get("/api/v1/manifest")
    assert response.status_code == 200
    assert response.is_json
    source = (LAB / "manifest" / "lab.json").read_bytes()
    packaged = files("remelec_lab").joinpath("manifest", "lab.json").read_bytes()
    assert packaged == source
    manifest = response.get_json()
    assert manifest == json.loads(source)
    schema = json.loads((ROOT / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(manifest)
    assert "Set-Cookie" not in response.headers


def test_public_health_is_liveness_without_changing_session_auth(public_client):
    response = public_client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.get_json() == {"success": True}
    assert "Set-Cookie" not in response.headers
    assert public_client.get("/health").get_json() == {"success": True}
    assert public_client.get("/api/v1/session").status_code == 401
    assert public_client.get("/api/v1/events").status_code == 401


def test_standalone_public_endpoints_keep_local_host_restriction(tmp_path):
    app = create_app({
        "TESTING": True, "SECRET_KEY": "test-key", "REMELEC_MODE": "standalone",
        "REMELEC_LOCAL_DB": str(tmp_path / "local.sqlite3"), "REMELEC_MONGO_URI": None,
        "REMELEC_HARDWARE_ENABLED": False,
    })
    client = app.test_client()
    for path in ("/api/v1/manifest", "/api/v1/health"):
        assert client.get(path, headers={"Host": "not-local.example"}).status_code == 403
