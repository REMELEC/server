"""Authenticated HTTP interface for the laboratory registry."""
from functools import wraps
from typing import Collection

from flask import Flask, jsonify, request
from semantic_version import Version

from .registry import DuplicateLaboratory, InvalidManifest, LabRegistry, UnknownLaboratory
from .service_auth import AuthenticationError, ServiceAuth


def create_app(registry: LabRegistry, auth: ServiceAuth, *, core_version: str, api_version: str,
               available_dependencies: Collection[str]) -> Flask:
    Version(core_version)
    if not isinstance(api_version, str) or not api_version.strip():
        raise ValueError("An API version is required")
    if isinstance(available_dependencies, (str, bytes)):
        raise ValueError("Dependencies must be a collection of names")
    dependencies = frozenset(available_dependencies)
    if any(not isinstance(item, str) or not item for item in dependencies):
        raise ValueError("Dependencies must be non-empty names")
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

    def requires_scope(scope):
        def decorate(view):
            @wraps(view)
            def authenticated(*args, **kwargs):
                header = request.headers.get("Authorization", "")
                if not header.startswith("Bearer "):
                    return jsonify(error="authentication_required"), 401, {"WWW-Authenticate": "Bearer"}
                try:
                    auth.verify_token(header[7:], {scope})
                except AuthenticationError:
                    return jsonify(error="invalid_token"), 401, {"WWW-Authenticate": "Bearer"}
                return view(*args, **kwargs)
            return authenticated
        return decorate

    @app.get("/api/v1/health")
    def health():
        return jsonify(success=True)

    @app.get("/api/v1/laboratories")
    @requires_scope("laboratories:read")
    def laboratories():
        return jsonify(laboratories=registry.list())

    @app.post("/api/v1/laboratories")
    @requires_scope("laboratories:write")
    def register_laboratory():
        manifest = request.get_json()
        try:
            registry.register(manifest)
        except InvalidManifest as error:
            return jsonify(error="invalid_manifest", message=str(error)), 400
        except DuplicateLaboratory:
            return jsonify(error="duplicate_laboratory"), 409
        return jsonify(id=manifest["id"]), 201

    @app.get("/api/v1/laboratories/<laboratory_id>")
    @requires_scope("laboratories:read")
    def laboratory(laboratory_id):
        try:
            return jsonify(registry.get(laboratory_id))
        except UnknownLaboratory:
            return jsonify(error="laboratory_not_found"), 404

    @app.get("/api/v1/laboratories/<laboratory_id>/compatibility")
    @requires_scope("laboratories:read")
    def compatibility(laboratory_id):
        try:
            result = registry.compatibility(laboratory_id, core_version, api_version, dependencies)
        except UnknownLaboratory:
            return jsonify(error="laboratory_not_found"), 404
        return jsonify(compatible=result.compatible, reasons=result.reasons)

    return app
