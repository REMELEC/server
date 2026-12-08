import json

from flask import g, jsonify, redirect, request, session

from werkzeug.middleware.proxy_fix import ProxyFix

from labdiscoveryengine import create_app
from labdiscoveryengine.scheduling.keys import ReservationKeys, UserKeys
from labdiscoveryengine.scheduling.sync.web_api import redis_store, sync_lua_scripts
from labdiscoveryengine.views.user import _get_user_groups_and_labs


application = create_app("production")
application.config["SESSION_COOKIE_PATH"] = "/"
# Behind Caddy (one proxy): external URLs (e.g. the back URL given to the laboratories) keep https and the public host.
application.wsgi_app = ProxyFix(application.wsgi_app, x_for=1, x_proto=1, x_host=1)


@application.before_request
def redirect_legacy_lde_prefix():
    if request.path == "/lde" or request.path.startswith("/lde/"):
        target = request.path[4:] or "/"
        if request.query_string:
            target += "?" + request.query_string.decode("ascii")
        return redirect(target, code=308)


@application.before_request
def resume_existing_reservation():
    if request.method != "POST" or request.path != "/user/api/reservations/":
        return None

    request_data = request.get_json(silent=True) or {}
    laboratory = request_data.get("laboratory")
    group_name = request_data.get("group")
    if not laboratory or not group_name or laboratory not in application.config["LDE_CONFIG"].laboratories:
        return None

    username = session.get("username")
    role = session.get("role")
    if not username or not role:
        return None

    g.username = username
    g.role = role
    g.is_db = session.get("is_db", False)
    groups = {group["name"]: group["laboratories_by_identifier"] for group in _get_user_groups_and_labs()}
    if group_name not in groups or laboratory not in groups[group_name]:
        return None

    lab_config = application.config["LDE_CONFIG"].laboratories[laboratory]
    requested_resources = set(request_data.get("resources") or lab_config.resources)
    requested_features = set(request_data.get("features") or [])

    for existing_id in redis_store.smembers(UserKeys(username).reservations()):
        reservation_key = ReservationKeys(existing_id).base()
        metadata_json = redis_store.hget(reservation_key, ReservationKeys.parameters.metadata)
        stored_laboratory = redis_store.hget(reservation_key, ReservationKeys.parameters.laboratory)
        if not metadata_json or stored_laboratory != laboratory:
            continue

        try:
            metadata = json.loads(metadata_json)
        except (TypeError, ValueError):
            continue

        if set(metadata.get("resources") or []) != requested_resources:
            continue
        if set(metadata.get("features") or []) != requested_features:
            continue

        status = sync_lua_scripts.get_reservation_status(existing_id)
        if status.status in ReservationKeys.states.finished_states:
            continue

        return jsonify(success=True, message="Resuming existing reservation", **status.todict())

    return None