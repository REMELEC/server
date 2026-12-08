import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

LAB = Path(__file__).resolve().parents[1]
ROOT = LAB.parents[1]
SAME_ORIGIN = "http://localhost"


def and_circuit():
    return {
        "schema_version": "1.0",
        "nodes": [
            {"node_id": "a", "type": "INPUT", "label": "A", "x": 20, "y": 50, "value": False},
            {"node_id": "b", "type": "INPUT", "label": "B", "x": 20, "y": 150, "value": False},
            {"node_id": "and", "type": "AND", "label": "G1", "x": 300, "y": 100},
            {"node_id": "y", "type": "OUTPUT", "label": "Y", "x": 700, "y": 100},
        ],
        "connections": [
            {"from": {"node_id": "a", "pin": 0}, "to": {"node_id": "and", "pin": 0}},
            {"from": {"node_id": "b", "pin": 0}, "to": {"node_id": "and", "pin": 1}},
            {"from": {"node_id": "and", "pin": 0}, "to": {"node_id": "y", "pin": 0}},
        ],
    }


def test_versioned_public_routes_and_write_csrf(client):
    manifest_response = client.get("/api/v1/manifest")
    assert manifest_response.status_code == 200
    assert manifest_response.get_json()["version"] == "0.1.0"
    assert client.get("/api/v1/health").get_json() == {"success": True}
    same_origin = {"Origin": SAME_ORIGIN}
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=same_origin).status_code == 401

    session = client.get("/api/v1/session").get_json()
    headers = {"X-CSRF-Token": session["csrf"], "Content-Type": "application/json", **same_origin}
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=same_origin).status_code == 403
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=headers).status_code == 200
    assert client.post("/api/v1/circuit/validate", json={}, headers=headers).get_json()["valid"] is True


def test_simulation_truth_table_analyzer_and_practice_use_real_logic(client):
    session = client.get("/api/v1/session").get_json()
    headers = {"X-CSRF-Token": session["csrf"], "Content-Type": "application/json",
               "Origin": SAME_ORIGIN}
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=headers).status_code == 200

    simulated = client.post("/api/v1/circuit/simulate", json={"inputs": {"a": True, "b": True}},
                            headers=headers)
    assert simulated.status_code == 200
    assert simulated.get_json()["simulation"]["outputs"] == {"Y": True}
    table = client.get("/api/v1/circuit/truth-table").get_json()
    assert [row["outputs"]["Y"] for row in table["rows"]] == [False, False, False, True]
    analyzer = client.post("/api/v1/circuit/analyzer", json={"samples": 4}, headers=headers).get_json()
    assert analyzer["analysis"]["signals"]["Y"] == [0, 0, 0, 1]

    check = client.post("/api/v1/practices/and-gate/check", json={}, headers=headers).get_json()["check"]
    assert check["passed"] is True
    failed = client.post("/api/v1/practices/xor-gate/check", json={}, headers=headers).get_json()["check"]
    assert failed["passed"] is False
    assert client.get("/api/v1/practices/not-real").status_code == 404

    schemas = {
        "session": session["session"],
        "activity": client.get("/api/v1/activities").get_json()["activities"][0],
        "result": client.get("/api/v1/results").get_json()["results"][0],
    }
    for contract, record in schemas.items():
        schema = json.loads((ROOT / "shared/contracts/schemas" / f"{contract}.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(record)
    assert all(record["schema_version"] == "1.0" for record in schemas.values())
    invalid_session = {**schemas["session"], "created_at": "2026-99-99T99:99:99Z"}
    session_schema = json.loads((ROOT / "shared/contracts/schemas/session.schema.json").read_text())
    with pytest.raises(ValidationError):
        Draft202012Validator(session_schema, format_checker=FormatChecker()).validate(invalid_session)


def test_invalid_graph_and_adversarial_requests_get_clear_errors(client):
    session = client.get("/api/v1/session").get_json()
    headers = {"X-CSRF-Token": session["csrf"], "Content-Type": "application/json", "Origin": SAME_ORIGIN}
    invalid = and_circuit()
    invalid["connections"].append({"from": {"node_id": "and", "pin": 0},
                                   "to": {"node_id": "and", "pin": 8}})
    assert client.put("/api/v1/circuit", json=invalid, headers=headers).status_code == 200
    response = client.post("/api/v1/circuit/validate", json={}, headers=headers)
    assert response.status_code == 422
    assert "invalid_input_pin" in {issue["code"] for issue in response.get_json()["issues"]}
    assert response.get_json()["message"]
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=headers).status_code == 200
    assert client.post("/api/v1/circuit/simulate", json={"inputs": {"a": 1}}, headers=headers).status_code == 400
    assert client.put("/api/v1/circuit", data="[]", headers=headers).status_code == 400
    assert client.post("/api/v1/circuit/analyzer", json={"samples": 100000}, headers=headers).status_code == 400


def test_browser_sessions_cannot_read_or_overwrite_each_others_circuits(app):
    first = app.test_client()
    second = app.test_client()
    first_session = first.get("/api/v1/session").get_json()
    second_session = second.get("/api/v1/session").get_json()
    first_headers = {"X-CSRF-Token": first_session["csrf"], "Content-Type": "application/json",
                     "Origin": SAME_ORIGIN}
    assert first_session["session"]["session_id"] != second_session["session"]["session_id"]
    assert first.put("/api/v1/circuit", json=and_circuit(), headers=first_headers).status_code == 200
    assert first.get("/api/v1/circuit").get_json()["circuit"]["nodes"]
    assert second.get("/api/v1/circuit").get_json()["circuit"] == {
        "schema_version": "1.0", "nodes": [], "connections": []
    }


def test_manifest_source_packaged_copy_and_shared_schema_match():
    source = json.loads((LAB / "manifest/lab.json").read_text())
    packed = json.loads((LAB / "src/digital_lab/resources/manifest/lab.json").read_text())
    assert source == packed
    schema = json.loads((ROOT / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
    Draft202012Validator(schema).validate(source)
    assert source["deployment"]["port"] == 8080
    assert source["version"] == "0.1.0"
    assert not (LAB / "lab.json").exists()


def test_host_and_origin_checks_block_dns_rebinding_and_cross_origin_writes(client):
    assert client.get("/api/v1/health", headers={"Host": "attacker.invalid"}).status_code == 403
    assert client.get("/api/v1/health", headers={"Origin": "http://attacker.invalid"}).status_code == 403
    session = client.get("/api/v1/session").get_json()
    csrf = {"X-CSRF-Token": session["csrf"], "Content-Type": "application/json"}
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=csrf).status_code == 403
    hostile_origin = {**csrf, "Origin": "http://attacker.invalid"}
    assert client.put("/api/v1/circuit", json=and_circuit(), headers=hostile_origin).status_code == 403
