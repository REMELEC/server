"""JSON Schema validation of the REMELEC documents (remelec.*/1)."""
import json
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from . import SCHEMA_DIR

BY_KIND = {
    "remelec.components/1": "components.schema.json",
    "remelec.inventory/1": "inventory.schema.json",
    "remelec.breadboard/1": "breadboard.schema.json",
    "remelec.netlist/1": "netlist.schema.json",
    "remelec.station-plan/1": "station-plan.schema.json",
    "remelec.validation/1": "validation-report.schema.json",
    "remelec.practice/1": "practice.schema.json",
}


@lru_cache(maxsize=1)
def _registry():
    schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in SCHEMA_DIR.glob("*.schema.json")}
    resources = [(s["$id"], Resource.from_contents(s)) for s in schemas.values()]
    resources += [(name, Resource.from_contents(s)) for name, s in schemas.items()]
    return schemas, Registry().with_resources(resources)


@lru_cache(maxsize=None)
def validator(schema_file):
    schemas, registry = _registry()
    return Draft202012Validator(schemas[schema_file], registry=registry, format_checker=FormatChecker())


def errors(doc, kind=None):
    """List of human-readable schema errors ([] if valid). kind defaults to doc['schema']."""
    kind = kind or (doc.get("schema") if isinstance(doc, dict) else None)
    if kind not in BY_KIND:
        return [f"unknown document kind {kind!r}"]
    return [f"{e.json_path}: {e.message}" for e in validator(BY_KIND[kind]).iter_errors(doc)]
