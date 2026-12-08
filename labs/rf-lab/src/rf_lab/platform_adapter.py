"""Authenticated client for the existing REMELEC Core v1 registry API."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


class PlatformAdapterError(RuntimeError):
    """Core could not be contacted or rejected the authenticated request."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class CoreRegistryAdapter:
    """Use only the authenticated registry routes defined by Core API v1.

    The bearer token is supplied by the deployment/operator; this lab never
    creates, guesses or refreshes Core credentials.
    """

    def __init__(self, base_url: str, bearer_token: str, timeout: float = 5.0):
        parsed = urllib.parse.urlsplit(base_url)
        local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if parsed.scheme != "https" and not local_http:
            raise ValueError("Core URL must use HTTPS (HTTP is allowed only on loopback)")
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Core URL must be an origin/base path without credentials or query")
        if not isinstance(bearer_token, str) or not bearer_token.strip() or bearer_token != bearer_token.strip():
            raise ValueError("an explicit trimmed Core bearer token is required")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 30:
            raise ValueError("timeout must be greater than 0 and at most 30 seconds")
        self.base_url = base_url.rstrip("/")
        self._token = bearer_token
        self.timeout = float(timeout)
        self._opener = urllib.request.build_opener(_NoRedirect)

    @classmethod
    def from_token_file(cls, base_url: str, token_file: str | Path, timeout: float = 5.0):
        token = Path(token_file).read_text(encoding="utf-8").strip()
        return cls(base_url, token, timeout)

    def _call(self, method: str, path: str, payload: dict[str, Any] | None = None,
              scope: str = "laboratories:read") -> dict[str, Any]:
        data = json.dumps(payload, allow_nan=False).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                body = response.read(1024 * 1024 + 1)
                if len(body) > 1024 * 1024:
                    raise PlatformAdapterError("Core response exceeded 1 MiB")
                result = json.loads(body or b"{}")
                if not isinstance(result, dict):
                    raise PlatformAdapterError("Core returned a non-object response")
                return result
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read(65536) or b"{}")
            except (ValueError, UnicodeDecodeError):
                body = {}
            message = body.get("error", "Core rejected request") if isinstance(body, dict) else "Core rejected request"
            raise PlatformAdapterError(f"Core HTTP {error.code}: {message}") from error
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise PlatformAdapterError(f"Core {scope} request failed: {error}") from error

    def check_compatibility(self, laboratory_id: str = "remelec-rf") -> dict[str, Any]:
        """Read the registered manifest and Core's version/dependency verdict."""
        encoded_id = urllib.parse.quote(laboratory_id, safe="")
        manifest = self._call("GET", f"/api/v1/laboratories/{encoded_id}")
        compatibility = self._call("GET", f"/api/v1/laboratories/{encoded_id}/compatibility")
        if manifest.get("id") != laboratory_id or not isinstance(compatibility.get("compatible"), bool):
            raise PlatformAdapterError("Core response did not match the registry contract")
        return {"manifest": manifest, "compatibility": compatibility}

    def register_manifest(self, manifest: dict[str, Any]) -> dict[str, Any]:
        """Register a manifest via Core v1, requiring laboratories:write scope."""
        return self._call("POST", "/api/v1/laboratories", manifest, scope="laboratories:write")
