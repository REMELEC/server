import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[3]
SCHEMAS = ROOT / "shared" / "contracts" / "schemas"


def date_time_format_checker():
    checker = FormatChecker()
    if "date-time" not in checker.checkers:
        pytest.fail(
            "jsonschema has no date-time format checker; install jsonschema[format] "
            "so timestamp formats are actually validated"
        )
    return checker


def validator(name):
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=date_time_format_checker())


def test_jsonschema_date_time_format_checker_is_available():
    assert "date-time" in FormatChecker().checkers, (
        "Install jsonschema[format] so timestamp formats are actually validated"
    )


@pytest.mark.parametrize(
    "name",
    ["session.schema.json", "activity.schema.json", "result.schema.json"],
)
def test_contract_schemas_are_valid_draft_2020_12(name):
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))

    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        (
            "session.schema.json",
            {
                "schema_version": "1.0",
                "session_id": "session-123",
                "laboratory_id": "lab-456",
                "status": "active",
                "created_at": "2026-12-08T18:00:00Z",
                "actor_id": "user-456",
                "context": {"source": "standalone"},
                "metadata": {"locale": "es"},
            },
        ),
        (
            "activity.schema.json",
            {
                "schema_version": "1.0",
                "activity_id": "activity-123",
                "session_id": "session-123",
                "activity_type": "item.opened",
                "occurred_at": "2026-12-08T18:01:00+01:00",
                "actor_id": "user-456",
                "data": {"item_id": "item-789"},
            },
        ),
        (
            "result.schema.json",
            {
                "schema_version": "1.0",
                "result_id": "result-123",
                "session_id": "session-123",
                "status": "completed",
                "created_at": "2026-12-08T18:02:00Z",
                "completed_at": "2026-12-08T18:03:00Z",
                "data": {"score": 0.95},
                "metadata": {"source": "local"},
            },
        ),
    ],
)
def test_contract_schemas_accept_valid_payloads(name, payload):
    assert validator(name).is_valid(payload)


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        (
            "session.schema.json",
            {
                "schema_version": "1.0",
                "session_id": "session-123",
                "status": "active",
                "created_at": "2026-12-08T18:00:00Z",
            },
        ),
        (
            "session.schema.json",
            {
                "schema_version": "1.0",
                "session_id": "session-123",
                "laboratory_id": "",
                "status": "active",
                "created_at": "2026-12-08T18:00:00Z",
            },
        ),
        (
            "session.schema.json",
            {
                "schema_version": "1.0",
                "status": "active",
                "created_at": "2026-12-08T18:00:00Z",
            },
        ),
        (
            "session.schema.json",
            {
                "schema_version": "2.0",
                "session_id": "session-123",
                "laboratory_id": "lab-456",
                "status": "active",
                "created_at": "2026-12-08T18:00:00Z",
            },
        ),
        (
            "session.schema.json",
            {
                "schema_version": "1.0",
                "session_id": "session-123",
                "laboratory_id": "lab-456",
                "status": "active",
                "created_at": "not-a-date",
            },
        ),
        (
            "session.schema.json",
            {
                "schema_version": "1.0",
                "session_id": "session-123",
                "laboratory_id": "lab-456",
                "status": "unknown",
                "created_at": "2026-12-08T18:00:00Z",
            },
        ),
        (
            "activity.schema.json",
            {
                "schema_version": "1.0",
                "activity_id": "activity-123",
                "activity_type": "item.opened",
                "occurred_at": "2026-12-08T18:01:00Z",
            },
        ),
        (
            "activity.schema.json",
            {
                "schema_version": "1.0",
                "activity_id": "activity-123",
                "session_id": "session-123",
                "activity_type": "",
                "occurred_at": "2026-12-08T18:01:00Z",
            },
        ),
        (
            "activity.schema.json",
            {
                "schema_version": "1.0",
                "activity_id": "activity-123",
                "session_id": "session-123",
                "activity_type": "item.opened",
                "occurred_at": "2026-12-08T18:01:00Z",
                "unexpected": True,
            },
        ),
        (
            "result.schema.json",
            {
                "schema_version": "1.0",
                "result_id": "result-123",
                "session_id": "session-123",
                "status": "unknown",
                "created_at": "2026-12-08T18:02:00Z",
            },
        ),
        (
            "result.schema.json",
            {
                "schema_version": "1.0",
                "result_id": "result-123",
                "session_id": "session-123",
                "status": "completed",
                "created_at": "2026-12-08T18:02:00Z",
                "data": [],
            },
        ),
    ],
)
def test_contract_schemas_reject_invalid_payloads(name, payload):
    assert list(validator(name).iter_errors(payload))
