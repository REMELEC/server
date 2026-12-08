"""Browser API /lab/api/v1 (T4.2, internal-api: "Browser to laboratory application")."""
import html as html_lib
import json
import re
import secrets
from functools import wraps
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import markdown
from flask import Blueprint, current_app, jsonify, request, session

from analog_lab import PACKAGE_DIR, VERSION
from analog_lab.derive import canonical_hash, derive
from analog_lab.validator import validate
from analog_lab.validator.report import Issue, build
from analog_lab.validator.spice import SimulationFailed

from .backends import StationError
from .platform import current_user

api = Blueprint("api", __name__)

HEADER_PINS = ["H.GND1", "H.GND2", "H.GND3", "H.GND4", "H.PSU", "H.VA+", "H.VA-", "H.AFG", "H.CH1", "H.CH2", "H.A+", "H.A-"]
SCOPE_MAX_SAMPLES, SCOPE_MAX_RATE = 8192, 3_777_777


@api.get("/manifest")
def manifest():
    data = files("remelec_lab").joinpath("manifest", "lab.json").read_text(encoding="utf-8")
    return jsonify(json.loads(data))


@api.get("/health")
def health():
    return jsonify(success=True)


def ctx():
    return current_app.extensions["remelec"]


def fail(status, code, message, **extra):
    body = {"success": False, "error": {"code": code, "message": message}}
    body["error"].update(extra)
    return jsonify(body), status


def requires_active(func):
    """labdiscoverylib's requires_active answers an ended session with a redirect to LDE, which a fetch() cannot follow
    (another origin, CORS). The API answers in JSON instead: 401 without a session, 410 when it has ended."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user.is_anonymous:
            return fail(401, "no_session", "No laboratory session")
        if not user.active:
            return fail(410, "session_ended", "The session has ended", back=user.back)
        return func(*args, **kwargs)
    return wrapper


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def changes(view):
    """Requires the CSRF header; for every request that changes something."""
    @wraps(view)
    def wrapped(*a, **kw):
        if not secrets.compare_digest(request.headers.get("X-CSRF-Token", ""), session.get("csrf", "") or "-"):
            return fail(403, "csrf", "Missing or wrong CSRF token")
        return view(*a, **kw)
    return wrapped


def with_state(view):
    @wraps(view)
    def wrapped(*a, **kw):
        sid = current_user().session_id
        state = ctx()["store"].get(sid)
        if state is None:
            return fail(409, "no_session", "The session has no state; reload the page")
        if state.get("error") == "no_station" and ctx().get("allocate") and ctx()["store"].once_every(sid, "allocate", 5):
            if ctx()["allocate"](sid, state):
                ctx()["store"].put(sid, state)
                ctx()["log"].action(sid, "station_allocated_late", state["mode"], station=state["station_id"])
        if state.get("error"):
            return fail(503, state["error"], "The session could not start: " + state["error"])
        return view(sid, state, *a, **kw)
    return wrapped


def limited(kind, per_second):
    def deco(view):
        @wraps(view)
        def wrapped(sid, state, *a, **kw):
            if current_app.config.get("REMELEC_RATE_LIMITS", True) and not ctx()["store"].allow(sid, kind, per_second):
                return fail(429, "rate_limited", "Too many requests; wait a moment")
            return view(sid, state, *a, **kw)
        return wrapped
    return deco


def practice_of(state):
    return ctx()["cfg"].practices[state["practice"]]


def backend(state):
    return ctx()["backends"][state["mode"]]


def palette(state):
    cfg, practice = ctx()["cfg"], practice_of(state)
    if state["mode"] == "real":
        counts = cfg.inventory_parts(state["station_id"])
    else:
        ids = practice.data.get("palette") or list(cfg.components)
        counts = {i: None for i in ids}
    return [{"component": cid, "count": n, **{k: cfg.components[cid][k] for k in ("type", "label", "pins", "breadboard")},
             "value": cfg.components[cid].get("value"), "polarized": cfg.components[cid].get("polarized", False)}
            for cid, n in sorted(counts.items(), key=lambda kv: (cfg.components[kv[0]]["type"], kv[0]))]


@api.get("/session")
@requires_active
@with_state
def get_session(sid, state):
    p = practice_of(state)
    d = p.data
    guides = [{"id": g.base_id, "title": g.data["title"], "summary": g.data.get("summary"),
               "templates": [{"id": t["id"], "label": t["label"]} for t in g.data.get("templates", [])]}
              for g in ctx()["cfg"].guided(p)]
    return jsonify(success=True, mode=state["mode"], station_id=state.get("station_id"), lang=state["lang"],
                   **({"station_simulated": True} if state.get("station_simulated") else {}),
                   practice={"id": d["id"], "title": d["title"], "instruments": d["instruments"], "limits": d.get("limits", {}),
                             "templates": guides[0]["templates"], "guides": guides,
                             "other_mode": _other_mode(p), "on_simulation_failure": d.get("on_simulation_failure", "refuse")},
                   palette=palette(state), header=HEADER_PINS, applied=state.get("applied"),
                   report=state.get("report"), time_left=current_user().time_left, csrf=csrf_token(),
                   engine=engine_info(), poll_s=_poll_seconds(state))


ENGINE_FILE = "vendor/eecircuit-engine/1.9.0/eecircuit-engine.mjs"


def engine_info():
    """Where the browser finds the simulation engine, or None to keep the simulator on the server (old browsers,
    no engine installed, REMELEC_CLIENT_SIM=false). The page falls back to the server by itself if loading fails."""
    from flask import url_for
    path = Path(current_app.static_folder) / ENGINE_FILE
    if not current_app.config.get("REMELEC_CLIENT_SIM", True) or not path.is_file():
        return None
    return {"url": url_for("static", filename=ENGINE_FILE), "size_bytes": path.stat().st_size,
            "worker_url": url_for("static", filename="js/sim/engine-worker.js"), "version": "eecircuit-engine 1.9.0"}


def _poll_seconds(state):
    """The simulator in the browser needs the server only to know the session goes on: poll it rarely."""
    return 2 if state["mode"] == "real" or engine_info() is None else 20


_LIBRARY = {}


@api.get("/library")
@requires_active
def library():
    """Everything the browser's validator and simulator need: component library, message catalog, model library."""
    if "doc" not in _LIBRARY:
        _LIBRARY["doc"] = {"success": True, "version": VERSION, "components": ctx()["cfg"].components,
                           "catalog": json.loads((PACKAGE_DIR / "messages.json").read_text(encoding="utf-8"))["messages"],
                           "model_lib": (PACKAGE_DIR / "models" / "remelec.lib").read_text(encoding="utf-8")}
    resp = jsonify(_LIBRARY["doc"])
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


