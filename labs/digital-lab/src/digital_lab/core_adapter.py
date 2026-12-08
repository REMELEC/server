"""Authenticated client for the existing REMELEC Core registry API only."""

import json
from importlib.resources import files
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_CORE_RESPONSE_BYTES = 64 * 1024


class CoreRegistryError(RuntimeError):
    def __init__(self, status, message, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _read_token(token=None, token_file=None):
    value = token
    if value is None and token_file:
        with open(token_file, encoding="utf-8") as secret_file:
            value = secret_file.read().strip()
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
        raise ValueError("Se requiere un bearer token de Core válido.")
    return value.strip()


def _validated_base_url(base_url):
    parts = urlsplit(base_url)
    if parts.username or parts.password or parts.query or parts.fragment or not parts.hostname:
        raise ValueError("La URL de Core no puede incluir credenciales, query o fragmento.")
    loopback = parts.hostname.casefold() in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
        raise ValueError("La integración con Core requiere HTTPS (HTTP solo se permite en loopback).")
    path = parts.path.rstrip("/")
    if not path.endswith("/api/v1"):
        raise ValueError("La URL de Core debe apuntar a su API versionada /api/v1.")
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


class CoreRegistryClient:
    """Register this lab or query its compatibility using Core-issued credentials.

    Core currently has no shared session, activity or result ingestion routes.
    This client deliberately does not pretend to forward those local records.
    """

    def __init__(self, base_url, token=None, token_file=None, transport=None, timeout=5):
        self.base_url = _validated_base_url(base_url)
        self.token = _read_token(token, token_file)
        self.transport = transport or self._http_transport
        self.timeout = timeout
        self._opener = build_opener(_NoRedirect())

    def _http_transport(self, method, path, body, headers, timeout):
        request = Request(self.base_url + path, data=body, method=method, headers=headers)
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return response.status, self._read_limited(response, response.status)
        except HTTPError as error:
            return error.code, self._read_limited(error, error.code)
        except (URLError, TimeoutError) as error:
            raise CoreRegistryError(503, "Core no está disponible.") from error

    @staticmethod
    def _read_limited(stream, status):
        body = stream.read(MAX_CORE_RESPONSE_BYTES + 1)
        if len(body) > MAX_CORE_RESPONSE_BYTES:
            raise CoreRegistryError(status, "Core devolvió una respuesta demasiado grande.",
                                    {"error": "response_too_large"})
        return body

    def _call(self, method, path, payload=None, expected_status=None):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8") if payload is not None else None
        status, response_body = self.transport(
            method,
            path,
            body,
            {
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            self.timeout,
        )
        if type(status) is not int or not 100 <= status <= 599:
            raise CoreRegistryError(502, "Core devolvió un estado HTTP inválido.",
                                    {"error": "invalid_http_status"})
        if not isinstance(response_body, (bytes, bytearray)):
            raise CoreRegistryError(status, "Core devolvió un cuerpo HTTP inválido.",
                                    {"error": "invalid_response_body"})
        if len(response_body) > MAX_CORE_RESPONSE_BYTES:
            raise CoreRegistryError(status, "Core devolvió una respuesta demasiado grande.",
                                    {"error": "response_too_large"})
        try:
            response = json.loads(response_body or b"{}")
        except (TypeError, ValueError):
            raise CoreRegistryError(status, "Core devolvió JSON inválido.",
                                    {"error": "invalid_json_response"}) from None
        if not isinstance(response, dict):
            raise CoreRegistryError(status, "Core devolvió una respuesta JSON que no es un objeto.",
                                    {"error": "invalid_response_type"})
        if status < 200 or status >= 300:
            code = response.get("error")
            if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", code):
                code = "core_request_failed"
            raise CoreRegistryError(status, f"Core request failed: {code}", {"error": code})
        if expected_status is not None and status != expected_status:
            raise CoreRegistryError(status, "Core devolvió un estado de éxito incompatible.",
                                    {"error": "invalid_response_contract"})
        return response

    def register(self):
        raw = files("digital_lab").joinpath("resources/manifest/lab.json").read_bytes()
        manifest = json.loads(raw)
        response = self._call("POST", "/laboratories", manifest, expected_status=201)
        if response.get("id") != manifest["id"]:
            raise CoreRegistryError(502, "Core devolvió una respuesta de registro incompatible.",
                                    {"error": "invalid_response_contract"})
        return {"id": manifest["id"]}

    def compatibility(self, laboratory_id="remelec-digital"):
        response = self._call("GET", f"/laboratories/{quote(laboratory_id, safe='')}/compatibility",
                              expected_status=200)
        compatible = response.get("compatible")
        reasons = response.get("reasons")
        if (type(compatible) is not bool or not isinstance(reasons, list)
                or not all(isinstance(reason, str) for reason in reasons)
                or compatible != (not reasons)):
            raise CoreRegistryError(502, "Core devolvió una respuesta de compatibilidad incompatible.",
                                    {"error": "invalid_response_contract"})
        return {"compatible": compatible, "reasons": reasons}
