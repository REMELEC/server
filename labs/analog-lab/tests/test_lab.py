"""remelec-lab: sessions started as LDE would, the browser API in both modes."""
import shutil
from types import SimpleNamespace

import mongomock
import pytest

from conftest import FakeAdapter

needs_spice = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice not installed")


def test_unknown_laboratory_reports_error(make_lab):
    lab = make_lab()
    s = lab.start("not-a-practice")
    assert s["error"]["code"] == "unknown_practice"


@needs_spice
def test_sim_session_end_to_end(make_lab):
    db = mongomock.MongoClient().db
    lab = make_lab(mongo=db)
    s = lab.start("remelec-p2-rc-lowpass-sim")
    assert s["mode"] == "sim" and s["practice"]["id"] == "p2-rc-lowpass-sim"
    assert {p["component"] for p in s["palette"]} == {"R_1k", "R_10k", "C_100n", "C_10u_E"}
    assert lab.client.get("/api/v1/guide").get_json()["html"].startswith("<h1>")
    tpl = lab.client.get("/api/v1/templates/start").get_json()["breadboard"]
    # without the CSRF header nothing changes
    assert lab.client.put("/api/v1/circuit", json=tpl).status_code == 403
    chk = lab.call("post", "/circuit/check", tpl).get_json()
    assert chk["report"]["verdict"] == "ok" and chk["netlist"]["nets"][0]["id"] == "N1"
    r = lab.call("put", "/circuit", tpl)
    assert r.status_code == 200, r.get_json()
    v = lab.call("post", "/measure/voltage", {"channel": 1}).get_json()
    assert v["success"] and abs(v["voltage"]) < 0.1                 # mean of a sine with no offset
    cap = lab.call("post", "/scope/capture", {"sample_rate": 200000, "samples": 1000, "trigger_channel": 1,
                                              "trigger_level_v": 0, "trigger_edge": "rising", "pretrigger": 100}).get_json()
    ratio = (max(cap["ch2"]) - min(cap["ch2"])) / (max(cap["ch1"]) - min(cap["ch1"]))
    assert cap["simulated"] and 0.68 < ratio < 0.74                  # 1/sqrt(2) at the cut-off frequency
    bad = dict(tpl, wires=tpl["wires"] + [{"from": "H.PSU", "to": "b5"}])
    bad["sources"] = dict(tpl["sources"], psu={"enabled": True, "voltage": 2.0, "current_limit_ma": 10})
    r = lab.call("put", "/circuit", bad)
    assert r.status_code == 422 and "SRC_TOGETHER" in {i["code"] for i in r.get_json()["error"]["report"]["issues"]}
    assert lab.call("delete", "/circuit").get_json()["applied"] is None
    lab.dispose()
    assert db.remelec_sessions.count_documents({"ended_by": "dispose"}) == 1
    assert db.remelec_actions.count_documents({"kind": "apply", "verdict": "refused"}) == 1


def test_rate_limit_and_bad_capture(make_lab):
    lab = make_lab(REMELEC_RATE_LIMITS=True)
    lab.start("remelec-p1-ohm-sim")
    r = lab.call("post", "/scope/capture", {"sample_rate": 10, "samples": 8192})
    assert r.status_code == 400
    statuses = [lab.call("post", "/measure/voltage", {"channel": 1}).status_code for _ in range(8)]
    assert 429 in statuses


