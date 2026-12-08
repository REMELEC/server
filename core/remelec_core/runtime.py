"""Configured WSGI application factory for the registry API."""
import json
import os
from pathlib import Path

from .api import create_app
from .registry import LabRegistry
from .service_auth import ServiceAuth


def create_app_from_env():
    schema_path = os.environ["REMELEC_CORE_MANIFEST_SCHEMA"]
    database_path = os.environ["REMELEC_CORE_REGISTRY_DB"]
    core_version = os.environ["REMELEC_CORE_VERSION"]
    api_version = os.environ["REMELEC_CORE_API_VERSION"]
    dependencies = {item.strip() for item in os.environ["REMELEC_CORE_DEPENDENCIES"].split(",") if item.strip()}
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    auth = ServiceAuth(
        key=Path(os.environ["REMELEC_CORE_AUTH_KEY_FILE"]).read_bytes().strip(),
        issuer=os.environ["REMELEC_CORE_AUTH_ISSUER"],
        audience=os.environ["REMELEC_CORE_AUTH_AUDIENCE"],
    )
    registry = LabRegistry(database_path, schema)
    return create_app(registry, auth, core_version=core_version, api_version=api_version,
                      available_dependencies=dependencies)
