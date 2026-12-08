import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from wsgiref.simple_server import make_server

import pytest
from remelec_core.api import create_app as create_core_app
from remelec_core.registry import LabRegistry
from remelec_core.service_auth import ServiceAuth

from rf_lab.platform_adapter import CoreRegistryAdapter, PlatformAdapterError


def test_adapter_registers_and_checks_against_real_authenticated_core_api():
    lab_root = Path(__file__).resolve().parents[1]
    repo_root = lab_root.parents[1]
    registry_path = lab_root / f".core-test-{uuid.uuid4().hex}.sqlite3"
    schema = json.loads((repo_root / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
    auth = ServiceAuth(b"rf-lab-test-key-material-32-bytes!", "test-issuer", "test-core")
    registry = LabRegistry(registry_path, schema)
    core = create_core_app(
        registry, auth, core_version="0.1.0", api_version="v1", available_dependencies=set()
    )
    server = make_server("127.0.0.1", 0, core)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        write_token = auth.issue_token("rf-lab-test", {"laboratories:write"}, 60)
        writer = CoreRegistryAdapter(base_url, write_token)
        manifest = json.loads((lab_root / "manifest/lab.json").read_text())
        assert writer.register_manifest(manifest) == {"id": "remelec-rf"}

        read_token = auth.issue_token("rf-lab-test", {"laboratories:read"}, 60)
        reader = CoreRegistryAdapter(base_url, read_token)
        result = reader.check_compatibility()
        assert result["manifest"]["id"] == "remelec-rf"
        assert result["compatibility"] == {"compatible": True, "reasons": []}
        with pytest.raises(PlatformAdapterError, match="HTTP 401"):
            reader.register_manifest(manifest)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        registry_path.unlink(missing_ok=True)


def test_adapter_requires_token_and_secure_or_loopback_origin():
    with pytest.raises(ValueError, match="HTTPS"):
        CoreRegistryAdapter("http://core.example", "token")
    with pytest.raises(ValueError, match="token"):
        CoreRegistryAdapter("https://core.example", "")


def test_adapter_does_not_follow_redirects_or_forward_bearer_token():
    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.saw_token = self.headers.get("Authorization")
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/leak")
            self.end_headers()

        def log_message(self, _format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = CoreRegistryAdapter(f"http://127.0.0.1:{server.server_port}", "secret-test-token")
        with pytest.raises(PlatformAdapterError, match="HTTP 302"):
            client.check_compatibility()
        assert server.saw_token == "Bearer secret-test-token"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