def test_real_session_with_station(make_lab, monkeypatch):
    adapter = FakeAdapter()
    lab = make_lab(adapter=adapter)
    import remelec_lab.api as api_mod
    cfg = lab.app.extensions["remelec"]["cfg"]
    cfg.inventories["station-001"]["ground_bus"] = 10            # as if WP2 W1 were settled
    s = lab.start("remelec-p1-ohm")
    assert s["mode"] == "real" and s["station_id"] == "station-001"
    assert adapter.reserved[1] == "remelec-p1-ohm" and adapter.reserved[2] == ["R_1k"]
    assert {p["component"]: p["count"] for p in s["palette"]}["R_1k"] == 1
    tpl = lab.client.get("/api/v1/templates/start").get_json()["breadboard"]
    r = lab.call("put", "/circuit", tpl)
    assert r.status_code == 200, r.get_json()
    ops = [op for op, _ in adapter.commands]
    assert ops.index("circuit.apply") < ops.index("psu.set")
    applied = dict(adapter.commands)["circuit.apply"]["connections"]
    assert "1:PSU_OUT:1" in applied and "2:T1:2" in applied
    adapter.commands.clear()
    # change only the supply voltage: no relay moves
    tpl["sources"]["psu"]["voltage"] = 3.0
    lab.call("put", "/circuit", tpl)
    assert [op for op, _ in adapter.commands] == ["psu.set"]
    cap = lab.call("post", "/scope/capture", {"sample_rate": 100000, "samples": 3}).get_json()
    assert cap["ch1"] == [0.0, 0.61035, 1.2207] and cap["simulated"] is False
    adapter.events_out = [{"event_id": 1, "type": "psu_trip", "severity": "warning", "message": "trip"}]
    ev = lab.client.get("/api/v1/events").get_json()
    assert ev["events"][0]["type"] == "psu_trip" and ev["applied"]["sources"]["psu"] == {"enabled": False}
    lab.dispose()
    assert adapter.disposed == [lab.sid]


def test_real_station_failure_switches_sources_off(make_lab):
    adapter = FakeAdapter(fail_op="circuit.apply")
    lab = make_lab(adapter=adapter)
    lab.app.extensions["remelec"]["cfg"].inventories["station-001"]["ground_bus"] = 10
    lab.start("remelec-p1-ohm")
    tpl = lab.client.get("/api/v1/templates/start").get_json()["breadboard"]
    r = lab.call("put", "/circuit", tpl)
    assert r.status_code == 502 and r.get_json()["error"]["code"] == "hardware_error"
    assert [op for op, _ in adapter.commands][-2:] == ["psu.off", "afg.off"]


def test_real_without_ground_is_refused(make_lab):
    lab = make_lab(adapter=FakeAdapter())
    lab.app.extensions["remelec"]["cfg"].inventories["station-001"]["ground_bus"] = None   # a stack without the rail
    lab.start("remelec-p2-rc-lowpass")
    tpl = lab.client.get("/api/v1/templates/start").get_json()["breadboard"]
    r = lab.call("put", "/circuit", tpl)
    assert r.status_code == 422
    assert r.get_json()["error"]["report"]["issues"][0]["code"] == "MAP_GND_UNAVAILABLE"


def test_real_station_applies_a_grounded_circuit(make_lab):
    """WP2 W1 decided: B10 is the ground rail, the RC filter maps and reaches the station."""
    adapter = FakeAdapter()
    lab = make_lab(adapter=adapter)
    lab.start("remelec-p2-rc-lowpass")
    tpl = lab.client.get("/api/v1/templates/start").get_json()["breadboard"]
    r = lab.call("put", "/circuit", tpl)
    assert r.status_code == 200, r.get_json()
    applied = [p for op, p in adapter.commands if op == "circuit.apply"][0]["connections"]
    assert "2:T4:10" in applied and not any(c.startswith("1:") and c.endswith(":10") for c in applied)


def test_health_and_staff(make_lab):
    lab = make_lab(adapter=FakeAdapter())
    assert lab.client.get("/health/slot/1").status_code == 200
    assert lab.client.get("/health/slot/2").status_code == 503
    assert lab.client.get("/staff").status_code == 401
    r = lab.client.get("/staff", auth=("staff", "staff-pass"))
    assert r.status_code == 200 and b"station-001" in r.data
    page = r.data.decode()
    assert "2:T1:3" in page and "con fallos" in page and "Conexiones rechazadas" in page and "OpenSSL Error psk" in page
    r = lab.client.post("/staff/stations/station-001/selftest", auth=("staff", "staff-pass"))
    assert r.status_code == 302 and lab.adapter.selftests == [("station-001", "staff")]



