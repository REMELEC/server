import json
from pathlib import Path

from jsonschema import Draft202012Validator


def test_manifest_matches_shared_contract_and_declares_real_container_port():
    lab_root = Path(__file__).resolve().parents[1]
    repo_root = lab_root.parents[1]
    manifest = json.loads((lab_root / "manifest" / "lab.json").read_text())
    packaged_manifest = json.loads(
        (lab_root / "src/rf_lab/resources/lab.json").read_text()
    )
    schema = json.loads((repo_root / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
    Draft202012Validator(schema).validate(manifest)
    assert packaged_manifest == manifest
    assert manifest["version"] == "0.1.0"
    assert manifest["compatibility"] == {"remelec_core": ">=0.1.0 <0.2.0", "api": "v1"}
    assert manifest["deployment"]["port"] == 8086
    assert manifest["health"] == "/api/v1/health"
    assert not (lab_root / "lab.json").exists()