LOG_KINDS = {"check", "apply", "clear", "measure_voltage", "measure_current", "psu_reading", "scope_capture"}
LOG_FIELDS = {"verdict", "codes", "netlist_hash", "result", "error", "ms"}


@api.post("/log")
@requires_active
@changes
@with_state
@limited("log", 1)
def log_actions(sid, state):
    """What the student did in the simulator in the browser, in batches, for the experiment log. Nothing here
    changes the session: it is a record, validated only for shape and size."""
    body = request.get_json(silent=True) or {}
    events = body.get("events")
    if not isinstance(events, list) or len(events) > 50 or len(request.get_data()) > 256 * 1024:
        return fail(400, "bad_request", "events: a list of at most 50")
    log = ctx()["log"]
    kept = 0
    for ev in events:
        if not isinstance(ev, dict) or ev.get("kind") not in LOG_KINDS:
            continue
        fields = {k: ev[k] for k in LOG_FIELDS if k in ev}
        if ev["kind"] == "apply" and isinstance(ev.get("breadboard"), dict):
            try:
                nl = derive(ev["breadboard"])          # the server's own hash, so circuits from both sides match
                fields["netlist_hash"] = canonical_hash(nl)
                log.circuit(ev["breadboard"], nl, {"netlist_hash": fields["netlist_hash"], "verdict": ev.get("verdict"),
                                                   "codes": ev.get("codes"), "checked_in": "browser"})
            except Exception:                          # a malformed record is dropped, never an error
                continue
        log.action(sid, ev["kind"], state["mode"], checked_in="browser", **fields)
        kept += 1
    return jsonify(success=True, kept=kept)


def _other_mode(practice):
    """The same laboratory in the other mode, if the catalogue lists it, with the LDE page that opens it."""
    cfg = ctx()["cfg"]
    other = cfg.practices.get(practice.base_id if practice.mode == "sim" else practice.id + "-sim")
    if other is None or not other.listed:
        return None
    url = None
    back = urlsplit(current_user().back or "")
    if back.scheme in ("http", "https") and back.netloc:
        url = urlunsplit((back.scheme, back.netloc, back.path, back.query, f"lab-{other.data['lde_laboratory']}"))
    return {"laboratory": other.data["lde_laboratory"], "mode": other.mode, "title": other.data["title"], "url": url}


def _guided(state):
    """The practice whose guide or templates are asked for: the laboratory itself or one of its guides."""
    p = practice_of(state)
    wanted = request.args.get("practice")
    for g in ctx()["cfg"].guided(p):
        if wanted in (None, "", g.base_id):
            return g
    return None


@api.get("/guide")
@requires_active
@with_state
def guide(sid, state):
    g = _guided(state)
    if g is None:
        return fail(404, "not_found", "No such guide")
    lang = request.args.get("lang", state["lang"])
    html = render_guide(g.guide_path(lang).read_text(encoding="utf-8"))
    return jsonify(success=True, html=html, practice=g.base_id)