def test_session_cookie_does_not_collide_with_lde(make_lab):
    """LDE and the laboratory share the host: the laboratory's cookie has its own name and path."""
    import datetime
    lab = make_lab(None, REMELEC_PUBLIC_URL="https://lab.example/lab")
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    body = {"request": {"locale": "es", "user": {}, "server": {}, "backUrl": "http://lde/"},
            "laboratory": {"name": "remelec-p1-ohm-sim"}, "user": {"username": "ana", "unique": "ana@uni", "fullName": "Ana"},
            "schedule": {"start": now, "length": 600}}
    url = lab.client.post("/ldl/sessions/", json=body, auth=("remelec_lab", "lab-password")).get_json()["url"]
    assert url.startswith("https://lab.example/lab/callback/")
    r = lab.client.get(url.removeprefix("https://lab.example/lab"), base_url="https://lab.example",
                       headers={"X-Forwarded-Prefix": "/lab", "X-Forwarded-Proto": "https"})
    cookies = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("remelec_lab_session=")]
    assert cookies, r.headers
    attrs = cookies[0].lower()
    assert "path=/lab" in attrs and "secure" in attrs and "httponly" in attrs and "samesite=lax" in attrs
    assert not any(h.startswith("session=") for h in r.headers.getlist("Set-Cookie"))


def test_api_answers_json_when_the_session_ends(make_lab):
    """No redirect to LDE from the API (a fetch cannot follow it): 410 with the back URL, 401 without a session."""
    lab = make_lab(None)
    lab.start("remelec-p1-ohm-sim")
    assert lab.call("get", "/events").status_code == 200
    lab.dispose()
    r = lab.call("get", "/events")
    assert r.status_code == 410 and r.get_json()["error"]["code"] == "session_ended"
    assert r.get_json()["error"]["back"] == "http://lde/"
    assert make_lab(None).client.get("/api/v1/events").status_code == 401


def test_platform_adapter_controls_session_and_page_access(make_lab):
    class Platform:
        user = SimpleNamespace(is_anonymous=True, active=False, back="http://example.test/")

        def current_user(self):
            return self.user

        def require_active_page(self, view):
            return lambda: ("platform denied", 403)

    platform = Platform()
    lab = make_lab(platform_adapter=platform)
    assert lab.client.get("/experiment").status_code == 403
    response = lab.client.get("/api/v1/events")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "no_session"
    platform.user.is_anonymous = False
    response = lab.client.get("/api/v1/events")
    assert response.status_code == 410
    assert response.get_json()["error"]["back"] == "http://example.test/"
    platform.user.active = True
    platform.user.session_id = "local-session"
    platform.user.time_left = 123
    lab.app.extensions["remelec"]["store"].put("local-session", {"mode": "sim"})
    response = lab.client.get("/api/v1/events")
    assert response.status_code == 200
    assert response.get_json()["time_left"] == 123


@needs_spice
def test_p3_scope_and_simulation_failure_is_not_a_500(make_lab, monkeypatch):
    """P3 (op amp with feedback) must simulate in transient; a failed simulation is a readable 422, not a 500."""
    lab = make_lab()
    lab.start("remelec-p3-inverting-amp-sim")
    tpl = lab.client.get("/api/v1/templates/start").get_json()["breadboard"]
    assert lab.call("put", "/circuit", tpl).status_code == 200
    body = {"sample_rate": 1000000, "samples": 2000, "trigger_channel": 1, "trigger_level_v": 0, "trigger_edge": "rising"}
    cap = lab.call("post", "/scope/capture", body).get_json()
    gain = (max(cap["ch2"]) - min(cap["ch2"])) / (max(cap["ch1"]) - min(cap["ch1"]))
    assert 9.3 < gain < 10.3
    from remelec import simulator
    from remelec.validator.spice import SimulationFailed

    def boom(*a, **k):
        raise SimulationFailed("timestep too small")
    monkeypatch.setattr(simulator, "scope_capture", boom)
    r = lab.call("post", "/scope/capture", body)
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "simulation_failed"


