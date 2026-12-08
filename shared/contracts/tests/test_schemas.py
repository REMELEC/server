import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]
SCHEMAS = ROOT / "shared" / "contracts" / "schemas"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validator(name):
    schema = load_json(SCHEMAS / name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_all_lab_manifests_validate():
    check = validator("lab-manifest.schema.json")
    manifests = [
        ROOT / "labs" / "analog-lab" / "manifest" / "lab.json",
        ROOT / "labs" / "digital-lab" / "manifest" / "lab.json",
        ROOT / "labs" / "rf-lab" / "manifest" / "lab.json",
        ROOT / "labs" / "remelec-analog" / "lab.json",
    ]

    for path in manifests:
        assert not list(check.iter_errors(load_json(path))), path


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "Invalid ID"),
        ("id", "valid-id\n"),
        ("version", "1.0"),
        ("schema_version", "2.0"),
    ],
)
def test_manifest_rejects_invalid_identifiers_and_versions(field, value):
    check = validator("lab-manifest.schema.json")
    manifest = load_json(ROOT / "labs" / "analog-lab" / "manifest" / "lab.json")
    manifest[field] = value

    assert list(check.iter_errors(manifest))


@pytest.mark.parametrize(
    ("version", "valid"),
    [
        ("1.2.3", True),
        ("1.2.3-alpha.1+build.001", True),
        ("1.2.3-0", True),
        ("1.2.3-01", False),
        ("1.2.3-alpha..1", False),
        ("1.2.3+build..1", False),
        ("1.2.3-.", False),
        ("1.2.3\n", False),
    ],
)
def test_manifest_version_uses_semantic_versioning(version, valid):
    check = validator("lab-manifest.schema.json")
    manifest = load_json(ROOT / "labs" / "analog-lab" / "manifest" / "lab.json")
    manifest["version"] = version

    assert check.is_valid(manifest) is valid


def test_manifest_rejects_unknown_fields():
    check = validator("lab-manifest.schema.json")
    manifest = load_json(ROOT / "labs" / "analog-lab" / "manifest" / "lab.json")
    manifest["privileged"] = True

    assert not check.is_valid(manifest)


def test_lde_export_contract_accepts_current_export_shape():
    check = validator("lde-export.schema.json")
    export = load_json(ROOT / "build" / "exports" / "remelec-analog" / "lde.json")

    assert not list(check.iter_errors(export))


def test_station_registry_contract_accepts_current_export_shape():
    check = validator("station-registry.schema.json")
    export = load_json(ROOT / "build" / "exports" / "remelec-analog" / "stations.json")

    assert not list(check.iter_errors(export))


def test_contract_schemas_reject_missing_required_export_sections():
    assert list(validator("lde-export.schema.json").iter_errors({"laboratories": {}}))
    assert list(validator("station-registry.schema.json").iter_errors({}))
