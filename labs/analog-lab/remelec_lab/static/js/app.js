// REMELEC laboratory page (T4.4): wires the breadboard, the check, the instruments and the session together.
import { Board, WIRE_COLORS } from "./board.js";
import { Instruments } from "./instruments.js";
import { Loader } from "./loader.js";
import { Engine } from "./sim/engine.js";
import { Checker, LocalApi } from "./sim/local.js";
import { Api, el, lang, loadLang, localText, t } from "./util.js";

const body = document.body;
const api = new Api(body.dataset.api);
const staticBase = body.dataset.static;
const $ = (id) => document.getElementById(id);
const DRAFT_KEY = "remelec-draft";
const CARRY_KEY = "remelec-carry";          // the circuit taken to the other mode (localStorage: LDE may open a new tab)
const CARRY_MAX_AGE_MS = 15 * 60 * 1000;

let stickyNote = null;
// labApi answers apply, clear and the instruments: the browser in simulator mode (LocalApi), the server otherwise.
// checker validates while editing in the browser (both modes); the server validates again before a real station.
let labApi = api, checker = null, engineReady = Promise.resolve(null), checkSeq = 0, serverCheckTimer = null;
const SERVER_CHECK_PAUSE_MS = 1500;
const ENGINE_TIMEOUT_MS = 180000;
let session = null, board = null, inst = null, checkTimer = null, lastReport = null, timeLeft = 0;

const emptyDoc = () => ({ schema: "remelec.breadboard/1", board: "remelec-bb30", parts: [], wires: [],
  sources: { psu: { enabled: false }, afg: { enabled: false } }, ranges: { ch1: "high", ch2: "high" } });

function banner(text, kind = "info") {
  const b = $("banner");
  b.hidden = !text; b.textContent = text || ""; b.className = `banner ${kind}`;
}

function saveDraft() { try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify(board.doc)); } catch (e) { /* storage may be blocked */ } }
function loadDraft() { try { return JSON.parse(sessionStorage.getItem(DRAFT_KEY)); } catch (e) { return null; } }

function takeCarried() {
  try {
    const c = JSON.parse(localStorage.getItem(CARRY_KEY));
    localStorage.removeItem(CARRY_KEY);
    return c && Date.now() - c.at < CARRY_MAX_AGE_MS && c.doc?.schema === "remelec.breadboard/1" ? c.doc : null;
  } catch (e) { return null; }
}

function goOtherMode() {
  const o = session.practice.other_mode;
  if (!o?.url || !confirm(t(o.mode === "real" ? "confirm_to_real" : "confirm_to_sim"))) return;
  try { localStorage.setItem(CARRY_KEY, JSON.stringify({ at: Date.now(), doc: board.doc })); } catch (e) { /* blocked */ }
  window.location.href = o.url;
}

function updateDraftState() {
  const n = board.pendingChanges();
  $("draft-state").textContent = n ? t("draft_dirty", { n }) : t("draft_clean");
  $("draft-state").className = n ? "draft dirty" : "draft";
  const nodes = board.nodeSummary();
  $("nodes").textContent = `${t("nodes")}: ${nodes.text || "—"}`;
}

function renderIssues(report, note) {
  const list = $("issues");
  list.innerHTML = "";
  if (note) list.append(el("li", { class: "note" }, note));
  if (!report) return;
  if (!report.issues.length) list.append(el("li", { class: "ok" }, t("no_issues")));
  for (const i of report.issues) {
    const icon = i.severity === "error" ? "✕" : i.severity === "warning" ? "⚠" : "ⓘ";
    list.append(el("li", { class: i.severity }, el("span", { class: "icon" }, icon), el("div", {},
      el("p", {}, i.message), i.hint ? el("p", { class: "hint" }, i.hint) : null)));
  }
  $("btn-apply").disabled = report.verdict === "refused";
}

async function check({ server = false } = {}) {
  const seq = ++checkSeq, doc = JSON.parse(JSON.stringify(board.doc));
  await engineReady;
  let r;
  if (checker && !server) {
    const out = await checker.check(doc, session.mode);
    r = { success: true, report: out.report, netlist: out.netlist };
  } else {
    r = await api.post("/circuit/check", doc);
  }
  if (!r.success || seq !== checkSeq) return;           // a newer edit has already been checked
  lastReport = r.report;
  board.setIssues(r.report.issues, r.netlist?.nets);
  renderIssues(r.report, server && session.mode === "real" ? t("server_check") : stickyNote);
  // a real station: the browser's check is instant, the server's adds the mapping onto the station (and is the one
  // that counts). Asked once the student pauses, and only if the browser has not refused the circuit already.
  if (!server && checker && session.mode === "real" && r.report.verdict !== "refused") {
    clearTimeout(serverCheckTimer);
    serverCheckTimer = setTimeout(() => { if (seq === checkSeq) check({ server: true }); }, SERVER_CHECK_PAUSE_MS);
  }
}

