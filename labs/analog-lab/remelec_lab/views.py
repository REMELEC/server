"""Pages: the laboratory page, health checks for LDE capacity, and the staff pages."""
import secrets
import shutil
from functools import wraps

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, url_for
from .adapter_client import AdapterError
from .platform import requires_active_page

views = Blueprint("views", __name__)


def ctx():
    return current_app.extensions["remelec"]


@views.get("/")
def root():
    return redirect(url_for("views.experiment"))


@views.get("/experiment")
@requires_active_page
def experiment():
    return render_template("experiment.html", api_base=request.script_root + "/api/v1",
                           standalone=current_app.config["REMELEC_MODE"] == "standalone")


@views.get("/health")
def health():
    return jsonify(success=True)


@views.get("/health/sim")
def health_sim():
    ok = shutil.which("ngspice") is not None
    return jsonify(success=ok), (200 if ok else 503)


@views.get("/health/slot/<int:k>")
def health_slot(k):
    """LDE readiness of real-station resource k: at least k stations ready, in service, out of quarantine."""
    adapter = ctx()["adapter"]
    if adapter is None:
        return jsonify(success=False, ready=0), 503
    try:
        stations = adapter.stations().get("stations", [])
    except AdapterError:
        return jsonify(success=False, ready=0), 503
    ready = sum(1 for s in stations if s.get("state") == "ready" and s.get("in_service", True) and not s.get("quarantine"))
    return jsonify(success=ready >= k, ready=ready), (200 if ready >= k else 503)


def staff_only(view):
    @wraps(view)
    def wrapped(*a, **kw):
        conf = current_app.config
        auth = request.authorization
        if not conf.get("REMELEC_STAFF_PASSWORD") or auth is None or \
                not secrets.compare_digest(auth.username or "", conf["REMELEC_STAFF_USERNAME"]) or \
                not secrets.compare_digest(auth.password or "", conf["REMELEC_STAFF_PASSWORD"]):
            return Response("Staff only", 401, {"WWW-Authenticate": 'Basic realm="REMELEC staff"'})
        return view(*a, **kw)
    return wrapped


@views.get("/staff")
@staff_only
def staff():
    c = ctx()
    stations, broker, error = [], {}, None
    if c["adapter"] is not None:
        try:
            listing = c["adapter"].stations()
            stations, broker = listing.get("stations", []), listing.get("broker") or {}
        except AdapterError as err:
            error = err.message
    return render_template("staff.html", stations=stations, broker=broker, adapter_error=error, practices=c["cfg"].practices,
                           inventories=c["cfg"].inventories, sessions=c["log"].recent_sessions(),
                           refusals=c["log"].refusals_by_code(), hardware=c["adapter"] is not None)


@views.post("/staff/stations/<station_id>/selftest")
@staff_only
def staff_selftest(station_id):
    try:
        ctx()["adapter"].selftest(station_id, request.authorization.username)
    except (AdapterError, AttributeError) as err:
        return Response(f"Could not start the self-test: {getattr(err, 'message', err)}", 502)
    return redirect(url_for("views.staff"))


@views.post("/staff/stations/<station_id>/quarantine/clear")
@staff_only
def staff_clear_quarantine(station_id):
    note = (request.form.get("note") or "").strip()
    if len(note) < 5:
        return Response("A note of what was checked is required", 400)
    try:
        ctx()["adapter"].clear_quarantine(station_id, request.authorization.username, note)
    except (AdapterError, AttributeError) as err:
        return Response(f"Could not clear: {getattr(err, 'message', err)}", 502)
    return redirect(url_for("views.staff"))
