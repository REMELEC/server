// The four instruments (T4.4). Source and range settings live in the breadboard document (validated on Apply);
// measurements go to the API.
import { el, fmtEng, fmtNum, parseEng, t } from "./util.js";

const TIMEBASES = [1e-6, 2e-6, 5e-6, 10e-6, 20e-6, 50e-6, 100e-6, 200e-6, 500e-6, 1e-3, 2e-3, 5e-3, 10e-3, 20e-3, 50e-3, 100e-3, 200e-3];
const VDIV = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5];
const MAX_RATE = 3777777;

function field(label, input) { return el("label", { class: "field" }, el("span", {}, label), input); }

function numInput(value, onchange) {
  const inp = el("input", { type: "text", inputmode: "decimal", value: String(value).replace(".", ",") });
  inp.addEventListener("change", () => {
    const v = parseEng(inp.value);
    if (isFinite(v)) onchange(v); else inp.classList.add("bad");
  });
  return inp;
}

export class Instruments {
  constructor({ api, getDoc, setSources, setRanges, isApplied, onMessage }) {
    Object.assign(this, { api, getDoc, setSources, setRanges, isApplied, onMessage });
    this.scope = { tdiv: 200e-6, vdiv: [0.5, 0.5], pos: [0, 0], coupling: ["DC", "DC"], trig: 1, edge: "rising", level: 0, pre: 10, last: null, running: false,
                   cursors: { mode: "off", a: 0.3, b: 0.7, drag: null } };   // a, b: fractions of the screen (U11)
    this.dmm = { repeat: false, timer: null };
    this.summary = {};
  }

  build(instruments) {
    const tabs = document.getElementById("instrument-tabs");
    tabs.innerHTML = "";
    const order = ["psu", "afg", "dmm", "scope"].filter((k) => (k === "dmm" ? instruments.includes("voltmeter") || instruments.includes("ammeter") : instruments.includes(k)));
    order.forEach((k, i) => {
      const b = el("button", { "data-tab": k, class: i === order.length - 1 ? "on" : "" }, t(k));
      b.addEventListener("click", () => this.show(k));
      tabs.append(b);
    });
    this.instruments = instruments;
    this.renderPsu(); this.renderAfg(); this.renderDmm(); this.renderScope();
    this.show(order[order.length - 1]);
  }