_MATH = re.compile(r"\$\$(.+?)\$\$|(?<![\\$])\$(?!\s)([^$\n]+?)(?<![\s\\])\$(?!\d)", re.S)


def render_guide(text):
    """Markdown to HTML, with the formulas kept out of Markdown's reach (U12): $$...$$ (display) and $...$ (inline)
    become <span class="math" data-display="..."> with the TeX as text; KaTeX renders them in the browser. A dollar
    followed by a space or a digit after the closing one (\"5 $ to 10 $\") is not a formula; \\$ is a literal dollar."""
    found = []

    def keep(m):
        display, tex = (True, m.group(1)) if m.group(1) is not None else (False, m.group(2))
        found.append((display, tex))
        return f"\x00MATH{len(found) - 1}\x00"

    protected = _MATH.sub(keep, text)
    out = markdown.markdown(protected, extensions=["tables", "fenced_code"]).replace("\\$", "$")
    for i, (display, tex) in enumerate(found):
        tag = "div" if display else "span"
        out = out.replace(f"\x00MATH{i}\x00",
                          f'<{tag} class="math" data-display="{int(display)}">{html_lib.escape(tex.strip())}</{tag}>')
    return out.replace("<p><div", "<div").replace("</div></p>", "</div>")


@api.get("/templates/<template_id>")
@requires_active
@with_state
def template(sid, state, template_id):
    g = _guided(state)
    bb = g.template(template_id) if g else None
    return jsonify(success=True, breadboard=bb) if bb else fail(404, "not_found", "No such template")


def _validate(state, breadboard, lang):
    cfg = ctx()["cfg"]
    kw = {}
    if state["mode"] == "real":
        current = cfg.inventories[state["station_id"]]
        if current["version"] != state.get("inventory_version"):
            report = build([Issue("MAP_INVENTORY_CHANGED", "error")], canonical_hash(breadboard), "real", lang=lang)
            return None, report
        kw = {"inventory": current, "previous_plan": state.get("plan")}
    outcome = validate(breadboard, library=cfg.components, mode=state["mode"], practice=practice_of(state), lang=lang, **kw)
    return outcome, outcome.report


def _body_breadboard():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    return data.get("breadboard", data)


@api.post("/circuit/check")
@requires_active
@changes
@with_state
@limited("check", 4)
def check(sid, state):
    bb = _body_breadboard()
    if bb is None:
        return fail(400, "bad_request", "A breadboard document is required")
    lang = request.args.get("lang", state["lang"])
    outcome, report = _validate(state, bb, lang)
    return jsonify(success=True, report=report, netlist=outcome.netlist if outcome else None,
                   buses=(outcome.plan or {}).get("buses") if outcome else None)


@api.put("/circuit")
@requires_active
@changes
@with_state
@limited("command", 2)
def apply(sid, state):
    bb = _body_breadboard()
    if bb is None:
        return fail(400, "bad_request", "A breadboard document is required")
    lang = request.args.get("lang", state["lang"])
    outcome, report = _validate(state, bb, lang)
    log = ctx()["log"]
    codes = [i["code"] for i in report["issues"]]
    if outcome is None:
        return fail(409, "inventory_changed", report["issues"][0]["message"], report=report)
    log.circuit(bb, outcome.netlist, report, outcome.plan)
    if report["verdict"] == "refused":
        log.action(sid, "apply", state["mode"], verdict="refused", codes=codes, netlist_hash=report["netlist_hash"])
        return fail(422, "refused", "The circuit was refused", report=report)
    try:
        done = backend(state).apply(sid, state, outcome)
    except StationError as err:
        state.update({"applied": None, "netlist": None, "plan": None, "report": None})
        ctx()["store"].put(sid, state)
        log.action(sid, "apply", state["mode"], verdict="station_error", codes=codes, error=err.code)
        return fail(502, err.code, err.message, detail=err.detail, report=report)
    state.update({"applied": bb, "netlist": outcome.netlist, "plan": outcome.plan, "report": report})
    ctx()["store"].put(sid, state)
    log.action(sid, "apply", state["mode"], verdict=report["verdict"], codes=codes, netlist_hash=report["netlist_hash"])
    return jsonify(success=True, report=report, applied=bb, station=[d if isinstance(d, str) else d[0] for d in done])


@api.delete("/circuit")
@requires_active
@changes
@with_state
@limited("command", 2)
def clear(sid, state):
    try:
        backend(state).clear(sid, state)
    except StationError as err:
        return fail(502, err.code, err.message)
    state.update({"applied": None, "netlist": None, "plan": None, "report": None})
    ctx()["store"].put(sid, state)
    ctx()["log"].action(sid, "clear", state["mode"])
    return jsonify(success=True, applied=None)


