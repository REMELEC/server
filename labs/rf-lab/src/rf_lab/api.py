"""Versioned HTTP API and packaged standalone RF Lab frontend."""

from __future__ import annotations

import json
import ipaddress
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from flask import Flask, jsonify, request, send_from_directory

from . import __version__
from .domain import (
    PRACTICES,
    DomainError,
    abcd_to_s,
    analyze_load,
    check_practice,
    frequency_sweep,
    parse_load,
)
from .store import LocalStore

RESOURCE_DIR = Path(__file__).with_name("resources")
LAB_ID = "remelec-rf"
DOCKER_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _object_body() -> dict[str, Any]:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise DomainError("request body must be a JSON object")
    return body


def _validate_json_value(value: Any, name: str) -> None:
    try:
        encoded = json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise DomainError(f"{name} must contain only finite JSON values") from error
    if len(encoded) > 1024 * 1024:
        raise DomainError(f"{name} exceeds the 1 MiB limit")


def create_app(database: str | Path | None = None, *, store: LocalStore | None = None,
               docker_peer: str | None = None) -> Flask:
    allowed_peer = None
    if docker_peer is not None:
        try:
            allowed_peer = ipaddress.IPv4Address(docker_peer)
        except ipaddress.AddressValueError as error:
            raise ValueError("docker_peer must be a single private IPv4 address") from error
        if not any(allowed_peer in network for network in DOCKER_PRIVATE_NETWORKS):
            raise ValueError("docker_peer must be a single private IPv4 address")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    app.extensions["rf_lab_store"] = store or LocalStore(
        database or os.environ.get("RF_LAB_DATABASE", "rf-lab.sqlite3")
    )

    @app.before_request
    def require_local_request():
        try:
            remote = ipaddress.ip_address(request.remote_addr or "")
            authority = request.host
            host = urlsplit(f"http://{authority}")
            valid_host = (
                host.hostname in {"localhost", "127.0.0.1", "::1"}
                and host.username is None and host.password is None
                and not host.path and not host.query and not host.fragment
                and host.netloc == authority
                and (host.port is None or 1 <= host.port <= 65535)
            )
            origin = request.headers.get("Origin")
            valid_origin = True
            if origin is not None:
                parsed = urlsplit(origin)
                valid_origin = (
                    parsed.scheme == request.scheme and parsed.netloc.lower() == authority.lower()
                    and not parsed.path and not parsed.query and not parsed.fragment
                )
            if not (remote.is_loopback or remote == allowed_peer) or not valid_host or not valid_origin:
                return jsonify(error="local_access_required"), 403
        except ValueError:
            return jsonify(error="local_access_required"), 403

    @app.errorhandler(DomainError)
    def domain_error(error: DomainError):
        return jsonify(error="invalid_request", message=str(error)), 400

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify(error="request_too_large"), 413

    @app.get("/")
    def index():
        return send_from_directory(RESOURCE_DIR, "index.html")

    @app.get("/assets/<path:filename>")
    def assets(filename: str):
        return send_from_directory(RESOURCE_DIR, filename)

    @app.get("/api/v1/health")
    def health():
        return jsonify(success=True, laboratory_id=LAB_ID, version=__version__)

    @app.get("/api/v1/manifest")
    def manifest():
        return jsonify(json.loads((RESOURCE_DIR / "lab.json").read_text(encoding="utf-8")))

    @app.post("/api/v1/load/analyze")
    def load_analyze():
        body = _object_body()
        if set(body) != {"impedance", "reference_ohms"}:
            raise DomainError("request must contain impedance and reference_ohms")
        load = parse_load(body["impedance"])
        result = analyze_load(load, body["reference_ohms"])
        if load is None:
            result["impedance"] = {"kind": "open"}
        else:
            result["impedance"] = {"real": load.real, "imag": load.imag}
        result["reference_ohms"] = body["reference_ohms"]
        return jsonify(result)

    @app.post("/api/v1/network/abcd-to-s")
    def network_abcd_to_s():
        body = _object_body()
        if set(body) != {"abcd", "reference_ohms"}:
            raise DomainError("request must contain abcd and reference_ohms")
        return jsonify(s_parameters=abcd_to_s(body["abcd"], body["reference_ohms"]))

    @app.post("/api/v1/network/sweep")
    def network_sweep():
        return jsonify(frequency_sweep(_object_body()))

    @app.get("/api/v1/practices")
    def practices():
        return jsonify(practices=[
            {"id": practice_id, "title": item["title"], "prompt": item["prompt"]}
            for practice_id, item in PRACTICES.items()
        ])

    @app.post("/api/v1/practices/<practice_id>/check")
    def practice_check(practice_id: str):
        body = _object_body()
        if set(body) != {"answer"}:
            raise DomainError("request must contain answer")
        return jsonify(check_practice(practice_id, body["answer"]))

    @app.post("/api/v1/sessions")
    def create_session():
        body = _object_body()
        allowed = {"actor_id", "context", "metadata"}
        if set(body) - allowed:
            raise DomainError("session accepts only actor_id, context and metadata")
        actor_id = body.get("actor_id")
        if actor_id is not None and (not isinstance(actor_id, str) or not actor_id.strip() or len(actor_id) > 128):
            raise DomainError("actor_id must be a non-empty string of at most 128 characters")
        for field in ("context", "metadata"):
            if field in body and not isinstance(body[field], dict):
                raise DomainError(f"{field} must be an object")
            if field in body:
                _validate_json_value(body[field], field)
        now = _now()
        session = {
            "schema_version": "1.0",
            "session_id": str(uuid.uuid4()),
            "laboratory_id": LAB_ID,
            "status": "active",
            "created_at": now,
            "started_at": now,
            "context": body.get("context", {}),
            "metadata": body.get("metadata", {}),
        }
        if actor_id:
            session["actor_id"] = actor_id
        app.extensions["rf_lab_store"].create_session(session)
        return jsonify(session), 201

    @app.get("/api/v1/sessions/<session_id>")
    def get_session(session_id: str):
        session = app.extensions["rf_lab_store"].get_session(session_id)
        if session is None:
            return jsonify(error="session_not_found"), 404
        return jsonify(session)

    @app.route("/api/v1/sessions/<session_id>/activities", methods=["GET", "POST"])
    def activities(session_id: str):
        store = app.extensions["rf_lab_store"]
        if store.get_session(session_id) is None:
            return jsonify(error="session_not_found"), 404
        if request.method == "GET":
            return jsonify(activities=store.list_records("activities", session_id))
        body = _object_body()
        if set(body) - {"activity_type", "actor_id", "data", "metadata"}:
            raise DomainError("activity contains unsupported fields")
        activity_type = body.get("activity_type")
        if not isinstance(activity_type, str) or not activity_type.strip() or len(activity_type) > 128:
            raise DomainError("activity_type must be a non-empty string of at most 128 characters")
        for field in ("actor_id",):
            if field in body and (not isinstance(body[field], str) or not body[field].strip() or len(body[field]) > 128):
                raise DomainError(f"{field} must be a non-empty string of at most 128 characters")
        for field in ("data", "metadata"):
            if field in body and not isinstance(body[field], dict):
                raise DomainError(f"{field} must be an object")
            if field in body:
                _validate_json_value(body[field], field)
        activity = {
            "schema_version": "1.0",
            "activity_id": str(uuid.uuid4()),
            "session_id": session_id,
            "activity_type": activity_type,
            "occurred_at": _now(),
            "data": body.get("data", {}),
            "metadata": body.get("metadata", {}),
        }
        if body.get("actor_id"):
            activity["actor_id"] = body["actor_id"]
        store.add_record("activities", activity["activity_id"], session_id, activity)
        return jsonify(activity), 201

    @app.route("/api/v1/sessions/<session_id>/results", methods=["GET", "POST"])
    def results(session_id: str):
        store = app.extensions["rf_lab_store"]
        if store.get_session(session_id) is None:
            return jsonify(error="session_not_found"), 404
        if request.method == "GET":
            return jsonify(results=store.list_records("results", session_id))
        body = _object_body()
        if set(body) - {"status", "data", "metadata"}:
            raise DomainError("result contains unsupported fields")
        status = body.get("status", "completed")
        if not isinstance(status, str) or status not in {"pending", "completed", "failed"}:
            raise DomainError("status must be pending, completed or failed")
        if not isinstance(body.get("data", {}), dict) or not isinstance(body.get("metadata", {}), dict):
            raise DomainError("data and metadata must be objects")
        _validate_json_value(body.get("data", {}), "data")
        _validate_json_value(body.get("metadata", {}), "metadata")
        now = _now()
        result = {
            "schema_version": "1.0",
            "result_id": str(uuid.uuid4()),
            "session_id": session_id,
            "status": status,
            "created_at": now,
            "data": body.get("data", {}),
            "metadata": body.get("metadata", {}),
        }
        if status != "pending":
            result["completed_at"] = now
        store.add_record("results", result["result_id"], session_id, result)
        return jsonify(result), 201

    return app