  show(k) {
    for (const id of ["psu", "afg", "dmm", "scope"]) document.getElementById(`inst-${id}`).hidden = id !== k;
    document.querySelectorAll("#instrument-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === k));
  }

  refresh() { this.renderPsu(); this.renderAfg(); this.renderScopeControls(); }

  renderPsu() {
    const box = document.getElementById("inst-psu");
    const src = this.getDoc().sources.psu;
    const set = (patch) => this.setSources("psu", { voltage: 5, current_limit_ma: 20, ...src, ...patch });
    const on = el("input", { type: "checkbox", checked: !!src.enabled });
    on.addEventListener("change", () => set({ enabled: on.checked }));
    const reading = el("p", { class: "reading", id: "psu-reading" }, "—");
    const read = el("button", {}, t("read"));
    read.addEventListener("click", () => this.readPsu());
    box.replaceChildren(
      field(t("enabled"), on),
      field(t("voltage"), numInput(src.voltage ?? 5, (v) => set({ voltage: Math.max(0, Math.min(12, v)) }))),
      field(t("current_limit"), numInput(src.current_limit_ma ?? 20, (v) => set({ current_limit_ma: Math.max(1, Math.min(150, v)) }))),
      el("div", { class: "row" }, read), reading);
  }

  async readPsu() {
    if (!this.isApplied()) return this.onMessage(t("need_apply"));
    const r = await this.api.post("/psu/reading");
    if (!r.success) return this.onMessage(r.error?.message || t("error"));
    const txt = r.on ? `${fmtNum(r.voltage, 3)} V · ${fmtNum(r.current_ma, 2)} mA${r.limited ? " · LIMIT" : ""}` : t("off");
    document.getElementById("psu-reading").textContent = txt;
    this.summary.psu = txt; this.onSummary?.();
  }

  renderAfg() {
    const box = document.getElementById("inst-afg");
    const src = this.getDoc().sources.afg;
    const base = { waveform: "sine", frequency_hz: 1000, amplitude_vpp: 1, offset_v: 0 };
    const set = (patch) => this.setSources("afg", { ...base, ...src, ...patch });
    const on = el("input", { type: "checkbox", checked: !!src.enabled });
    on.addEventListener("change", () => set({ enabled: on.checked }));
    const wave = el("select", {}, ...["sine", "triangle", "square"].map((w) => el("option", { value: w, selected: (src.waveform || "sine") === w }, t(w))));
    wave.addEventListener("change", () => set({ waveform: wave.value }));
    box.replaceChildren(
      field(t("afg_on"), on), field(t("waveform"), wave),
      field(t("frequency"), numInput(src.frequency_hz ?? 1000, (v) => set({ frequency_hz: Math.max(0.1, Math.min(100000, v)) }))),
      field(t("amplitude"), numInput(src.amplitude_vpp ?? 1, (v) => set({ amplitude_vpp: Math.max(0, Math.min(10, v)) }))),
      field(t("offset"), numInput(src.offset_v ?? 0, (v) => set({ offset_v: Math.max(-5, Math.min(5, v)) }))));
  }

  renderDmm() {
    const box = document.getElementById("inst-dmm");
    const parts = [];
    if (this.instruments.includes("voltmeter")) {
      const ch = el("select", {}, el("option", { value: 1 }, "CH1"), el("option", { value: 2 }, "CH2"));
      const out = el("p", { class: "reading big", id: "dmm-v" }, "—");
      const go = el("button", {}, t("measure"));
      go.addEventListener("click", () => this.measureV(Number(ch.value)));
      parts.push(el("h4", {}, t("dc_voltage")), field(t("channel"), ch), el("div", { class: "row" }, go), out);
      this.dmmChannel = ch;
    }
    if (this.instruments.includes("ammeter")) {
      const rng = el("select", {}, ...["auto", "low", "high"].map((r) => el("option", { value: r }, t(r))));
      const out = el("p", { class: "reading big", id: "dmm-i" }, "—");
      const go = el("button", {}, t("measure"));
      go.addEventListener("click", () => this.measureI(rng.value));
      parts.push(el("h4", {}, t("current")), field(t("range"), rng), el("div", { class: "row" }, go), out);
      this.dmmRange = rng;
    }
    const rep = el("input", { type: "checkbox" });
    rep.addEventListener("change", () => {
      clearInterval(this.dmm.timer);
      if (rep.checked) this.dmm.timer = setInterval(() => {
        if (this.dmmChannel) this.measureV(Number(this.dmmChannel.value));
        if (this.dmmRange) setTimeout(() => this.measureI(this.dmmRange.value), 300);
      }, 1200);
    });
    parts.push(field(t("repeat"), rep));
    box.replaceChildren(...parts);
  }

  async measureV(ch) {
    if (!this.isApplied()) return this.onMessage(t("need_apply"));
    const r = await this.api.post("/measure/voltage", { channel: ch });
    if (!r.success) return r.status === 429 ? null : this.onMessage(r.error?.message || t("error"));
    const txt = r.overload ? t("overload") : `${fmtNum(r.voltage, 4)} V`;
    document.getElementById("dmm-v").textContent = `CH${ch}: ${txt}`;
    this.summary.dmm = `CH${ch} ${txt}`; this.onSummary?.();
  }

  async measureI(rng) {
    if (!this.isApplied()) return this.onMessage(t("need_apply"));
    const r = await this.api.post("/measure/current", { range: rng });
    if (!r.success) return r.status === 429 ? null : this.onMessage(r.error?.message || t("error"));
    const txt = r.overload ? t("overload") : `${fmtNum(r.current_ma, 3)} mA (${t(r.range)})`;
    document.getElementById("dmm-i").textContent = txt;
    this.summary.amm = txt; this.onSummary?.();
  }

  renderScope() {
    const box = document.getElementById("inst-scope");
    this.canvas = el("canvas", { width: 900, height: 600, class: "scope" });
    this.scopeCtl = el("div", { class: "scope-ctl" });
    this.measBox = el("p", { class: "muted", id: "scope-meas" });
    this.cursorBox = el("p", { class: "small", id: "scope-cursors" });
    this.bindCursors();
    this.rateBox = el("p", { class: "muted small", id: "scope-rate" });
    const single = el("button", { class: "primary" }, t("single"));
    single.addEventListener("click", () => this.capture());
    const cont = el("button", {}, t("continuous"));
    cont.addEventListener("click", () => {
      this.scope.running = !this.scope.running;
      cont.textContent = this.scope.running ? t("stop") : t("continuous");
      if (this.scope.running) this.loop();
    });
    const csv = el("button", {}, t("csv"));
    csv.addEventListener("click", () => this.csv());
    box.replaceChildren(this.canvas, this.scopeCtl, this.measBox, this.cursorBox, this.rateBox, el("div", { class: "row" }, single, cont, csv));
    this.renderScopeControls();
    this.draw();
  }

  renderScopeControls() {
    if (!this.scopeCtl) return;
    const sc = this.scope;
    const sel = (values, current, fmt, onchange) => {
      const s = el("select", {}, ...values.map((v) => el("option", { value: v, selected: v === current }, fmt(v))));
      s.addEventListener("change", () => onchange(s.value));
      return s;
    };
    const rows = [field(t("timebase"), sel(TIMEBASES, sc.tdiv, (v) => fmtEng(v, "s/div"), (v) => { sc.tdiv = Number(v); this.draw(); }))];
    for (const k of [0, 1]) {
      rows.push(el("div", { class: "row ch" + (k + 1) },
        el("strong", {}, `CH${k + 1}`),
        sel(VDIV, sc.vdiv[k], (v) => fmtEng(v, "V/div"), (v) => {
          sc.vdiv[k] = Number(v);
          const low = 4 * sc.vdiv[k] <= 1.25;
          this.setRanges({ [`ch${k + 1}`]: low ? "low" : "high" });
          this.draw();
        }),
        sel(["DC", "AC"], sc.coupling[k], (v) => v, (v) => { sc.coupling[k] = v; this.draw(); }),
        numInput(sc.pos[k], (v) => { sc.pos[k] = v; this.draw(); })));
    }
    rows.push(el("div", { class: "row" }, el("span", {}, t("trigger")),
      sel([0, 1, 2], sc.trig, (v) => (Number(v) ? `CH${v}` : t("none")), (v) => { sc.trig = Number(v); }),
      sel(["rising", "falling"], sc.edge, (v) => t(v), (v) => { sc.edge = v; }),
      numInput(sc.level, (v) => { sc.level = v; }), numInput(sc.pre, (v) => { sc.pre = Math.max(0, Math.min(90, v)); })));
    rows.push(el("div", { class: "row" }, el("span", {}, t("cursors")),
      sel(["off", "time", "v1", "v2"], sc.cursors.mode, (v) => t("cursor_" + v), (v) => { sc.cursors.mode = v; this.draw(); })));
    this.scopeCtl.replaceChildren(...rows);
  }

  // U11: drag the nearer cursor with the pointer (mouse, pen or touch); arrow keys move the last one dragged
  bindCursors() {
    const cv = this.canvas, cu = this.scope.cursors;
    const frac = (ev) => {
      const r = cv.getBoundingClientRect();
      return cu.mode === "time" ? (ev.clientX - r.left) / r.width : (ev.clientY - r.top) / r.height;
    };
    cv.addEventListener("pointerdown", (ev) => {
      if (cu.mode === "off") return;
      const f = frac(ev);
      cu.drag = Math.abs(f - cu.a) <= Math.abs(f - cu.b) ? "a" : "b";
      cu.last = cu.drag;
      cv.setPointerCapture(ev.pointerId);
    });
    cv.addEventListener("pointermove", (ev) => {
      if (!cu.drag) return;
      cu[cu.drag] = Math.max(0, Math.min(1, frac(ev)));
      this.draw();
    });
    const stop = () => { cu.drag = null; };
    cv.addEventListener("pointerup", stop);
    cv.addEventListener("pointercancel", stop);
    cv.tabIndex = 0;
    cv.addEventListener("keydown", (ev) => {
      if (cu.mode === "off" || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(ev.key)) return;
      const k = cu.last || "a", step = ev.shiftKey ? 0.01 : 0.002;
      cu[k] = Math.max(0, Math.min(1, cu[k] + (ev.key === "ArrowRight" || ev.key === "ArrowDown" ? step : -step)));
      ev.preventDefault();
      this.draw();
    });
  }

  drawCursors(g, W, H, c, start, shown, dt) {
    const sc = this.scope, cu = sc.cursors;
    if (cu.mode === "off") { this.cursorBox.textContent = ""; return; }
    g.save();
    g.setLineDash([8, 6]); g.lineWidth = 1.5;
    g.strokeStyle = cu.mode === "v2" ? "#00BFA6" : cu.mode === "v1" ? "#FFD54F" : "#E8EEF5";
    for (const f of [cu.a, cu.b]) {
      g.beginPath();
      if (cu.mode === "time") { g.moveTo(f * W, 0); g.lineTo(f * W, H); } else { g.moveTo(0, f * H); g.lineTo(W, f * H); }
      g.stroke();
    }
    g.restore();
    if (cu.mode === "time") {
      const span = 10 * sc.tdiv, ta = cu.a * span, tb = cu.b * span, d = Math.abs(tb - ta);
      let txt = `${t("cursor_time")}: Δt ${fmtEng(d, "s")}` + (d > 0 ? `, 1/Δt ${fmtEng(1 / d, "Hz")}` : "");
      if (c && shown > 1) {
        const at = (f, arr) => arr[start + Math.round(f * (shown - 1))];
        txt += ` · A: CH1 ${fmtNum(at(cu.a, c.ch1), 3)} V, CH2 ${fmtNum(at(cu.a, c.ch2), 3)} V` +
               ` · B: CH1 ${fmtNum(at(cu.b, c.ch1), 3)} V, CH2 ${fmtNum(at(cu.b, c.ch2), 3)} V`;
      }
      this.cursorBox.textContent = txt;
    } else {
      const k = cu.mode === "v2" ? 1 : 0;
      const volts = (f) => ((0.5 - f) * 8 - sc.pos[k]) * sc.vdiv[k];
      const va = volts(cu.a), vb = volts(cu.b);
      this.cursorBox.textContent = `CH${k + 1}: A ${fmtNum(va, 3)} V, B ${fmtNum(vb, 3)} V, ΔV ${fmtNum(Math.abs(va - vb), 3)} V`;
    }
  }

  async capture() {
    if (!this.isApplied()) { this.onMessage(t("need_apply")); return false; }
    const sc = this.scope;
    const window = 10 * sc.tdiv;
    let samples = 1000, rate = Math.round(samples / window);
    if (rate > MAX_RATE) { rate = MAX_RATE; samples = Math.max(2, Math.min(8192, Math.round(rate * window))); }
    if (rate < 1) rate = 1;
    const r = await this.api.post("/scope/capture", {
      sample_rate: rate, samples, trigger_channel: sc.trig, trigger_level_v: sc.level, trigger_edge: sc.edge,
      pretrigger: Math.floor((samples * sc.pre) / 100),
    });
    if (!r.success) { if (r.status !== 429) this.onMessage(r.error?.message || t("error")); return false; }
    sc.last = r;
    this.rateBox.textContent = t("rate_note", { rate: fmtEng(r.sample_rate, "S/s"), n: r.samples }) + (r.simulated ? " · sim" : "");
    this.draw();
    return true;
  }

  async loop() {
    while (this.scope.running) {
      const ok = await this.capture();
      if (!ok) { this.scope.running = false; break; }
      await new Promise((res) => setTimeout(res, 1050));
    }
  }

  csv() {
    const c = this.scope.last;
    if (!c) return;
    const dt = 1 / c.sample_rate;
    const lines = ["t_s,ch1_v,ch2_v", ...c.ch1.map((v, i) => `${(i * dt).toExponential(6)},${v},${c.ch2[i]}`)];
    const a = el("a", { href: URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" })), download: "remelec-scope.csv" });
    a.click();
  }

  draw() {
    const cv = this.canvas;
    if (!cv) return;
    const g = cv.getContext("2d"), W = cv.width, H = cv.height;
    g.fillStyle = "#0F2A44"; g.fillRect(0, 0, W, H);
    g.strokeStyle = "#24476B"; g.lineWidth = 1;
    for (let k = 1; k < 10; k++) { g.beginPath(); g.moveTo((k * W) / 10, 0); g.lineTo((k * W) / 10, H); g.stroke(); }
    for (let k = 1; k < 8; k++) { g.beginPath(); g.moveTo(0, (k * H) / 8); g.lineTo(W, (k * H) / 8); g.stroke(); }
    const sc = this.scope, c = sc.last;
    const colors = ["#FFD54F", "#00BFA6"];
    g.font = "18px sans-serif";
    g.fillStyle = colors[0]; g.fillText(`CH1 ${fmtEng(sc.vdiv[0], "V/div")} ${sc.coupling[0]}`, 12, 26);
    g.fillStyle = colors[1]; g.fillText(`CH2 ${fmtEng(sc.vdiv[1], "V/div")} ${sc.coupling[1]}`, 230, 26);
    g.fillStyle = "#CFE3F7"; g.fillText(fmtEng(sc.tdiv, "s/div"), W - 140, 26);
    if (!c) { this.measBox.textContent = ""; this.drawCursors(g, W, H, null, 0, 0, 0); return; }
    const n = c.ch1.length, dt = 1 / c.sample_rate;
    const start = c.trigger_index >= 0 ? Math.max(0, c.trigger_index - Math.floor((n * sc.pre) / 100)) : 0;
    const shown = Math.min(n - start, Math.round((10 * sc.tdiv) / dt));
    const meas = [];
    for (const k of [0, 1]) {
      const raw = (k ? c.ch2 : c.ch1).slice(start, start + shown);
      const mean = raw.reduce((a, b) => a + b, 0) / raw.length;
      const data = sc.coupling[k] === "AC" ? raw.map((v) => v - mean) : raw;
      g.strokeStyle = colors[k]; g.lineWidth = 2; g.beginPath();
      data.forEach((v, i) => {
        const x = (i / Math.max(1, shown - 1)) * W;
        const y = H / 2 - ((v / sc.vdiv[k] + sc.pos[k]) * H) / 8;
        if (i) g.lineTo(x, y); else g.moveTo(x, y);
      });
      g.stroke();
      const vpp = Math.max(...raw) - Math.min(...raw);
      const rms = Math.sqrt(raw.reduce((a, b) => a + (b - mean) ** 2, 0) / raw.length);
      meas.push({ vpp, rms, mean, raw, f: frequency(raw, mean, vpp, dt) });
    }
    let phase = "";
    const f0 = meas[0].f;
    if (f0 > 0 && meas[1].vpp > 0) {
      const p1 = fundamentalPhase(meas[0].raw, meas[0].mean, f0, dt), p2 = fundamentalPhase(meas[1].raw, meas[1].mean, f0, dt);
      if (p1 !== null && p2 !== null) {
        let deg = ((p2 - p1) * 180) / Math.PI;
        while (deg <= -180) deg += 360; while (deg > 180) deg -= 360;
        phase = ` · ${t("phase")} ${fmtNum(deg, 1)}°`;
      }
    }
    this.measBox.textContent = `CH1 Vpp ${fmtNum(meas[0].vpp, 3)} V, Vrms ${fmtNum(meas[0].rms, 3)} V, ${t("freq")} ${fmtEng(meas[0].f, "Hz")} · ` +
      `CH2 Vpp ${fmtNum(meas[1].vpp, 3)} V, Vrms ${fmtNum(meas[1].rms, 3)} V${phase}`;
    this.drawCursors(g, W, H, c, start, shown, dt);
  }
}

// Rising crossings of the mean with hysteresis (10 % of Vpp, so noise near the mean does not count twice), at the
// interpolated sample position.
function crossings(data, mean, vpp) {
  const band = 0.1 * vpp, out = [];
  let armed = data[0] <= mean;
  for (let i = 1; i < data.length; i++) {
    if (data[i] < mean - band) armed = true;
    if (armed && data[i - 1] < mean && data[i] >= mean) {
      out.push(i - 1 + (mean - data[i - 1]) / (data[i] - data[i - 1]));
      armed = false;
    }
  }
  return out;
}

function frequency(data, mean, vpp, dt) {
  const c = crossings(data, mean, vpp);
  if (c.length < 2) return NaN;
  return (c.length - 1) / ((c[c.length - 1] - c[0]) * dt);
}

// Phase (rad) of the component at f0, over a whole number of periods: insensitive to noise and to harmonics.
function fundamentalPhase(data, mean, f0, dt) {
  const perPeriod = 1 / (f0 * dt), periods = Math.floor(data.length / perPeriod);
  if (periods < 1) return null;
  const n = Math.round(periods * perPeriod);
  let c = 0, s = 0;
  for (let i = 0; i < n; i++) {
    const w = 2 * Math.PI * f0 * i * dt, x = data[i] - mean;
    c += x * Math.cos(w); s += x * Math.sin(w);
  }
  return Math.atan2(-s, c);
}