async function startEngine() {
  const e = session.engine;
  if (!e || !window.WebAssembly || !window.Worker) return null;
  const loader = new Loader($("loader"));
  loader.start();
  try {
    const lib = await api.get("/library");
    if (!lib.success) throw new Error("library");
    const engine = new Engine({ url: e.url, sizeBytes: e.size_bytes, modelLib: lib.model_lib, workerUrl: e.worker_url, version: e.version });
    await Promise.race([
      engine.start((f) => loader.progress(f, e.size_bytes), (ph) => loader.phase(ph)),
      new Promise((_, rej) => setTimeout(() => rej(new Error("engine timeout")), ENGINE_TIMEOUT_MS)),
    ]);
    loader.done();
    return new Checker({ library: lib.components, catalog: lib.catalog, version: lib.version, engine: engine.spice,
      palette: new Set(session.palette.map((p) => p.component)), limits: session.practice.limits,
      onSimulationFailure: session.practice.on_simulation_failure }, lang);
  } catch (err) {
    loader.done();
    console.warn("simulation engine unavailable, using the server", err);
    banner(t("loading_failed"), "warn");
    return null;
  }
}

function changed() {
  stickyNote = null;
  saveDraft();
  summary();
  updateDraftState();
  clearTimeout(checkTimer);
  checkTimer = setTimeout(check, 500);
}

async function apply() {
  $("btn-apply").disabled = true;
  renderIssues(lastReport, t("applying"));
  const r = await labApi.put("/circuit", board.doc);
  if (r.success) {
    board.applied = JSON.parse(JSON.stringify(r.applied));
    lastReport = r.report;
    board.setIssues(r.report.issues);
    renderIssues(r.report, t("applied_ok"));
  } else if (r.error?.report) {
    lastReport = r.error.report;
    board.setIssues(r.error.report.issues);
    renderIssues(r.error.report, t("refused"));
  } else {
    renderIssues(lastReport, `${t("error")}: ${r.error?.message || r.status}`);
  }
  $("btn-apply").disabled = false;
  updateDraftState();
}

async function clearAll() {
  if (!confirm(t("confirm_clear"))) return;
  const r = await labApi.del("/circuit");
  if (!r.success) return renderIssues(lastReport, r.error?.message);
  board.applied = null;
  board.load(emptyDoc(), null);
  inst.refresh();
  changed();
}

function undo() {
  board.load(board.applied || emptyDoc(), board.applied);
  inst.refresh();
  changed();
}

function download() {
  const blob = new Blob([JSON.stringify(board.doc, null, 2)], { type: "application/json" });
  el("a", { href: URL.createObjectURL(blob), download: `${session.practice.id}.breadboard.json` }).click();
}

async function upload(file) {
  try {
    const doc = JSON.parse(await file.text());
    if (doc.schema !== "remelec.breadboard/1" || !Array.isArray(doc.parts) || !Array.isArray(doc.wires)) throw new Error();
    board.load(doc, board.applied);
    inst.refresh();
    changed();
  } catch (e) { renderIssues(lastReport, t("file_bad")); }
}

function buildPalette() {
  const ul = $("palette");
  ul.innerHTML = "";
  for (const p of session.palette) {
    const left = board.remaining(p.component);
    const item = el("li", { class: left === 0 ? "out" : "", tabindex: 0 },
      el("span", { class: `sym ${p.type}` }, { resistor: "R", capacitor: "C", led: "D", diode: "D", zener: "D", bjt: "Q", opamp: "U", potentiometer: "RV", inductor: "L" }[p.type] || "?"),
      el("span", { class: "pname" }, p.label),
      el("span", { class: "stock" }, left === null ? "" : `${left} ${t("available")}`));
    const place = () => board.startPlace(p.component);
    item.addEventListener("click", place);
    item.addEventListener("keydown", (e) => { if (e.key === "Enter") place(); });
    ul.append(item);
  }
  const colors = $("wire-colors");
  colors.innerHTML = "";
  for (const [name, hex] of Object.entries(WIRE_COLORS)) {
    const b = el("button", { class: `swatch${board.wireColor === name ? " on" : ""}`, title: name, style: `background:${hex}` });
    b.addEventListener("click", () => {
      board.wireColor = name;
      if (board.selection?.kind === "wire") { board.doc.wires[board.selection.id].color = name; changed(); }
      buildPalette(); board.render();
    });
    colors.append(b);
  }
}