def test_security_headers(make_lab):
    r = make_lab(None).client.get("/health")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "object-src 'none'" in csp and r.headers["X-Content-Type-Options"] == "nosniff"


def test_analog_lab_offers_every_part_and_the_practices_as_guides(make_lab):
    lab = make_lab(None)
    s = lab.start("remelec-analog-sim")
    cfg = lab.app.extensions["remelec"]["cfg"]
    assert s["practice"]["id"] == "analog-lab-sim" and s["mode"] == "sim"
    assert {p["component"] for p in s["palette"]} == set(cfg.components)
    assert set(s["practice"]["instruments"]) == {"psu", "afg", "voltmeter", "ammeter", "scope"}
    assert [g["id"] for g in s["practice"]["guides"]] == ["analog-lab", "p1-ohm", "p2-rc-lowpass", "p3-inverting-amp"]
    assert s["practice"]["other_mode"] == {"laboratory": "remelec-analog", "mode": "real",
                                           "title": cfg.practices["analog-lab"].data["title"], "url": "http://lde/#lab-remelec-analog"}
    assert "Electrónica Analógica" in lab.client.get("/api/v1/guide").get_json()["html"]
    assert "Filtro RC" in lab.client.get("/api/v1/guide?practice=p2-rc-lowpass").get_json()["html"]
    tpl = lab.client.get("/api/v1/templates/start?practice=p3-inverting-amp").get_json()["breadboard"]
    assert any(p["component"] == "U_TL071" for p in tpl["parts"])
    assert lab.client.get("/api/v1/guide?practice=nope").status_code == 404
    assert lab.client.get("/api/v1/templates/start").status_code == 404        # the free lab has no template


def test_export_lists_only_the_laboratory(tmp_path):
    import json
    from remelec_lab import export
    export.main(["--out", str(tmp_path), "--hardware", "--sim-slots", "3"])
    lde = json.loads((tmp_path / "lde.json").read_text())
    assert sorted(lde["laboratories"]) == ["remelec-analog", "remelec-analog-sim"]
    assert lde["laboratories"]["remelec-analog-sim"]["resources"] == ["remelec-sim-1", "remelec-sim-2", "remelec-sim-3"]
    st = json.loads((tmp_path / "stations.json").read_text())["stations"][0]
    assert st["experiments"] == ["remelec-analog"] and list(st["experiment_operations"]) == ["remelec-analog"]
    export.main(["--out", str(tmp_path / "nohw")])
    assert list(json.loads((tmp_path / "nohw" / "lde.json").read_text())["laboratories"]) == ["remelec-analog-sim"]


def test_orphaned_lease_is_disposed_on_the_second_sighting():
    import fakeredis
    from remelec_lab import reconcile

    class Adapter(FakeAdapter):
        def stations(self):
            return {"stations": [{"station_id": "station-001", "lease": {"session_id": "gone", "fencing_token": 3}},
                                 {"station_id": "station-002", "lease": {"session_id": "alive", "fencing_token": 4}}]}
    r, a = fakeredis.FakeRedis(decode_responses=True), Adapter()
    r.hset("remelec_lab:weblab:active:alive", "max_date", "x")
    assert reconcile.reconcile_once(a, r, "remelec_lab") == [] and a.disposed == []
    assert reconcile.reconcile_once(a, r, "remelec_lab") == ["gone"] and a.disposed == ["gone"]


