"""Versioned standalone API with per-browser sessions and CSRF-protected writes."""

import secrets
from datetime import datetime, timezone
from functools import wraps
from importlib.resources import files
import os
from urllib.parse import urlsplit

from flask import Flask, current_app, jsonify, render_template, request, session

from .circuit import (
    CircuitFormatError,
    CircuitValidationError,
    evaluate,
    logic_analyzer,
    parse_circuit,
    truth_table,
    validate_circuit,
)
from .practices import PRACTICES, check_practice, public_practices
from .store import LocalStore


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _record_activity(session_id, activity_type, data):
    activity = {
        "schema_version": "1.0",
        "activity_id": secrets.token_urlsafe(18),
        "session_id": session_id,
        "activity_type": activity_type,
        "occurred_at": _now(),
        "data": data,
        "metadata": {"source": "digital-lab"},
    }
    current_app.extensions["digital_lab_store"].add_activity(activity)
    return activity


def _record_result(session_id, data, status="completed"):
    result = {
        "schema_version": "1.0",
        "result_id": secrets.token_urlsafe(18),
        "session_id": session_id,
        "status": status,
        "created_at": _now(),
        "completed_at": _now(),
        "data": data,
        "metadata": {"source": "digital-lab"},
    }
    current_app.extensions["digital_lab_store"].add_result(result)
    return result


def _require_session():
    session_id = session.get("digital_lab_session_id")
    csrf_token = session.get("digital_lab_csrf")
    if not session_id or not csrf_token:
        return None
    store = current_app.extensions["digital_lab_store"]
    record = store.ensure_session(session_id, _now())
    return record, csrf_token


