"""remelec-lab: the REMELEC analog-electronics experiment, served to LabDiscoveryEngine through labdiscoverylib.

One application for every practice and both modes (real station, simulator): the LDE laboratory names the practice
(practice.yaml: lde_laboratory), and the practice its mode. Configuration, inventories and practices live with the
experiment (labs/analog-lab/), not in the platform.
"""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from flask import Flask, abort, request
from labdiscoverylib import WebLab
from werkzeug.middleware.proxy_fix import ProxyFix

from analog_lab import config as remelec_config

from . import assets
from .adapter_client import AdapterClient, AdapterError
from .backends import SimBackend, StationBackend
from .log import LabLog
from .platform import RemelecPlatformAdapter, StandalonePlatformAdapter
from .state import SessionStore

HERE = Path(__file__).resolve().parent
RESOURCE_DIR = HERE / "resources"


def _env(name, default=None):
    return os.environ.get(name, default)


def default_settings():
    return {
        "SECRET_KEY": _env("REMELEC_LAB_SECRET_KEY"),
        "WEBLAB_USERNAME": _env("REMELEC_LAB_USERNAME", "remelec_lab"),
        "WEBLAB_PASSWORD": _env("REMELEC_LAB_PASSWORD"),
        "WEBLAB_REDIS_URL": _env("REMELEC_LAB_REDIS_URL", "redis://redis:6379/1"),
        "WEBLAB_REDIS_BASE": _env("REMELEC_LAB_REDIS_BASE", "remelec_lab"),
        "WEBLAB_TIMEOUT": 90,
        "WEBLAB_POLL_INTERVAL": 5,
        "REMELEC_CONFIG_DIR": _env("REMELEC_CONFIG_DIR", str(RESOURCE_DIR / "config")),
        "REMELEC_PRACTICES_DIR": _env("REMELEC_PRACTICES_DIR", str(RESOURCE_DIR / "practices")),
        "REMELEC_PUBLIC_URL": _env("REMELEC_LAB_PUBLIC_URL", "http://127.0.0.1:5002"),
        "REMELEC_ADAPTER_URL": _env("REMELEC_ADAPTER_URL", "http://remelec-adapter:8081"),
        "REMELEC_ADAPTER_TOKEN_FILE": _env("REMELEC_ADAPTER_TOKEN_FILE", "/run/secrets/adapter_token"),
        "REMELEC_ADAPTER_ADMIN_TOKEN_FILE": _env("REMELEC_ADAPTER_ADMIN_TOKEN_FILE", "/run/secrets/adapter_admin_token"),
        "REMELEC_HARDWARE_ENABLED": _env("REMELEC_HARDWARE_ENABLED", "false").lower() == "true",
        "REMELEC_MONGO_URI": _env("REMELEC_MONGO_URI"),
        "REMELEC_LOG_KEY": _env("REMELEC_LOG_KEY", ""),
        "REMELEC_LOG_RESEARCH": _env("REMELEC_LOG_RESEARCH", "false").lower() == "true",
        "REMELEC_STAFF_USERNAME": _env("REMELEC_STAFF_USERNAME", "staff"),
        "REMELEC_STAFF_PASSWORD": _env("REMELEC_STAFF_PASSWORD"),
        # the simulator mode runs in the student's browser (WebAssembly); false keeps it on the server
        "REMELEC_CLIENT_SIM": _env("REMELEC_CLIENT_SIM", "true").lower() == "true",
        "REMELEC_MODE": _env("REMELEC_MODE", "remelec"),
        "REMELEC_LOCAL_DB": _env("REMELEC_LOCAL_DB", str(Path.home() / ".local" / "share" / "analog-lab" / "lab.sqlite3")),
    }