let guideId = null;

// U12: the formulas of the guide (<span|div class="math">TeX</…>, from the server) with KaTeX; plain TeX if it is missing
function renderMath(root) {
  if (!window.katex) return;
  for (const m of root.querySelectorAll(".math")) {
    try { window.katex.render(m.textContent, m, { displayMode: m.dataset.display === "1", throwOnError: false }); }
    catch { /* leave the TeX as text */ }
  }
}

function buildGuideSelect() {
  const sel = $("guide-select");
  sel.innerHTML = "";
  for (const g of session.practice.guides) sel.append(el("option", { value: g.id }, localText(g.title)));
  sel.value = guideId || session.practice.guides[0].id;
  sel.parentElement.hidden = session.practice.guides.length < 2;
}

async function loadGuide() {
  const current = session.practice.guides.find((g) => g.id === guideId) || session.practice.guides[0];
  guideId = current.id;
  const g = await api.get(`/guide?practice=${encodeURIComponent(guideId)}`);
  $("guide").innerHTML = g.html || "";
  renderMath($("guide"));
  $("guide-summary").textContent = current === session.practice.guides[0] ? "" : localText(current.summary);
  const box = $("templates");
  box.innerHTML = "";
  for (const tpl of current.templates) {
    const b = el("button", { class: "primary" }, localText(tpl.label));
    b.addEventListener("click", async () => {
      if (board.doc.parts.length && !confirm(t("confirm_template"))) return;
      const r = await api.get(`/templates/${tpl.id}?practice=${encodeURIComponent(guideId)}`);
      if (r.success) { board.load(r.breadboard, board.applied); inst.refresh(); changed(); renderIssues(lastReport, t("template_loaded")); }
    });
    box.append(b);
  }
}

function header() {
  $("practice-title").textContent = localText(session.practice.title);
  const badge = $("mode-badge");
  badge.textContent = t(session.station_simulated ? "mode_station_simulated" : session.mode === "sim" ? "mode_sim" : "mode_real");
  badge.className = `badge ${session.mode}`;
  $("station").textContent = session.station_id || "";
  const other = $("other-mode"), o = session.practice.other_mode;
  if (o?.url) {
    other.hidden = false;
    other.textContent = t(o.mode === "real" ? "to_real" : "to_sim");
    other.href = o.url;
    other.className = "other-mode btn";
  }
  if (session.mode === "sim" || session.station_simulated) banner(t("sim_banner"), "sim");
}

function tick() {
  timeLeft = Math.max(0, timeLeft - 1);
  const m = Math.floor(timeLeft / 60), s = String(Math.floor(timeLeft % 60)).padStart(2, "0");
  $("timer").textContent = `⏱ ${m}:${s}`;
  if (timeLeft > 0 && timeLeft < 120) banner(t("ending"), "warn");
  if (timeLeft <= 0) end();
}

let backUrl = null;
const timers = [];
function end(back) {
  if (back) backUrl = back;
  if (board.readOnly) return;
  board.readOnly = true;
  timers.forEach(clearInterval);
  document.querySelectorAll("button, input, select").forEach((e) => { if (!e.dataset.lang) e.disabled = true; });
  banner(t("ended"), "warn");
  if (backUrl && /^https?:\/\//.test(backUrl)) {
    const a = el("a", { href: backUrl, class: "back" }, t("back_to_lde"));
    $("banner").append(" ", a);
  }
}

async function poll() {
  const r = await api.get("/events");
  const conn = $("connection");
  if (!r.success) {
    conn.textContent = t("disconnected"); conn.className = "conn off";
    if ([401, 403, 404, 410].includes(r.status)) end(r.error?.back);
    return;
  }
  conn.textContent = t("connected"); conn.className = "conn";
  timeLeft = r.time_left;
  if (r.station) $("summary-station").textContent = t("station_state", { s: r.station });
  const seen = Number(sessionStorage.getItem("remelec-events") || 0);
  r.events.slice(seen).forEach((ev) => banner(ev.message, ev.severity === "critical" ? "err" : "warn"));
  sessionStorage.setItem("remelec-events", String(r.events.length));
  if (labApi === api && JSON.stringify(r.applied) !== JSON.stringify(board.applied)) {
    board.applied = r.applied;
    if (r.applied && r.applied.sources.psu.enabled !== board.doc.sources.psu.enabled) { board.doc.sources.psu = r.applied.sources.psu; inst.refresh(); }
    board.render(); updateDraftState();
  }
}

