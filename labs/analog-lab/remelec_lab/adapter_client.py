"""Client of the platform's station adapter (internal network adapter_api, bearer token)."""
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


class AdapterError(Exception):
    def __init__(self, status, message, payload=None):
        super().__init__(message)
        self.status, self.message, self.payload = status, message, payload or {}


def _secret(path, fallback=""):
    if path and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8").strip()
    return fallback


class AdapterClient:
    def __init__(self, url, token=None, token_file=None, admin_token=None, admin_token_file=None):
        self.url = url.rstrip("/")
        self.token = token or _secret(token_file)
        self.admin_token = admin_token or _secret(admin_token_file)

    def _call(self, method, path, payload=None, timeout=10, admin=False):
        token = self.admin_token if admin else self.token
        if not token:
            raise AdapterError(500, "adapter token missing")
        body = json.dumps(payload).encode() if payload is not None else None
        req = Request(self.url + path, data=body, method=method,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read() or b"{}")
        except HTTPError as err:
            try:
                data = json.loads(err.read() or b"{}")
            except ValueError:
                data = {}
            raise AdapterError(err.code, data.get("message", f"adapter answered {err.code}"), data) from err
        except (URLError, TimeoutError) as err:
            raise AdapterError(503, "adapter unreachable") from err

    @staticmethod
    def _sid(session_id):
        return quote(session_id, safe="")

    def reserve(self, session_id, experiment_id, requirements=()):
        return self._call("POST", "/v1/sessions", {"session_id": session_id, "experiment_id": experiment_id,
                                                    "requirements": list(requirements)})

    def heartbeat(self, session_id):
        return self._call("POST", f"/v1/sessions/{self._sid(session_id)}/heartbeat", {})

    def status(self, session_id):
        return self._call("GET", f"/v1/sessions/{self._sid(session_id)}/status")

    def command(self, session_id, operation, parameters=None, wait=10):
        """Publish a command and wait for its result. Returns the command record (state, result)."""
        out = self._call("POST", f"/v1/sessions/{self._sid(session_id)}/commands?wait={int(wait)}",
                         {"operation": operation, "parameters": parameters or {}}, timeout=wait + 5)
        return out["command"]

    def capture(self, session_id, capture_id):
        return self._call("GET", f"/v1/sessions/{self._sid(session_id)}/captures/{int(capture_id)}")

    def events(self, session_id, after=0):
        return self._call("GET", f"/v1/sessions/{self._sid(session_id)}/events?after={int(after)}")

    def dispose(self, session_id):
        return self._call("DELETE", f"/v1/sessions/{self._sid(session_id)}", timeout=20)

    def stations(self):
        return self._call("GET", "/v1/admin/stations", admin=True)

    def selftest(self, station_id, operator):
        """S8: start selftest.chain + selftest.paths on one station; the result appears in stations()."""
        return self._call("POST", f"/v1/admin/stations/{quote(station_id, safe='')}/selftest",
                          {"operator": operator}, admin=True)

    def clear_quarantine(self, station_id, operator, note):
        return self._call("POST", f"/v1/admin/stations/{quote(station_id, safe='')}/quarantine/clear",
                          {"operator": operator, "note": note}, admin=True)