def _measure(sid, state, kind, fn):
    try:
        out = fn()
    except StationError as err:
        return fail(502, err.code, err.message)
    except SimulationFailed:
        current_app.logger.warning("Simulation failed in %s for session %s", kind, sid[:8])
        msg = {"es": "El simulador no ha podido resolver este circuito. Revisa las conexiones o cambia algún valor.",
               "en": "The simulator could not solve this circuit. Check the connections or change a value."}
        return fail(422, "simulation_failed", msg.get(request.args.get("lang"), msg["es"]))
    if state.get("station_simulated"):
        out["simulated"] = True
    ctx()["log"].action(sid, kind, state["mode"], result={k: v for k, v in out.items() if k not in ("ch1", "ch2")})
    return jsonify(success=True, **out)


@api.post("/measure/voltage")
@requires_active
@changes
@with_state
@limited("command", 5)
def measure_voltage(sid, state):
    channel = (request.get_json(silent=True) or {}).get("channel")
    if channel not in (1, 2):
        return fail(400, "bad_request", "channel must be 1 or 2")
    return _measure(sid, state, "measure_voltage", lambda: backend(state).measure_voltage(sid, state, channel))


@api.post("/measure/current")
@requires_active
@changes
@with_state
@limited("command", 5)
def measure_current(sid, state):
    rng = (request.get_json(silent=True) or {}).get("range", "auto")
    if rng not in ("auto", "low", "high"):
        return fail(400, "bad_request", "range must be auto, low or high")
    out = _measure(sid, state, "measure_current", lambda: backend(state).measure_current(sid, state, rng))
    ctx()["store"].put(sid, state)
    return out


@api.post("/psu/reading")
@requires_active
@changes
@with_state
@limited("command", 5)
def psu_reading(sid, state):
    return _measure(sid, state, "psu_reading", lambda: backend(state).psu_reading(sid, state))


@api.post("/scope/capture")
@requires_active
@changes
@with_state
@limited("capture", 1)
def scope_capture(sid, state):
    b = request.get_json(silent=True) or {}
    try:
        params = {"sample_rate": int(b["sample_rate"]), "samples": int(b.get("samples", 1000)),
                  "trigger_channel": int(b.get("trigger_channel", 0)), "trigger_level_v": float(b.get("trigger_level_v", 0.0)),
                  "trigger_edge": b.get("trigger_edge", "rising"), "pretrigger": int(b.get("pretrigger", 0))}
    except (KeyError, TypeError, ValueError):
        return fail(400, "bad_request", "sample_rate, samples and trigger fields are required")
    if not (1 <= params["sample_rate"] <= SCOPE_MAX_RATE and 2 <= params["samples"] <= SCOPE_MAX_SAMPLES
            and params["trigger_channel"] in (0, 1, 2) and params["trigger_edge"] in ("rising", "falling")
            and 0 <= params["pretrigger"] < params["samples"] and -12.5 <= params["trigger_level_v"] <= 12.5):
        return fail(400, "bad_request", "Capture settings out of range")
    if params["samples"] / params["sample_rate"] > 3.5:
        return fail(400, "bad_request", "A capture may last at most 3.5 s")
    return _measure(sid, state, "scope_capture", lambda: backend(state).scope(sid, state, params))


@api.post("/heartbeat")
@requires_active
@changes
@with_state
def heartbeat(sid, state):
    if state["mode"] == "real":
        try:
            backend(state).heartbeat(sid)
        except StationError as err:
            return fail(502, err.code, err.message)
    return jsonify(success=True, time_left=current_user().time_left)


@api.get("/events")
@requires_active
@with_state
def events(sid, state):
    store, log = ctx()["store"], ctx()["log"]
    new = backend(state).events(sid, state)
    for ev in new:
        state["event_cursor"] = max(state.get("event_cursor", 0), ev.get("event_id", 0))
        log.station_event(sid, state.get("station_id"), ev)
        if ev.get("type") == "psu_trip" and state.get("applied"):
            state["applied"]["sources"]["psu"] = {"enabled": False}
        if ev.get("type") in ("relay_fault", "session_lost", "connection_lost"):
            state.update({"applied": None, "netlist": None, "plan": None})
        store.push_event(sid, {"type": ev.get("type"), "severity": ev.get("severity"), "message": ev.get("message")})
    if new:
        store.put(sid, state)
    station = None
    if state["mode"] == "real" and ctx()["adapter"] is not None:
        try:
            station = (ctx()["adapter"].status(sid).get("status") or {}).get("state")
        except Exception:      # status is informative; never break the page for it
            station = "unknown"
    return jsonify(success=True, events=store.events(sid), time_left=current_user().time_left, station=station,
                   applied=state.get("applied"))
