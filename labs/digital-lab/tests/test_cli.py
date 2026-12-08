import json
import os
from pathlib import Path
import stat
import uuid

from digital_lab.cli import main
from digital_lab.store import LocalStore


LAB = Path(__file__).resolve().parents[1]


def test_offline_cli_validates_and_simulates_a_circuit(capsys):
    state_dir = LAB / ".test-state"
    state_dir.mkdir(exist_ok=True)
    circuit_file = state_dir / f"cli-{uuid.uuid4().hex}.json"
    circuit = {
        "schema_version": "1.0",
        "nodes": [
            {"node_id": "input", "type": "INPUT", "label": "A", "x": 20, "y": 20, "value": False},
            {"node_id": "not", "type": "NOT", "label": "NOT", "x": 240, "y": 20},
            {"node_id": "output", "type": "OUTPUT", "label": "Y", "x": 500, "y": 20},
        ],
        "connections": [
            {"from": {"node_id": "input", "pin": 0}, "to": {"node_id": "not", "pin": 0}},
            {"from": {"node_id": "not", "pin": 0}, "to": {"node_id": "output", "pin": 0}},
        ],
    }
    try:
        circuit_file.write_text(json.dumps(circuit), encoding="utf-8")
        assert main(["validate", str(circuit_file)]) == 0
        assert json.loads(capsys.readouterr().out)["valid"] is True
        assert main(["simulate", str(circuit_file), "--inputs", '{"input":true}']) == 0
        assert json.loads(capsys.readouterr().out)["outputs"] == {"Y": False}
    finally:
        circuit_file.unlink(missing_ok=True)
        if not any(state_dir.iterdir()):
            state_dir.rmdir()


def test_local_sqlite_store_preserves_session_circuit_between_instances():
    state_dir = LAB / ".test-state"
    state_dir.mkdir(exist_ok=True)
    database = state_dir / f"persist-{uuid.uuid4().hex}.sqlite3"
    circuit = {"schema_version": "1.0", "nodes": [], "connections": []}
    try:
        first = LocalStore(database)
        first.ensure_session("session-isolated", "2026-01-01T00:00:00Z")
        first.save_circuit("session-isolated", circuit, "2026-01-01T00:00:01Z")
        assert LocalStore(database).get_circuit("session-isolated") == circuit
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{database}{suffix}").unlink(missing_ok=True)
        if not any(state_dir.iterdir()):
            state_dir.rmdir()


def test_default_session_signing_secret_is_persistent_and_private():
    state_dir = LAB / ".test-state"
    state_dir.mkdir(exist_ok=True)
    database = state_dir / f"secret-{uuid.uuid4().hex}.sqlite3"
    secret_file = Path(f"{database}.secret")
    try:
        first = LocalStore(database).load_or_create_secret()
        second = LocalStore(database).load_or_create_secret()
        assert len(first) == 48
        assert first == second
        if os.name == "posix":
            assert stat.S_IMODE(secret_file.stat().st_mode) == 0o600
    finally:
        database.unlink(missing_ok=True)
        secret_file.unlink(missing_ok=True)
        if not any(state_dir.iterdir()):
            state_dir.rmdir()


def test_new_database_and_directories_are_private_without_chmod_existing_paths():
    if os.name != "posix":
        return
    test_root = LAB / f".test-permissions-{uuid.uuid4().hex}"
    test_root.mkdir(mode=0o700)
    existing_dir = test_root / "existing"
    existing_dir.mkdir(mode=0o750)
    existing_database = existing_dir / "existing.sqlite3"
    descriptor = os.open(existing_database, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o640)
    os.close(descriptor)
    new_database = test_root / "new" / "nested" / "digital-lab.sqlite3"
    try:
        LocalStore(existing_database)
        LocalStore(new_database)
        assert stat.S_IMODE(existing_dir.stat().st_mode) == 0o750
        assert stat.S_IMODE(existing_database.stat().st_mode) == 0o640
        assert stat.S_IMODE((test_root / "new").stat().st_mode) == 0o700
        assert stat.S_IMODE((test_root / "new" / "nested").stat().st_mode) == 0o700
        assert stat.S_IMODE(new_database.stat().st_mode) == 0o600
    finally:
        existing_database.unlink(missing_ok=True)
        new_database.unlink(missing_ok=True)
        (test_root / "new" / "nested").rmdir()
        (test_root / "new").rmdir()
        existing_dir.rmdir()
        test_root.rmdir()


def test_existing_session_secret_is_not_chmodded():
    if os.name != "posix":
        return
    state_dir = LAB / ".test-state"
    state_dir.mkdir(exist_ok=True)
    database = state_dir / f"existing-secret-{uuid.uuid4().hex}.sqlite3"
    secret_file = Path(f"{database}.secret")
    descriptor = os.open(secret_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    with os.fdopen(descriptor, "wb") as file:
        file.write(b"s" * 48)
    try:
        try:
            LocalStore(database).load_or_create_secret()
        except ValueError as error:
            assert "permisos privados" in str(error)
        else:
            raise AssertionError("an exposed pre-existing secret must be rejected")
        assert stat.S_IMODE(secret_file.stat().st_mode) == 0o644
    finally:
        database.unlink(missing_ok=True)
        secret_file.unlink(missing_ok=True)
        if not any(state_dir.iterdir()):
            state_dir.rmdir()