def _with_session(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        state = _require_session()
        if state is None:
            return jsonify(error="session_required", message="Obtén primero una sesión local."), 401
        record, csrf_token = state
        if request.method not in {"GET", "HEAD", "OPTIONS"} and not secrets.compare_digest(
                request.headers.get("X-CSRF-Token", ""), csrf_token):
            return jsonify(error="csrf_invalid", message="Token CSRF ausente o inválido."), 403
        request.digital_lab_session = record
        return view(*args, **kwargs)
    return wrapped


def _json_body():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise CircuitFormatError("El cuerpo debe ser un objeto JSON.")
    return payload


def _current_circuit():
    record = request.digital_lab_session
    return current_app.extensions["digital_lab_store"].get_circuit(record["session_id"])


def _format_error(error):
    return jsonify(error="invalid_circuit", message=error.message, path=error.path), 400


def _validation_error(error):
    message = " ".join(issue["message"] for issue in error.issues)
    return jsonify(error="circuit_invalid", message=message, valid=False, issues=error.issues), 422


def _origin_tuple(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username
                or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            return None
        hostname = parsed.hostname
        port = parsed.port
    except (AttributeError, TypeError, ValueError):
        return None
    if not hostname:
        return None
    return parsed.scheme, hostname.casefold().rstrip("."), port or (443 if parsed.scheme == "https" else 80)


def create_app(config=None):
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("DIGITAL_LAB_SECRET_KEY"),
        DIGITAL_LAB_DATABASE="digital-lab.sqlite3",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("DIGITAL_LAB_COOKIE_SECURE", "").casefold() == "true",
        DIGITAL_LAB_ALLOWED_HOSTS=tuple(
            item.strip() for item in os.environ.get(
                "DIGITAL_LAB_ALLOWED_HOSTS", "localhost,127.0.0.1,::1"
            ).split(",") if item.strip()
        ),
        MAX_CONTENT_LENGTH=256 * 1024,
    )
    if config:
        app.config.update(config)
    app.extensions["digital_lab_store"] = LocalStore(app.config["DIGITAL_LAB_DATABASE"])
    if app.config["SECRET_KEY"] is None:
        app.config["SECRET_KEY"] = app.extensions["digital_lab_store"].load_or_create_secret()
    if not app.config["SECRET_KEY"]:
        raise ValueError("SECRET_KEY must be configured")

    @app.before_request
    def protect_host_and_origin():
        try:
            host_header = urlsplit(f"//{request.host}")
            host = host_header.hostname
            if (not host_header.netloc or host_header.username or host_header.password
                    or host_header.path not in {"", "/"} or host_header.query or host_header.fragment):
                host = None
            host_header.port
        except (AttributeError, TypeError, ValueError):
            host = None
        configured_hosts = app.config["DIGITAL_LAB_ALLOWED_HOSTS"]
        if isinstance(configured_hosts, str):
            configured_hosts = configured_hosts.split(",")
        allowed_hosts = {
            str(item).strip().casefold().strip("[]").rstrip(".")
            for item in configured_hosts
        }
        if not host or host.casefold().rstrip(".") not in allowed_hosts:
            return jsonify(error="host_not_allowed"), 403

        origin = request.headers.get("Origin")
        unsafe_method = request.method not in {"GET", "HEAD", "OPTIONS"}
        if unsafe_method and not origin:
            return jsonify(error="origin_required", message="Las escrituras requieren un Origin del mismo sitio."), 403
        if origin and _origin_tuple(origin) != _origin_tuple(request.host_url):
            return jsonify(error="origin_not_allowed"), 403
        return None

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/v1/manifest")
    def manifest():
        data = files("digital_lab").joinpath("resources/manifest/lab.json").read_text(encoding="utf-8")
        return current_app.response_class(data, mimetype="application/json")

    @app.get("/api/v1/health")
    def health():
        try:
            current_app.extensions["digital_lab_store"].check()
            return jsonify(success=True)
        except Exception:
            current_app.logger.exception("Digital Lab health check failed")
            return jsonify(success=False), 503

    @app.get("/api/v1/session")
    def get_session():
        if "digital_lab_session_id" not in session:
            session["digital_lab_session_id"] = secrets.token_urlsafe(24)
            session["digital_lab_csrf"] = secrets.token_urlsafe(32)
        record = current_app.extensions["digital_lab_store"].ensure_session(
            session["digital_lab_session_id"], _now()
        )
        return jsonify(session=record, csrf=session["digital_lab_csrf"],
                       circuit=current_app.extensions["digital_lab_store"].get_circuit(record["session_id"]))

    @app.get("/api/v1/circuit")
    @_with_session
    def get_circuit():
        return jsonify(circuit=_current_circuit())

    @app.put("/api/v1/circuit")
    @_with_session
    def put_circuit():
        try:
            circuit = parse_circuit(_json_body())
        except CircuitFormatError as error:
            return _format_error(error)
        record = request.digital_lab_session
        store = current_app.extensions["digital_lab_store"]
        store.save_circuit(record["session_id"], circuit, _now())
        _record_activity(record["session_id"], "circuit.saved", {"node_count": len(circuit["nodes"]),
                                                                   "connection_count": len(circuit["connections"])})
        return jsonify(circuit=circuit, valid=validate_circuit(circuit)["valid"])

    @app.post("/api/v1/circuit/validate")
    @_with_session
    def validate_saved_circuit():
        try:
            report = validate_circuit(parse_circuit(_current_circuit()))
        except CircuitFormatError as error:
            return _format_error(error)
        _record_activity(request.digital_lab_session["session_id"], "circuit.validated",
                         {"valid": report["valid"], "issue_count": len(report["issues"])})
        message = ("Circuito válido." if report["valid"] else
                   " ".join(issue["message"] for issue in report["issues"]))
        return jsonify({**report, "message": message}), (200 if report["valid"] else 422)

    @app.post("/api/v1/circuit/simulate")
    @_with_session
    def simulate():
        try:
            body = _json_body()
            if set(body) - {"inputs"}:
                raise CircuitFormatError("El cuerpo solo admite el campo inputs.")
            circuit = parse_circuit(_current_circuit())
            output = evaluate(circuit, body.get("inputs", {}))
        except CircuitFormatError as error:
            return _format_error(error)
        except CircuitValidationError as error:
            return _validation_error(error)
        session_id = request.digital_lab_session["session_id"]
        result = _record_result(session_id, {"kind": "simulation", **output})
        _record_activity(session_id, "circuit.simulated", {"result_id": result["result_id"]})
        return jsonify(result=result, simulation=output)

    @app.get("/api/v1/circuit/truth-table")
    @_with_session
    def get_truth_table():
        try:
            table = truth_table(parse_circuit(_current_circuit()))
        except CircuitFormatError as error:
            return _format_error(error)
        except CircuitValidationError as error:
            return _validation_error(error)
        return jsonify(table)

    @app.post("/api/v1/circuit/analyzer")
    @_with_session
    def analyze_circuit():
        try:
            body = _json_body()
            if set(body) - {"samples"}:
                raise CircuitFormatError("El cuerpo solo admite samples.")
            circuit = parse_circuit(_current_circuit())
            analysis = logic_analyzer(circuit, body.get("samples", 16))
        except CircuitFormatError as error:
            return _format_error(error)
        except CircuitValidationError as error:
            return _validation_error(error)
        session_id = request.digital_lab_session["session_id"]
        result = _record_result(session_id, {"kind": "logic-analyzer", **analysis})
        _record_activity(session_id, "circuit.analyzed", {"result_id": result["result_id"]})
        return jsonify(result=result, analysis=analysis)

    @app.get("/api/v1/practices")
    @_with_session
    def list_practices():
        return jsonify(practices=public_practices())

    @app.get("/api/v1/practices/<practice_id>")
    @_with_session
    def get_practice(practice_id):
        practice = next((item for item in public_practices() if item["id"] == practice_id), None)
        if practice is None:
            return jsonify(error="practice_not_found"), 404
        return jsonify(practice=practice)

    @app.post("/api/v1/practices/<practice_id>/check")
    @_with_session
    def check_saved_practice(practice_id):
        if practice_id not in PRACTICES:
            return jsonify(error="practice_not_found"), 404
        try:
            body = _json_body()
            if body:
                raise CircuitFormatError("La comprobación de práctica no admite campos.")
            table = truth_table(parse_circuit(_current_circuit()))
        except CircuitFormatError as error:
            return _format_error(error)
        except CircuitValidationError as error:
            return _validation_error(error)
        checked = check_practice(practice_id, table)
        session_id = request.digital_lab_session["session_id"]
        result = _record_result(session_id, {"kind": "practice", **checked})
        _record_activity(session_id, "practice.checked",
                         {"practice_id": practice_id, "passed": checked["passed"],
                          "result_id": result["result_id"]})
        return jsonify(result=result, check=checked)

    @app.get("/api/v1/activities")
    @_with_session
    def list_activities():
        return jsonify(activities=current_app.extensions["digital_lab_store"].list_activities(
            request.digital_lab_session["session_id"]))

    @app.get("/api/v1/results")
    @_with_session
    def list_results():
        return jsonify(results=current_app.extensions["digital_lab_store"].list_results(
            request.digital_lab_session["session_id"]))

    @app.errorhandler(413)
    def body_too_large(_error):
        return jsonify(error="request_too_large"), 413

    return app
