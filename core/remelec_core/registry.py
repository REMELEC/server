"""A data-only, persistent registry of laboratory manifests."""
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Collection

from jsonschema import Draft202012Validator, ValidationError
from semantic_version import NpmSpec, Version


class RegistryError(ValueError):
    """A manifest cannot be registered or looked up."""


class InvalidManifest(RegistryError):
    pass


class DuplicateLaboratory(RegistryError):
    pass


class UnknownLaboratory(RegistryError):
    pass


@dataclass(frozen=True)
class Compatibility:
    compatible: bool
    reasons: tuple[str, ...]


class LabRegistry:
    def __init__(self, database: str | Path, schema: dict):
        Draft202012Validator.check_schema(schema)
        self._validator = Draft202012Validator(schema)
        self._database = str(database)
        if self._database == ":memory:":
            raise ValueError("A persistent registry database path is required")
        with sqlite3.connect(self._database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS laboratories (id TEXT PRIMARY KEY, manifest TEXT NOT NULL)")

    def register(self, manifest: dict) -> None:
        try:
            self._validator.validate(manifest)
        except ValidationError as error:
            raise InvalidManifest(f"Invalid manifest: {error.message}") from error
        data = json.dumps(manifest, ensure_ascii=False, allow_nan=False)
        try:
            with sqlite3.connect(self._database) as db:
                db.execute("INSERT INTO laboratories (id, manifest) VALUES (?, ?)", (manifest["id"], data))
        except sqlite3.IntegrityError as error:
            raise DuplicateLaboratory(f"Laboratory already registered: {manifest['id']}") from error

    def get(self, laboratory_id: str) -> dict:
        with sqlite3.connect(self._database) as db:
            row = db.execute("SELECT manifest FROM laboratories WHERE id = ?", (laboratory_id,)).fetchone()
        if row is None:
            raise UnknownLaboratory(f"Laboratory not registered: {laboratory_id}")
        return json.loads(row[0])

    def list(self) -> list[dict]:
        with sqlite3.connect(self._database) as db:
            rows = db.execute("SELECT manifest FROM laboratories ORDER BY id").fetchall()
        return [json.loads(row[0]) for row in rows]

    def compatibility(self, laboratory_id: str, core_version: str, api_version: str,
                      available_dependencies: Collection[str]) -> Compatibility:
        manifest = self.get(laboratory_id)
        try:
            current = Version(core_version)
        except ValueError as error:
            raise ValueError("Core version must be a semantic version") from error
        reasons = []
        if manifest["status"] == "planned":
            reasons.append("Laboratory is planned, not deployable")
        required_core = manifest["compatibility"]["remelec_core"]
        try:
            matches = NpmSpec(required_core).match(current)
        except ValueError:
            reasons.append("Core compatibility is undefined or invalid")
        else:
            if not matches:
                reasons.append("Core version is incompatible")
        if manifest["compatibility"]["api"] != api_version:
            reasons.append("API version is incompatible")
        for dependency, requirement in manifest.get("dependencies", {}).items():
            if requirement == "required" and dependency not in available_dependencies:
                reasons.append(f"Required dependency is unavailable: {dependency}")
        return Compatibility(not reasons, tuple(reasons))