def test_browser_simulator_support(make_lab):
    """Session tells the browser where the engine is; library and log endpoints; static files versioned, cached a
    year and sent precompressed."""
    import gzip
    from pathlib import Path
    import mongomock
    db = mongomock.MongoClient().db
    lab = make_lab(None, mongo=db)
    s = lab.start("remelec-analog-sim")
    engine_file = Path(lab.app.static_folder) / "vendor/eecircuit-engine/1.9.0/eecircuit-engine.mjs"
    if engine_file.is_file():
        assert s["engine"]["url"].endswith("eecircuit-engine.mjs") and s["engine"]["size_bytes"] == engine_file.stat().st_size
        assert s["poll_s"] == 20
    else:
        assert s["engine"] is None and s["poll_s"] == 2
    lib = lab.client.get("/api/v1/library").get_json()
    assert "R_1k" in lib["components"] and "ELEC_POWER" in lib["catalog"] and ".subckt OPAMP_GENERIC" in lib["model_lib"]

    tpl = lab.client.get("/api/v1/templates/start?practice=p2-rc-lowpass").get_json()["breadboard"]
    r = lab.call("post", "/log", {"events": [{"kind": "apply", "verdict": "ok", "codes": [], "breadboard": tpl},
                                             {"kind": "scope_capture", "result": {"samples": 2000}, "ms": 120},
                                             {"kind": "nonsense"}, {"kind": "apply", "breadboard": {"parts": 3}}]})
    assert r.get_json() == {"success": True, "kept": 2}
    assert db.remelec_actions.count_documents({"checked_in": "browser"}) == 2
    assert db.remelec_circuits.count_documents({}) == 1
    assert lab.call("post", "/log", {"events": [{}] * 51}).status_code == 400

    build = lab.app.config["REMELEC_BUILD"]
    url = f"/static/{build}/js/app.js"
    plain = lab.client.get(url)
    assert plain.status_code == 200 and "immutable" in plain.headers["Cache-Control"] and plain.mimetype == "text/javascript"
    gz = Path(lab.app.static_folder) / "js/app.js.gz"
    gz.write_bytes(gzip.compress(plain.get_data()))
    try:
        r = lab.client.get(url, headers={"Accept-Encoding": "gzip, br"})
        assert r.headers["Content-Encoding"] == "gzip" and gzip.decompress(r.get_data()) == plain.get_data()
    finally:
        gz.unlink()
    assert "'wasm-unsafe-eval'" in plain.headers["Content-Security-Policy"]


def test_real_session_gets_a_station_released_late(make_lab):
    """No station at start (one released a few seconds late): the session is not broken, the next page request
    allocates it."""
    class Late(FakeAdapter):
        tries = 0

        def reserve(self, sid, experiment, requirements=()):
            Late.tries += 1
            if Late.tries == 1:
                from remelec_lab.adapter_client import AdapterError
                raise AdapterError(409, "No hay estaciones conectadas y disponibles")
            return super().reserve(sid, experiment, requirements)
    lab = make_lab(Late())
    s = lab.start("remelec-analog")                         # on_start found none; the page's first request gets it
    assert s["success"] and s["station_id"] == "station-001" and Late.tries == 2


def test_guide_formulas_are_kept_for_katex():
    """U12: TeX between dollars survives Markdown intact; money and escaped dollars stay text."""
    from remelec_lab.api import render_guide
    out = render_guide("The cut-off is $f_c = \\frac{1}{2 \\pi R C}$ here.\n\n$$H(s) = \\frac{1}{1 + s R C}$$\n\n"
                       "It costs 5 $ to 10 $, and \\$x\\$ is not a formula. Bold **_x_**.")
    assert '<span class="math" data-display="0">f_c = \\frac{1}{2 \\pi R C}</span>' in out
    assert '<div class="math" data-display="1">H(s) = \\frac{1}{1 + s R C}</div>' in out
    assert "5 $ to 10 $" in out and "$x$" in out and "<strong><em>x</em></strong>" in out
    assert "<p><div" not in out
