import pytest


@pytest.fixture
def manifest():
    return {
        "schema_version": "1.0",
        "id": "fictional-lab",
        "name": "Fictional Lab",
        "description": "A laboratory used to test generic integration",
        "version": "1.0.0",
        "category": "example",
        "status": "in-transition",
        "compatibility": {"remelec_core": "not-yet-versioned", "api": "v1"},
        "capabilities": [],
    }