function summary() {
  const doc = board.doc, s = inst.summary;
  const psu = doc.sources.psu.enabled ? (s.psu || `${doc.sources.psu.voltage} V / ${doc.sources.psu.current_limit_ma} mA`) : t("off");
  const a = doc.sources.afg;
  const afg = a.enabled ? `${t(a.waveform)} ${a.frequency_hz} Hz · ${a.amplitude_vpp} Vpp · ${a.offset_v} V` : t("off");
  const keep = $("summary-station")?.textContent || "";
  $("summary").replaceChildren(...[el("p", {}, t("summary_psu", { v: psu })), el("p", {}, t("summary_afg", { v: afg })),
    s.dmm ? el("p", {}, `${t("dmm")}: ${s.dmm}`) : null, s.amm ? el("p", {}, `${t("current")}: ${s.amm}`) : null,
    el("p", { id: "summary-station", class: "ok" }, keep)].filter(Boolean));
}

async function main() {
  const startLang = (navigator.language || "es").startsWith("en") ? "en" : "es";
  await loadLang(staticBase, startLang);
  session = await api.get("/session");
  // a real station not free yet (released a few seconds late): wait for it instead of failing the whole reservation
  for (let k = 0; !session.success && session.error?.code === "no_station" && k < 36; k++) {
    banner(t("waiting_station"), "warn");
    await new Promise((r) => setTimeout(r, 5000));
    session = await api.get("/session");
  }
  if (!session.success) { banner(t("session_error", { code: session.error?.code || session.status }), "err"); return; }
  banner("");
  api.csrf = session.csrf;
  if (session.lang && session.lang !== lang()) await loadLang(staticBase, session.lang);
  api.lang = lang();
  timeLeft = session.time_left;
  board = new Board($("board"), { onChange: () => { buildPalette(); changed(); summary(); } });
  board.setLibrary(session.palette);
  const carried = takeCarried();
  board.load(carried || loadDraft() || session.applied || emptyDoc(), session.applied);
  inst = new Instruments({
    api, getDoc: () => board.doc, isApplied: () => !!board.applied,
    setSources: (name, value) => { board.doc.sources[name] = value; inst.refresh(); changed(); summary(); },
    setRanges: (patch) => { board.doc.ranges = { ...(board.doc.ranges || {}), ...patch }; changed(); },
    onMessage: (msg) => renderIssues(lastReport, msg),
  });
  inst.onSummary = summary;
  inst.build(session.practice.instruments);
  header(); buildPalette(); summary(); updateDraftState(); buildGuideSelect(); loadGuide();
  if (carried) { stickyNote = t("carried"); saveDraft(); }
  $("other-mode").addEventListener("click", (e) => { e.preventDefault(); goOtherMode(); });
  $("guide-select").addEventListener("change", (e) => { guideId = e.target.value; loadGuide(); });
  if (session.report) { lastReport = session.report; renderIssues(session.report); board.setIssues(session.report.issues); }
  engineReady = startEngine().then((c) => {
    checker = c;
    if (c && session.mode === "sim") {
      labApi = new LocalApi(api, c, () => ({ simulation_failed: t("sim_failed_local") }));
      inst.api = labApi;
      if (labApi.applied && !board.applied) { board.applied = labApi.applied; board.render(); updateDraftState(); }
    }
    return c;
  });
  check();
  $("btn-check").addEventListener("click", () => check({ server: session.mode === "real" }));
  $("btn-apply").addEventListener("click", apply);
  $("btn-undo").addEventListener("click", undo);
  $("btn-clear").addEventListener("click", clearAll);
  $("btn-save").addEventListener("click", download);
  $("file-load").addEventListener("change", (e) => e.target.files[0] && upload(e.target.files[0]));
  document.querySelectorAll(".tabs [data-tab]").forEach((b) => b.addEventListener("click", () => {
    if (!["parts", "guide"].includes(b.dataset.tab)) return;
    document.querySelectorAll(".left .tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $("tab-parts").hidden = b.dataset.tab !== "parts"; $("tab-guide").hidden = b.dataset.tab !== "guide";
  }));
  document.querySelectorAll("[data-lang]").forEach((b) => b.addEventListener("click", async () => {
    await loadLang(staticBase, b.dataset.lang); api.lang = lang(); labApi.lang = lang();
    header(); buildPalette(); inst.build(session.practice.instruments); summary(); updateDraftState(); buildGuideSelect(); loadGuide(); check(); board.render();
  }));
  // with the simulator in the browser the server is asked only whether the session goes on (poll_s: 20 s); a real
  // station needs its events often and its lease renewed
  timers.push(setInterval(tick, 1000), setInterval(poll, (session.poll_s || 2) * 1000));
  if (session.mode === "real") timers.push(setInterval(() => api.post("/heartbeat"), 30000));
}

main();
