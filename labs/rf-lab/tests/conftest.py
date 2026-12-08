from __future__ import annotations

import sys
from pathlib import Path

import pytest

LAB_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = LAB_ROOT.parents[1]
CORE_ROOT = REPO_ROOT / "core"
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))


@pytest.fixture
def client():
    from rf_lab.api import create_app

    app = create_app(database=":memory:")
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client
    app.extensions["rf_lab_store"].close()
