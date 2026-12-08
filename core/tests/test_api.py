import json
from pathlib import Path

import pytest

from remelec_core.api import create_app
from remelec_core.registry import LabRegistry
from remelec_core.runtime import create_app_from_env
from remelec_core.service_auth import ServiceAuth


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def api(tmp_path):
    schema = json.loads((ROOT / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
    registry = LabRegistry(tmp_path / "registry.sqlite3", schema)
    auth = ServiceAuth(key=b"x" * 32, issuer="core", audience="registry")
    client = create_app(registry, auth, core_version="1.0.0", api_version="v1",
                        available_dependencies=set()).test_client()
    return client, auth


def test_registry_api_requires_correct_service_scope(api):
    client, auth = api
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/laboratories").status_code == 401
    reader = {"Authorization": "Bearer " + auth.issue_token("reader", {"laboratories:read"}, 60)}
    assert client.get("/api/v1/laboratories", headers=reader).get_json() == {"laboratories": []}
    assert client.post("/api/v1/laboratories", headers=reader, json={}).status_code == 401


def test_registry_api_registers_and_checks_data_only_manifest(api, manifest):
    client, auth = api
    writer = {"Authorization": "Bearer " + auth.issue_token("writer", {"laboratories:write"}, 60)}
    reader = {"Authorization": "Bearer " + auth.issue_token("reader", {"laboratories:read"}, 60)}
    manifest["export_module"] = "nonexistent.lab.module"
    manifest["compatibility"]["remelec_core"] = ">=1.0.0 <2.0.0"
    assert client.post("/api/v1/laboratories", headers=writer, json={}).status_code == 400
    assert client.post("/api/v1/laboratories", headers=writer, json=manifest).status_code == 201
    assert client.post("/api/v1/laboratories", headers=writer, json=manifest).status_code == 409
    assert client.get("/api/v1/laboratories/fictional-lab", headers=reader).get_json() == manifest
    assert client.get("/api/v1/laboratories/missing", headers=reader).status_code == 404
    result = client.get("/api/v1/laboratories/fictional-lab/compatibility", headers=reader).get_json()
    assert result == {"compatible": True, "reasons": []}


def test_runtime_factory_requires_explicit_service_configuration(tmp_path, monkeypatch):
    variables = {
        "REMELEC_CORE_MANIFEST_SCHEMA": str(ROOT / "shared/contracts/schemas/lab-manifest.schema.json"),
        "REMELEC_CORE_REGISTRY_DB": str(tmp_path / "registry.sqlite3"),
        "REMELEC_CORE_AUTH_KEY_FILE": str(tmp_path / "key"),
        "REMELEC_CORE_AUTH_ISSUER": "test-issuer",
        "REMELEC_CORE_AUTH_AUDIENCE": "test-registry",
        "REMELEC_CORE_DEPENDENCIES": "",
        "REMELEC_CORE_VERSION": "1.0.0",
        "REMELEC_CORE_API_VERSION": "v1",
    }
    (tmp_path / "key").write_text("a" * 32)
    for key, value in variables.items():
        monkeypatch.setenv(key, value)
    assert create_app_from_env().test_client().get("/api/v1/health").status_code == 200
    monkeypatch.delenv("REMELEC_CORE_AUTH_KEY_FILE")
    with pytest.raises(KeyError, match="REMELEC_CORE_AUTH_KEY_FILE"):
        create_app_from_env()