def create_app(settings=None, adapter=None, mongo_db=None, redis_client=None, platform_adapter=None):
    build = assets.build_id(HERE / "static")
    app = Flask(__name__, static_url_path=f"/static/{build}")
    app.view_functions["static"] = assets.static_view(app.static_folder)
    app.config["REMELEC_BUILD"] = build
    conf = default_settings()
    conf.update(settings or {})
    mode = conf["REMELEC_MODE"]
    if mode not in ("remelec", "standalone"):
        raise RuntimeError("REMELEC_MODE must be 'remelec' or 'standalone'")
    if not conf["SECRET_KEY"]:
        raise RuntimeError("REMELEC_LAB_SECRET_KEY is required")
    if mode == "remelec" and not conf["WEBLAB_PASSWORD"]:
        raise RuntimeError("REMELEC_LAB_SECRET_KEY and REMELEC_LAB_PASSWORD are required")
    if mode == "standalone" and (adapter is not None or mongo_db is not None or redis_client is not None
                                 or conf["REMELEC_HARDWARE_ENABLED"] or conf["REMELEC_MONGO_URI"]):
        raise RuntimeError("Standalone mode does not accept external hardware, Redis, or MongoDB")
    if mode == "standalone":
        # The browser-only simulator does not persist its applied circuit on the server.
        conf["REMELEC_CLIENT_SIM"] = False
    app.config.update(conf)

    public = urlsplit(conf["REMELEC_PUBLIC_URL"].rstrip("/"))
    if public.scheme not in ("http", "https") or not public.netloc:
        raise RuntimeError("REMELEC_LAB_PUBLIC_URL must be an absolute HTTP(S) URL")
    if public.path:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_prefix=1)
    # LDE and the laboratory share the host behind Caddy, and both are Flask: with the default cookie ("session", path
    # "/") a request from the student's LDE tab overwrites the laboratory's session cookie, and the next API call is
    # anonymous (403). Own name, own path.
    cookie = {"SESSION_COOKIE_NAME": "remelec_lab_session", "SESSION_COOKIE_PATH": public.path or "/",
              "SESSION_COOKIE_SAMESITE": "Lax", "SESSION_COOKIE_HTTPONLY": True,
              "SESSION_COOKIE_SECURE": public.scheme == "https"}
    app.config.update({k: v for k, v in cookie.items() if k not in (settings or {})})

    cfg = remelec_config.load(conf["REMELEC_CONFIG_DIR"], conf["REMELEC_PRACTICES_DIR"])
    if adapter is None and conf["REMELEC_HARDWARE_ENABLED"]:
        adapter = AdapterClient(conf["REMELEC_ADAPTER_URL"], token_file=conf["REMELEC_ADAPTER_TOKEN_FILE"],
                                admin_token_file=conf["REMELEC_ADAPTER_ADMIN_TOKEN_FILE"])
    if mongo_db is None and conf["REMELEC_MONGO_URI"]:
        from pymongo import MongoClient
        mongo_db = MongoClient(conf["REMELEC_MONGO_URI"]).get_default_database()

    if mode == "standalone":
        from .local_station import LocalStationAdapter
        from .local_store import LocalLog, LocalStore
        store = LocalStore(conf["REMELEC_LOCAL_DB"])
        log = LocalLog(store)
        adapter = LocalStationAdapter(store, cfg)
        weblab = None
        platform = StandalonePlatformAdapter()
    else:
        weblab = WebLab(app)
        if redis_client is None:
            from redis import Redis
            redis_client = Redis.from_url(conf["WEBLAB_REDIS_URL"], decode_responses=True)
        store = SessionStore(redis_client)
        log = LabLog(mongo_db, conf["REMELEC_LOG_KEY"], conf["REMELEC_LOG_RESEARCH"])
        platform = RemelecPlatformAdapter()
    backends = {"sim": SimBackend(cfg.components)}
    if adapter is not None:
        backends["real"] = StationBackend(adapter)
    if platform_adapter is not None:
        platform = platform_adapter
    app.extensions["remelec"] = {"cfg": cfg, "store": store, "log": log, "adapter": adapter, "backends": backends,
                                 "weblab": weblab, "platform": platform}

    def initial_url():
        from flask import url_for
        return url_for("views.experiment", _external=True)

    def allocate(sid, state):
        """Ask the adapter for a station. Without one the session keeps error "no_station" and the API tries again
        when the page asks (a station released a few seconds late must not leave the whole reservation broken)."""
        practice = cfg.practices[state["practice"]]
        try:
            reservation = adapter.reserve(sid, practice.data["lde_laboratory"],
                                          practice.data.get("requires", {}).get("components", []))
            station = reservation["station_id"]
            state.update({"station_id": station, "inventory_version": cfg.inventories[station]["version"], "error": None})
            return True
        except (AdapterError, KeyError) as err:
            state["error"] = "no_station"
            app.logger.warning("No station for %s: %s", sid[:8], err)
            return False

    app.extensions["remelec"]["allocate"] = allocate if adapter is not None else None

    def on_start(client_data, server_data):
        user = platform.current_user()
        sid = user.session_id
        practice = cfg.practice_for_laboratory(user.experiment_name)
        state = {"practice": practice.id if practice else None, "mode": practice.mode if practice else None,
                 "lang": (user.locale or "es")[:2], "applied": None, "netlist": None, "plan": None,
                 "report": None, "event_cursor": 0, "station_id": None, "error": None}
        if practice is None:
            state["error"] = "unknown_practice"
        elif practice.mode == "real":
            if adapter is None:
                state["error"] = "hardware_disabled"
            else:
                allocate(sid, state)
        store.put(sid, state)
        log.session_start(sid, user.username_unique, state["practice"], state["mode"], state["station_id"],
                          state.get("inventory_version"))
        return {"practice": state["practice"], "mode": state["mode"]}

    def on_dispose():
        sid = platform.current_user().session_id
        state = store.get(sid) or {}
        how = "dispose"
        if state.get("mode") == "real" and state.get("station_id") and adapter is not None:
            try:
                out = adapter.dispose(sid)
                how = out.get("state", "released")
            except AdapterError as err:
                how = "dispose_failed"
                app.logger.error("Dispose of %s failed: %s", sid, err)
        log.session_end(sid, how)
        store.delete(sid)

    if weblab is not None:
        weblab.initial_url(initial_url)
        weblab.on_start(on_start)
        weblab.on_dispose(on_dispose)
    elif isinstance(platform, StandalonePlatformAdapter):
        platform.init_app(app)

    if mode == "standalone":
        @app.before_request
        def restrict_local_host():
            if urlsplit("//" + request.host).hostname not in ("localhost", "127.0.0.1", "::1"):
                abort(403)

    @app.after_request
    def publish_callback(response):
        """LDE calls the application on the internal network; the browser must get the public URL."""
        if request.method != "POST" or not request.path.endswith("/ldl/sessions/") or not response.is_json:
            return response
        payload = response.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("url"), str):
            return response
        cb = urlsplit(payload["url"])
        payload["url"] = urlunsplit((public.scheme, public.netloc, f"{public.path.rstrip('/')}{cb.path}", cb.query, cb.fragment))
        response.set_data(json.dumps(payload))
        return response

    @app.after_request
    def security_headers(response):
        """Everything is served from this origin; the guides are Markdown rendered to HTML, so no script may run
        from anywhere else, nor inline. Inline style attributes are used (wire colours, swatches). WebAssembly may be
        compiled ('wasm-unsafe-eval' allows only that, not eval): the simulation engine runs in the browser, and it
        carries its WebAssembly as a data: URL that it fetches (connect-src data:). The worker imports the engine
        from a blob: URL it made from its own download (script-src blob:); workers come only from this origin."""
        response.headers.setdefault("Content-Security-Policy",
                                    "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self' 'unsafe-inline'; "
                                    "img-src 'self' data: blob:; connect-src 'self' data:; object-src 'none'; "
                                    "base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    if mode == "remelec" and adapter is not None and not app.config.get("TESTING"):
        from . import reconcile
        reconcile.start(adapter, redis_client, conf["WEBLAB_REDIS_BASE"])

    from .api import api
    from .views import views
    app.register_blueprint(api, url_prefix="/api/v1")
    app.register_blueprint(views)
    app.jinja_env.filters["datetime"] = lambda t: __import__("time").strftime("%Y-%m-%d %H:%M:%S", __import__("time").localtime(t))
    return app
