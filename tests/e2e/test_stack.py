"""End-to-end tests against a running stack (T4.3 S11, U14): LDE, Caddy, remelec-lab, and in real mode the adapter,
the broker and the station simulator.

Not part of the normal test run. With the stack up (compose.yaml, compose.production.yaml and, for real mode,
compose.hardware.yaml with --profile station-sim):

    pip install pytest playwright && playwright install chromium
    REMELEC_E2E=1 python -m pytest -q tests/e2e

Environment: REMELEC_E2E_URL (default https://localhost), REMELEC_E2E_ENV (the stack's .env, read for the LDE admin
password, never printed; default ./.env), REMELEC_E2E_BROWSER (chromium channel, e.g. msedge or chrome).

Each mode: log in to LDE, reserve the laboratory, open it, load the template of a guided practice, apply it, measure,
and end the session. The page must log no 4xx/5xx response and no script error on the way.
"""
import os
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("REMELEC_E2E") != "1", reason="REMELEC_E2E=1 and a running stack")
BASE = os.environ.get("REMELEC_E2E_URL", "https://localhost")
ENV = Path(os.environ.get("REMELEC_E2E_ENV", Path(__file__).resolve().parents[2] / ".env"))


def admin_password():
    for line in ENV.read_text().splitlines():
        if line.startswith("LDE_ADMIN_PASSWORD="):
            return line.split("=", 1)[1].strip().strip('"')
    pytest.skip("no LDE_ADMIN_PASSWORD in the .env")


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        channel = os.environ.get("REMELEC_E2E_BROWSER")
        b = p.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        yield b
        b.close()


def open_lab(browser, laboratory):
    ctx = browser.new_context(ignore_https_errors=True, viewport={"width": 1600, "height": 1000})
    page = ctx.new_page()
    problems = []
    page.on("response", lambda r: problems.append(f"{r.status} {r.request.method} {r.url.split('?')[0]}")
            if r.status >= 400 else None)
    page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
    page.on("dialog", lambda d: d.accept())
    page.goto(f"{BASE}/login")
    page.fill("input[name=username]", "admin")
    page.fill("input[name=password]", admin_password())
    page.click("form[action='/login'] [type=submit]")
    page.wait_for_load_state()
    res = page.request.post(f"{BASE}/user/api/reservations/", data={"laboratory": laboratory, "group": "All laboratories"}).json()
    assert "reservation_id" in res, res.get("message")
    url = None
    for _ in range(40):
        st = page.request.get(f"{BASE}/user/api/reservations/{res['reservation_id']}?max_time=2").json()
        if st.get("url"):
            url = st["url"]
            break
        assert st.get("status") not in ("error", "cancelled", "finished"), st.get("status")
    assert url, "no laboratory URL from LDE"
    page.goto(url)                                      # the callback URL is never printed: it opens a session
    page.wait_for_selector("#palette li", timeout=60000)
    return ctx, page, problems, res["reservation_id"]


def load_guide_template(page, guide):
    page.click("button[data-tab=guide]")
    if page.is_visible("#guide-select"):
        page.select_option("#guide-select", guide)
    page.wait_for_selector("#templates button", timeout=15000)
    page.click("#templates button")
    page.wait_for_timeout(1500)


def until(page, predicate, timeout_s=20):
    """Poll from Python: the laboratory's CSP forbids evaluating strings, which wait_for_function needs."""
    for _ in range(int(timeout_s * 4)):
        if predicate():
            return True
        page.wait_for_timeout(250)
    return False


def end(page, ctx, rid):
    page.request.delete(f"{BASE}/user/api/reservations/{rid}")
    ctx.close()


def test_simulator_mode_inverting_amplifier(browser):
    ctx, page, problems, rid = open_lab(browser, "remelec-analog-sim")
    assert "Simulador" in page.inner_text("#mode-badge") or "Simulator" in page.inner_text("#mode-badge")
    load_guide_template(page, "p3-inverting-amp")
    page.click("#btn-apply")
    page.wait_for_timeout(2500)
    assert "refus" not in page.inner_text("#issues").lower()
    page.click("#instrument-tabs [data-tab=scope]")
    page.click("#inst-scope button.primary")
    assert until(page, lambda: page.query_selector("#scope-meas") and "CH2 Vpp" in page.inner_text("#scope-meas"))
    meas = page.inner_text("#scope-meas")
    vpp = [float(x.replace(",", ".")) for x in re.findall(r"Vpp ([0-9.,]+) V", meas)]
    assert len(vpp) == 2 and 8 < vpp[1] / vpp[0] < 12, meas            # gain about -10
    end(page, ctx, rid)
    assert not problems, problems


def test_real_mode_on_the_station_simulator(browser):
    ctx, page, problems, rid = open_lab(browser, "remelec-analog")
    station = page.inner_text("#station")
    if not station.strip():
        end(page, ctx, rid)
        pytest.skip("no station allocated (hardware profile or station-sim not running)")
    load_guide_template(page, "p1-ohm")
    page.click("#btn-apply")
    assert until(page, lambda: page.is_enabled("#btn-apply"))
    page.wait_for_timeout(3000)
    assert "refus" not in page.inner_text("#issues").lower(), page.inner_text("#issues")
    page.click("#instrument-tabs [data-tab=dmm]")
    page.click("#inst-dmm button")
    page.wait_for_timeout(3000)
    assert re.search(r"[0-9]", page.inner_text("#inst-dmm"))
    end(page, ctx, rid)
    assert not problems, problems
