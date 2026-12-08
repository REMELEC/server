import json
import math
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker


def test_health_and_packaged_frontend(client):
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json["laboratory_id"] == "remelec-rf"
    page = client.get("/")
    assert page.status_code == 200
    assert b"Carta de Smith" in page.data
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/assets/style.css").status_code == 200


def test_manifest_route_returns_packaged_manifest(client):
    manifest = json.loads((Path(__file__).resolve().parents[1] / "src/rf_lab/resources/lab.json").read_text())
    response = client.get("/api/v1/manifest")
    assert response.status_code == 200
    assert response.json == manifest


@pytest.mark.parametrize("count", [2, 3])
def test_sweep_extreme_range_does_not_overflow(client, count):
    response = client.post("/api/v1/network/sweep", json={
        "start_hz": 1e-300, "stop_hz": 1e300, "points": count, "reference_ohms": 50,
        "elements": [{"topology": "series", "component": "resistor", "value": 50}],
    })
    assert response.status_code == 200
    points = response.json["points"]
    assert points[0]["frequency_hz"] == 1e-300
    assert points[-1]["frequency_hz"] == 1e300
    if count == 3:
        assert points[1]["frequency_hz"] == pytest.approx(1)
    assert all(math.isfinite(p["s_parameters"]["S21_magnitude"]) for p in points)


@pytest.mark.parametrize(("topology", "component"), [
    ("series", "capacitor"), ("shunt", "inductor"),
    ("series", "inductor"), ("shunt", "capacitor"),
])
def test_sweep_unrepresentable_reactive_values_are_rejected(client, topology, component):
    response = client.post("/api/v1/network/sweep", json={
        "start_hz": 5e-324, "stop_hz": 1e-323, "points": 2, "reference_ohms": 50,
        "elements": [{"topology": topology, "component": component, "value": 5e-324}],
    })
    assert response.status_code == 400
    assert response.json["error"] == "invalid_request"


def test_sweep_element_limit(client):
    element = {"topology": "series", "component": "resistor", "value": 50}
    payload = {"start_hz": 1, "stop_hz": 2, "points": 2,
               "reference_ohms": 50, "elements": [element] * 33}
    response = client.post("/api/v1/network/sweep", json=payload)
    assert response.status_code == 400
    assert "32" in response.json["message"]
    payload["elements"] = [element] * 32
    assert client.post("/api/v1/network/sweep", json=payload).status_code == 200


@pytest.mark.parametrize(("path", "payload"), [
    ("/api/v1/network/abcd-to-s", {
        "abcd": {"A": 1, "B": 1e308, "C": 1e308, "D": 1}, "reference_ohms": 50,
    }),
    ("/api/v1/network/abcd-to-s", {
        "abcd": {"A": 1, "B": 1, "C": 0, "D": 1}, "reference_ohms": 5e-324,
    }),
    ("/api/v1/network/abcd-to-s", {
        "abcd": {"A": 1e-200, "B": 0, "C": 0, "D": 1e-200}, "reference_ohms": 50,
    }),
    ("/api/v1/load/analyze", {
        "impedance": {"real": 1e308, "imag": 0}, "reference_ohms": 1e308,
    }),
])
def test_extreme_values_fail_closed_without_nonfinite_results(client, path, payload):
    response = client.post(path, json=payload)
    assert response.status_code == 400
    assert response.json["error"] == "invalid_request"


@pytest.mark.parametrize("headers", [
    {"Host": "attacker.example:8086"},
    {"Host": "127.0.0.1.attacker.example:8086"},
    {"Host": "localhost:8086", "Origin": "https://attacker.example"},
    {"Host": "localhost:8086", "Origin": "http://localhost:9999"},
    {"Host": "localhost:8086", "Origin": "null"},
])
def test_local_interface_rejects_bad_host_and_origin(client, headers):
    assert client.post("/api/v1/sessions", json={}, headers=headers).status_code == 403


def test_local_interface_rejects_remote_address_and_ignores_forwarded_headers(client):
    response = client.get("/api/v1/health", headers={
        "Host": "localhost", "X-Forwarded-For": "127.0.0.1",
    }, environ_overrides={"REMOTE_ADDR": "192.0.2.1"})
    assert response.status_code == 403
    assert client.post("/api/v1/sessions", json={}, headers={
        "Host": "localhost:8086", "Origin": "http://localhost:8086",
    }).status_code == 201


def test_docker_peer_must_be_explicit_and_host_origin_checks_still_apply():
    from rf_lab.api import create_app

    app = create_app(database=":memory:", docker_peer="172.17.0.1")
    app.config["TESTING"] = True
    with app.test_client() as client:
        def request_from(remote, headers=None):
            return client.post("/api/v1/sessions", json={}, headers=headers or {
                "Host": "127.0.0.1:8086", "Origin": "http://127.0.0.1:8086",
            }, environ_overrides={"REMOTE_ADDR": remote})

        assert request_from("172.17.0.1").status_code == 201
        assert request_from("172.17.0.2").status_code == 403
        assert request_from("192.0.2.1").status_code == 403
        assert request_from("172.17.0.1", {"Host": "attacker.example:8086"}).status_code == 403
        assert request_from("172.17.0.1", {
            "Host": "127.0.0.1:8086", "Origin": "https://attacker.example",
        }).status_code == 403
        assert request_from("127.0.0.1").status_code == 201
    app.extensions["rf_lab_store"].close()


