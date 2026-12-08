"""Issues and validation reports (remelec.validation/1), with messages from the T4.5 catalog."""
import json
from functools import lru_cache

from .. import PACKAGE_DIR, VERSION

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


@lru_cache(maxsize=1)
def catalog():
    return json.loads((PACKAGE_DIR / "messages.json").read_text(encoding="utf-8"))["messages"]


class _Fill(dict):
    def __missing__(self, key):
        return "?"


def fmt(value):
    if isinstance(value, float):
        return f"{value:.3g}"
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v) for v in value)
    return str(value)


class Issue:
    def __init__(self, code, severity, params=None, where=None, values=None):
        self.code, self.severity = code, severity
        self.params = params or {}
        self.where = {k: sorted(set(v), key=str) for k, v in (where or {}).items() if v}
        self.values = values or {}

    def to_dict(self, lang="es"):
        entry = catalog()[self.code]
        texts = entry.get(lang) or entry["es"]
        fill = _Fill({k: fmt(v) for k, v in self.params.items()})
        out = {"code": self.code, "severity": self.severity,
               "message": texts["message"].format_map(fill)[:300], "where": self.where}
        hint = texts["hint"].format_map(fill)
        if hint:
            out["hint"] = hint[:300]
        if self.values:
            out["values"] = self.values
        return out


def build(issues, netlist_hash, mode, nets=None, lang="es"):
    issues = sorted(issues, key=lambda i: (SEVERITY_ORDER[i.severity], i.code))
    severities = {i.severity for i in issues}
    verdict = "refused" if "error" in severities else "warnings" if "warning" in severities else "ok"
    report = {"schema": "remelec.validation/1", "verdict": verdict, "mode": mode, "validator_version": VERSION,
              "netlist_hash": netlist_hash, "issues": [i.to_dict(lang) for i in issues]}
    if nets is not None:
        report["nets"] = nets
    return report
