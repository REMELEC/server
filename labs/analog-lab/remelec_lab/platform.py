"""Integration with the platform that owns laboratory sessions."""
from functools import wraps
import secrets
import time
from types import SimpleNamespace

from flask import abort, current_app, redirect, render_template, request, session, url_for
from labdiscoverylib import requires_active as lde_requires_active, weblab_user


class RemelecPlatformAdapter:
    def current_user(self):
        return weblab_user

    def require_active_page(self, view):
        return lde_requires_active(view)


class StandalonePlatformAdapter:
    """Local-only development session; no LDE reservation is created."""

    def current_user(self):
        sid = session.get("local_sid")
        remaining = max(0, int(session.get("local_started", 0) + 4 * 3600 - time.time()))
        active = bool(sid and remaining and current_app.extensions["remelec"]["store"].get(sid))
        return SimpleNamespace(is_anonymous=not sid, active=active, session_id=sid,
                               back=url_for("local_catalog"), time_left=remaining)

    def require_active_page(self, view):
        @wraps(view)
        def guarded(*args, **kwargs):
            if not self.current_user().active:
                return redirect(url_for("local_catalog"))
            return view(*args, **kwargs)
        return guarded

    def init_app(self, app):
        from .api import csrf_token

        @app.get("/local")
        def local_catalog():
            cfg = app.extensions["remelec"]["cfg"]
            practices = sorted((p for p in cfg.practices.values() if p.mode in ("sim", "real") and p.listed),
                               key=lambda p: p.id)
            return render_template("local_catalog.html", practices=practices, csrf=csrf_token(),
                                   active=self.current_user().active)

        def finish_session():
            ctx = app.extensions["remelec"]
            sid = session.get("local_sid")
            state = ctx["store"].get(sid) if sid else None
            if state and state.get("station_simulated") and state.get("station_id"):
                ctx["adapter"].dispose(sid)
            if sid:
                ctx["log"].session_end(sid, "local_end")
                ctx["store"].delete(sid)
            session.clear()

        def check_csrf():
            token = session.get("csrf")
            if not token or not secrets.compare_digest(request.form.get("csrf", ""), token):
                abort(403)

        @app.post("/local/start")
        def local_start():
            check_csrf()
            ctx = app.extensions["remelec"]
            practice = ctx["cfg"].practices.get(request.form.get("practice"))
            if practice is None or practice.mode not in ("sim", "real") or not practice.listed:
                abort(400, "Select a listed practice")
            if session.get("local_sid"):
                finish_session()
            sid = secrets.token_urlsafe(32)
            state = {"practice": practice.id, "mode": practice.mode, "lang": "es", "applied": None, "netlist": None,
                     "plan": None, "report": None, "event_cursor": 0, "station_id": None, "error": None}
            if practice.mode == "real":
                state["station_simulated"] = True
                if not ctx["allocate"](sid, state):
                    abort(409, "The simulated station is unavailable")
            ctx["store"].put(sid, state)
            ctx["log"].session_start(sid, "local", practice.id, practice.mode, state["station_id"],
                                     state.get("inventory_version"))
            session.clear()
            session["local_sid"], session["local_started"] = sid, time.time()
            return redirect(url_for("views.experiment"))

        @app.post("/local/end")
        def local_end():
            check_csrf()
            finish_session()
            return redirect(url_for("local_catalog"))


def current_user():
    return current_app.extensions["remelec"]["platform"].current_user()


def requires_active_page(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        platform = current_app.extensions["remelec"]["platform"]
        return platform.require_active_page(view)(*args, **kwargs)
    return wrapped
