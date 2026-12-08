import json
from pathlib import Path
import uuid

import pytest

from digital_lab.core_adapter import CoreRegistryClient, CoreRegistryError


LAB = Path(__file__).resolve().parents[1]
ROOT = LAB.parents[1]


def test_registry_adapter_registers_and_checks_compatibility_against_existing_core():
    from remelec_core.api import create_app
    from remelec_core.registry import LabRegistry
    from remelec_core.service_auth import ServiceAuth

    schema = json.loads((ROOT / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
    state_dir = LAB / ".test-state"
    state_dir.mkdir(exist_ok=True)
    database = state_dir / f"core-registry-{uuid.uuid4().hex}.sqlite3"
    registry = LabRegistry(str(database), schema)
    auth = ServiceAuth(key=b"local-test-key-material-32-bytes!", issuer="digital-lab-test",
                       audience="remelec-core-test")
    token = auth.issue_token("digital-lab", ["laboratories:write", "laboratories:read"], 60)
    core_client = create_app(registry, auth, core_version="0.1.0", api_version="v1",
                             available_dependencies=set()).test_client()

    def transport(method, path, body, headers, _timeout):
        response = core_client.open("/api/v1" + path, method=method, data=body, headers=headers)
        return response.status_code, response.data

    client = CoreRegistryClient("http://127.0.0.1:8081/api/v1", token=token, transport=transport)
    try:
        assert client.register() == {"id": "remelec-digital"}
        assert client.compatibility() == {"compatible": True, "reasons": []}

        newer_core = create_app(registry, auth, core_version="0.2.0", api_version="v1",
                                available_dependencies=set()).test_client()

        def newer_transport(method, path, body, headers, _timeout):
            response = newer_core.open("/api/v1" + path, method=method, data=body, headers=headers)
            return response.status_code, response.data

        newer_client = CoreRegistryClient("http://127.0.0.1:8081/api/v1", token=token,
                                          transport=newer_transport)
        assert newer_client.compatibility() == {
            "compatible": False, "reasons": ["Core version is incompatible"]
        }

        bad_token_client = CoreRegistryClient("http://localhost/api/v1", token="not-a-valid-jwt",
                                              transport=transport)
        with pytest.raises(CoreRegistryError) as error:
            bad_token_client.compatibility()
        assert error.value.status == 401
        assert "not-a-valid-jwt" not in str(error.value)
        assert "not-a-valid-jwt" not in json.dumps(error.value.payload)
    finally:
        database.unlink(missing_ok=True)
        if not any(state_dir.iterdir()):
            state_dir.rmdir()


@pytest.mark.parametrize("url", [
    "http://example.test/api/v1",
    "https://user:password@core.example/api/v1",
    "https://core.example/api/v2",
    "https://core.example/api/v1?token=leak",
])
def test_core_client_rejects_unsafe_or_unversioned_urls(url):
    with pytest.raises(ValueError):
        CoreRegistryClient(url, token="test-token")


def test_core_client_requires_bearer_credential_before_calling_transport():
    called = []
    with pytest.raises(ValueError):
        CoreRegistryClient("http://localhost/api/v1", transport=lambda *args: called.append(args))
    assert called == []


@pytest.mark.parametrize(("status", "body", "error_code"), [
    (200, b"<html>not json</html>", "invalid_json_response"),
    (200, b"[]", "invalid_response_type"),
    (200, b'{"compatible":"yes","reasons":[]}', "invalid_response_contract"),
    (200, b'{"compatible":false,"reasons":[]}', "invalid_response_contract"),
    (201, b'{"compatible":true,"reasons":[]}', "invalid_response_contract"),
    (200, b"x" * (64 * 1024 + 1), "response_too_large"),
])
def test_core_client_rejects_malformed_or_unbounded_success_responses(status, body, error_code):
    client = CoreRegistryClient(
        "http://localhost/api/v1",
        token="test-only-token",
        transport=lambda *_args: (status, body),
    )
    with pytest.raises(CoreRegistryError) as error:
        client.compatibility()
    assert error.value.payload == {"error": error_code}


def test_core_registration_rejects_success_body_for_another_laboratory():
    client = CoreRegistryClient(
        "http://localhost/api/v1",
        token="test-only-token",
        transport=lambda *_args: (201, b'{"id":"another-lab"}'),
    )
    with pytest.raises(CoreRegistryError) as error:
        client.register()
    assert error.value.payload == {"error": "invalid_response_contract"}


def test_core_error_bodies_never_echo_credentials_in_exceptions():
    token = "test-only-secret-token"
    body = json.dumps({"error": "invalid_token", "message": f"Bearer {token}"}).encode()
    client = CoreRegistryClient("http://localhost/api/v1", token=token,
                                transport=lambda *_args: (401, body))
    with pytest.raises(CoreRegistryError) as error:
        client.compatibility()
    assert token not in str(error.value)
    assert token not in json.dumps(error.value.payload)