@pytest.mark.parametrize("peer", ["0.0.0.0/0", "172.17.0.0/16", "8.8.8.8",
                                  "127.0.0.1", "localhost", ""])
def test_docker_peer_requires_one_private_non_loopback_ipv4_address(peer):
    from rf_lab.api import create_app

    with pytest.raises(ValueError):
        create_app(database=":memory:", docker_peer=peer)


def test_load_route_supports_complex_and_ideal_boundary_loads(client):
    result = client.post("/api/v1/load/analyze", json={
        "impedance": {"real": 75, "imag": 25}, "reference_ohms": 50,
    })
    assert result.status_code == 200
    assert result.json["reflection_coefficient"]["real"] == 3 / 13
    assert client.post("/api/v1/load/analyze", json={
        "impedance": {"kind": "open"}, "reference_ohms": 50,
    }).json["vswr_infinite"]
    assert client.post("/api/v1/load/analyze", json={
        "impedance": {"kind": "short"}, "reference_ohms": 50,
    }).json["reflection_coefficient"] == {"real": -1, "imag": 0}


def test_abcd_sweep_and_practice_routes(client):
    through = client.post("/api/v1/network/abcd-to-s", json={
        "abcd": {"A": 1, "B": 0, "C": 0, "D": 1}, "reference_ohms": 50,
    })
    assert through.status_code == 200
    assert through.json["s_parameters"]["S21"] == {"real": 1, "imag": 0}
    sweep = client.post("/api/v1/network/sweep", json={
        "start_hz": 1e6, "stop_hz": 1e7, "points": 3, "reference_ohms": 50,
        "elements": [{"topology": "series", "component": "resistor", "value": 50}],
    })
    assert sweep.status_code == 200
    assert len(sweep.json["points"]) == 3
    assert client.get("/api/v1/practices").json["practices"]
    assert client.post("/api/v1/practices/matched-load/check",
                       json={"answer": {"real": 0, "imag": 0}}).json["correct"]


def test_validation_returns_client_errors_instead_of_server_errors(client):
    invalids = [
        ("/api/v1/load/analyze", {"impedance": {"real": 50, "imag": 0}, "reference_ohms": 0}),
        ("/api/v1/load/analyze", {"impedance": {"kind": "open", "other": 1}, "reference_ohms": 50}),
        ("/api/v1/network/abcd-to-s", {"abcd": {"A": 1, "B": 0, "C": 0, "D": -1}, "reference_ohms": 50}),
        ("/api/v1/network/sweep", {
            "start_hz": 0, "stop_hz": 10, "points": 2, "reference_ohms": 50,
            "elements": [{"topology": [], "component": "resistor", "value": 10}],
        }),
        ("/api/v1/practices/matched-load/check", {"answer": "not a complex number"}),
    ]
    for path, payload in invalids:
        response = client.post(path, json=payload)
        assert response.status_code == 400
        assert response.json["error"] == "invalid_request"
    malformed = client.post("/api/v1/load/analyze", data='{"impedance": NaN, "reference_ohms": 50}',
                            content_type="application/json")
    assert malformed.status_code == 400


def test_session_activity_and_result_contract_records_are_isolated(client):
    first = client.post("/api/v1/sessions", json={"actor_id": "learner"})
    second = client.post("/api/v1/sessions", json={})
    assert first.status_code == second.status_code == 201
    session = first.json
    assert session["schema_version"] == "1.0"
    assert session["laboratory_id"] == "remelec-rf"
    activity = client.post(f"/api/v1/sessions/{session['session_id']}/activities", json={
        "activity_type": "practice.attempt", "data": {"correct": True},
    })
    result = client.post(f"/api/v1/sessions/{session['session_id']}/results", json={
        "status": "completed", "data": {"score": 1},
    })
    assert activity.status_code == result.status_code == 201
    assert activity.json["schema_version"] == result.json["schema_version"] == "1.0"
    assert activity.json["session_id"] == result.json["session_id"] == session["session_id"]
    repo_root = Path(__file__).resolve().parents[3]
    for schema_name, record in (
        ("session", session),
        ("activity", activity.json),
        ("result", result.json),
    ):
        schema = json.loads(
            (repo_root / f"shared/contracts/schemas/{schema_name}.schema.json").read_text()
        )
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(record)
    assert len(client.get(f"/api/v1/sessions/{session['session_id']}/activities").json["activities"]) == 1
    assert len(client.get(f"/api/v1/sessions/{session['session_id']}/results").json["results"]) == 1
    assert client.get(f"/api/v1/sessions/{second.json['session_id']}/activities").json["activities"] == []
    assert client.get("/api/v1/sessions/missing").status_code == 404
    assert client.post("/api/v1/sessions/missing/activities",
                       json={"activity_type": "test"}).status_code == 404


def test_contract_endpoints_reject_bad_shapes(client):
    session_id = client.post("/api/v1/sessions", json={}).json["session_id"]
    assert client.post(f"/api/v1/sessions/{session_id}/activities",
                       json={"activity_type": 1}).status_code == 400
    assert client.post(f"/api/v1/sessions/{session_id}/results",
                       json={"status": []}).status_code == 400
    assert client.post("/api/v1/sessions", json={"metadata": []}).status_code == 400
    response = client.post(f"/api/v1/sessions/{session_id}/activities", json={
        "activity_type": "attempt", "data": {"invalid": float("nan")},
    })
    assert response.status_code == 400
