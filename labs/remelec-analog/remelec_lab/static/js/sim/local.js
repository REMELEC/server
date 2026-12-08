// The laboratory API answered in the browser (simulator mode): same paths and answers as the server's
// (remelec_lab/api.py + backends.SimBackend), so the page and the instruments do not know where they run.
// Anything else (session, guide, templates, events) goes to the server. What the student does is sent to the
// server's experiment log in batches (POST /log), not one request per action.
import * as simulator from "./simulator.js";
import { SimulationFailed } from "./spice.js";
import { fullNetlist, validate } from "./validator.js";

const APPLIED_KEY = "remelec-applied";
const SCOPE_MAX_SAMPLES = 8192;
const LOG_FLUSH_MS = 30000, LOG_MAX = 20;

const ok = (data) => ({ success: true, status: 200, ...data });
const fail = (status, code, message, extra = {}) => ({ success: false, status, error: { code, message, ...extra } });
const rng = (doc, ch) => doc?.ranges?.[ch] || "high";

export class Checker {
  // ctx: { library, catalog, version, engine, palette: Set|null, limits, onSimulationFailure }
  constructor(ctx, getLang) { this.ctx = ctx; this.getLang = getLang; }

  async check(doc, mode) {
    const t0 = performance.now();
    const out = await validate(doc, mode, { ...this.ctx, lang: this.getLang() });
    return { ...out, ms: Math.round(performance.now() - t0) };
  }
}

export class LocalApi {
  constructor(serverApi, checker, simMessages) {
    this.server = serverApi;
    this.checker = checker;
    this.msg = simMessages;                 // () => {simulation_failed, not_applied} in the page's language
    this.applied = null; this.netlist = null; this.ammRange = "high";
    this.logQueue = [];
    try {
      const saved = JSON.parse(sessionStorage.getItem(APPLIED_KEY));
      if (saved?.schema === "remelec.breadboard/1") { this.applied = saved; this.netlist = fullNetlist(saved); }
    } catch (e) { /* nothing saved */ }
    setInterval(() => this.flush(), LOG_FLUSH_MS);
    addEventListener("pagehide", () => this.flush(true));
  }

  get csrf() { return this.server.csrf; }
  set csrf(v) { this.server.csrf = v; }
  get lang() { return this.server.lang; }
  set lang(v) { this.server.lang = v; }

  get(path) { return this.server.get(path); }

  async post(path, body = {}) {
    const p = path.split("?")[0];
    try {
      if (p === "/circuit/check") return await this.check(body);
      if (p === "/measure/voltage") return await this.measure("measure_voltage", () => {
        if (![1, 2].includes(body.channel)) throw new BadRequest("channel must be 1 or 2");
        return simulator.measureVoltage(this.netlist, this.library, body.channel, rng(this.netlist, `ch${body.channel}`), this.engine);
      }, { channel: body.channel, voltage: 0.0, range: "high", overload: false });
      if (p === "/measure/current") return await this.measure("measure_current", async () => {
        const mode = body.range || "auto";
        if (!["auto", "low", "high"].includes(mode)) throw new BadRequest("range must be auto, low or high");
        const out = await simulator.measureCurrent(this.netlist, this.library, mode, this.ammRange, this.engine);
        this.ammRange = out.range;
        return out;
      }, { current_ma: 0.0, range: "high", overload: false });
      if (p === "/psu/reading") return await this.measure("psu_reading", () => simulator.psuReading(this.netlist, this.library, this.engine),
        { voltage: 0.0, current_ma: 0.0, limited: false, on: false });
      if (p === "/scope/capture") return await this.scope(body);
    } catch (e) {
      if (e instanceof BadRequest) return fail(400, "bad_request", e.message);
      throw e;
    }
    return this.server.post(path, body);
  }

