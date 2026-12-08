import sys
import uuid
from pathlib import Path

import pytest


LAB = Path(__file__).resolve().parents[1]
ROOT = LAB.parents[1]
sys.path.insert(0, str(LAB / "src"))
sys.path.insert(0, str(ROOT / "core"))


@pytest.fixture
def app():
    state_dir = LAB / ".test-state"
    state_dir.mkdir(exist_ok=True)
    database = state_dir / f"session-{uuid.uuid4().hex}.sqlite3"
    from digital_lab.api import create_app

    application = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-key-not-for-production",
        "DIGITAL_LAB_DATABASE": str(database),
    })
    yield application
    for suffix in ("", "-wal", "-shm"):
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    if not any(state_dir.iterdir()):
        state_dir.rmdir()


@pytest.fixture
def client(app):
    return app.test_client()
