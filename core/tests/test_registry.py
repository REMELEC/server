import json
from pathlib import Path

import pytest

from remelec_core.registry import LabRegistry, RegistryError


ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "shared/contracts/schemas/lab-manifest.schema.json"


@pytest.fixture
def registry(tmp_path):
    return LabRegistry(tmp_path / "registry.sqlite3", json.loads(SCHEMA.read_text()))


def test_register_and_reload_without_importing_lab_code(registry, manifest, tmp_path):
    manifest.update(id="fictional-lab", export_module="nonexistent.untrusted.module")
    registry.register(manifest)
    manifest["name"] = "changed"
    assert registry.get("fictional-lab")["name"] != "changed"
    reloaded = LabRegistry(tmp_path / "registry.sqlite3", json.loads(SCHEMA.read_text()))
    assert reloaded.list() == [reloaded.get("fictional-lab")]


def test_registry_rejects_invalid_and_duplicate_manifests(registry, manifest):
    invalid = {**manifest, "schema_version": "99"}
    with pytest.raises(RegistryError, match="Invalid manifest"):
        registry.register(invalid)
    registry.register(manifest)
    with pytest.raises(RegistryError, match="already registered"):
        registry.register(manifest)
    with pytest.raises(RegistryError, match="not registered"):
        registry.get("missing")


def test_compatibility_fails_closed_for_transitional_metadata(registry, manifest):
    registry.register(manifest)
    result = registry.compatibility(manifest["id"], "0.1.0", "v1", set())
    assert not result.compatible
    assert "Core compatibility is undefined or invalid" in result.reasons


def test_compatibility_checks_versions_dependencies_and_status(registry, manifest):
    manifest["compatibility"] = {"remelec_core": ">=1.0.0 <2.0.0", "api": "v1"}
    manifest["dependencies"] = {"broker": "required", "ngspice": "optional"}
    registry.register(manifest)
    assert registry.compatibility(manifest["id"], "1.2.0", "v1", {"broker"}).compatible
    result = registry.compatibility(manifest["id"], "2.0.0", "v2", set())
    assert not result.compatible
    assert len(result.reasons) == 3
    with pytest.raises(ValueError, match="semantic version"):
        registry.compatibility(manifest["id"], "bad", "v1", set())
    manifest.update(id="planned-lab", status="planned")
    registry.register(manifest)
    assert not registry.compatibility("planned-lab", "1.2.0", "v1", {"broker"}).compatible