  async put(path, body) {
    if (path.split("?")[0] !== "/circuit") return this.server.put(path, body);
    const out = await this.checker.check(body, "sim");
    const codes = out.report.issues.map((i) => i.code);
    if (out.report.verdict === "refused") {
      this.log({ kind: "apply", verdict: "refused", codes, ms: out.ms });
      return fail(422, "refused", "The circuit was refused", { report: out.report });
    }
    this.applied = JSON.parse(JSON.stringify(body));
    this.netlist = out.netlist;
    try { sessionStorage.setItem(APPLIED_KEY, JSON.stringify(this.applied)); } catch (e) { /* storage blocked */ }
    this.log({ kind: "apply", verdict: out.report.verdict, codes, ms: out.ms, breadboard: this.applied });
    return ok({ report: out.report, applied: this.applied, station: [] });
  }

  async del(path) {
    if (path.split("?")[0] !== "/circuit") return this.server.del(path);
    this.applied = null; this.netlist = null;
    try { sessionStorage.removeItem(APPLIED_KEY); } catch (e) { /* storage blocked */ }
    this.log({ kind: "clear" });
    return ok({ applied: null });
  }

  get library() { return this.checker.ctx.library; }
  get engine() { return this.checker.ctx.engine; }

  async check(doc) {
    const out = await this.checker.check(doc, "sim");
    return ok({ report: out.report, netlist: out.netlist, buses: null });
  }

  async measure(kind, fn, empty) {
    if (!this.netlist) return ok(empty);
    const t0 = performance.now();
    try {
      const out = await fn();
      const { ch1, ch2, ...result } = out;
      this.log({ kind, result, ms: Math.round(performance.now() - t0) });
      return ok(out);
    } catch (e) {
      if (e instanceof SimulationFailed) {
        this.log({ kind, error: "simulation_failed" });
        return fail(422, "simulation_failed", this.msg().simulation_failed);
      }
      throw e;
    }
  }

  async scope(b) {
    const p = {
      sample_rate: parseInt(b.sample_rate, 10), samples: parseInt(b.samples ?? 1000, 10), trigger_channel: parseInt(b.trigger_channel ?? 0, 10),
      trigger_level_v: parseFloat(b.trigger_level_v ?? 0), trigger_edge: b.trigger_edge || "rising", pretrigger: parseInt(b.pretrigger ?? 0, 10),
    };
    if (!(p.sample_rate >= 1 && p.sample_rate <= simulator.SCOPE_MAX_RATE && p.samples >= 2 && p.samples <= SCOPE_MAX_SAMPLES
      && [0, 1, 2].includes(p.trigger_channel) && ["rising", "falling"].includes(p.trigger_edge)
      && p.pretrigger >= 0 && p.pretrigger < p.samples && Math.abs(p.trigger_level_v) <= 12.5)) {
      return fail(400, "bad_request", "Capture settings out of range");
    }
    if (p.samples / p.sample_rate > 3.5) return fail(400, "bad_request", "A capture may last at most 3.5 s");
    const ranges = { ch1: rng(this.netlist, "ch1"), ch2: rng(this.netlist, "ch2") };
    return this.measure("scope_capture", () => simulator.scopeCapture(this.netlist, this.library, p, ranges, this.engine), {
      sample_rate: p.sample_rate, samples: p.samples, trigger_index: -1, range: [ranges.ch1, ranges.ch2],
      ch1: new Array(p.samples).fill(0), ch2: new Array(p.samples).fill(0), simulated: true });
  }

  log(ev) {
    this.logQueue.push({ ...ev, at: Date.now() });
    if (this.logQueue.length >= LOG_MAX) this.flush();
  }

  flush(leaving = false) {
    if (!this.logQueue.length) return;
    const events = this.logQueue.splice(0, 50);
    const url = `${this.server.base}/log?lang=${this.server.lang}`;
    // keepalive lets the last batch leave with the page
    fetch(url, { method: "POST", credentials: "same-origin", keepalive: leaving && JSON.stringify(events).length < 60000,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": this.server.csrf }, body: JSON.stringify({ events }) }).catch(() => {});
  }
}

class BadRequest extends Error {}
