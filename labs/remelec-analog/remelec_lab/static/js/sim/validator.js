// The validator in the browser: stages 1-3 (breadboard, topology, electrical). Port of remelec/validator/__init__.py.
// Stage 4 (mapping onto a station) stays on the server, which also validates again, from scratch, before anything
// reaches a real station: what the browser decides only ever concerns the simulator and the student's feedback.
import { derive } from "../derive.js";
import { Issue, build } from "./report.js";
import { stage1, stage2 } from "./rules.js";
import * as spice from "./spice.js";

const HOLE = /^([a-j]([1-9]|[12][0-9]|30)|r[ab]([1-9]|[12][0-9]|30)|H\.(GND[1-4]|PSU|VA\+|VA-|AFG|CH1|CH2|A\+|A-))$/;

// The structural part of the breadboard schema that the rules rely on (the server checks the full JSON Schema).
function schemaError(bb) {
  if (!bb || bb.schema !== "remelec.breadboard/1" || bb.board !== "remelec-bb30") return "schema or board";
  if (!Array.isArray(bb.parts) || !Array.isArray(bb.wires) || !bb.sources) return "parts, wires and sources are required";
  for (const p of bb.parts) {
    if (typeof p.ref !== "string" || typeof p.component !== "string" || !p.legs || typeof p.legs !== "object") return "part";
    for (const h of Object.values(p.legs)) if (typeof h !== "string" || !HOLE.test(h) || h.startsWith("H.")) return `hole ${h}`;
  }
  for (const w of bb.wires) if (!HOLE.test(w.from || "") || !HOLE.test(w.to || "")) return "wire end";
  const { psu, afg } = bb.sources;
  if (!psu || !afg || typeof psu.enabled !== "boolean" || typeof afg.enabled !== "boolean") return "sources";
  if (psu.enabled && !(psu.voltage >= 0 && psu.voltage <= 12 && psu.current_limit_ma >= 1 && psu.current_limit_ma <= 150)) return "psu";
  if (afg.enabled && !(["sine", "square", "triangle"].includes(afg.waveform) && afg.frequency_hz >= 0.1 && afg.frequency_hz <= 100000
    && afg.amplitude_vpp >= 0 && afg.amplitude_vpp <= 10 && Math.abs(afg.offset_v) <= 5)) return "afg";
  return null;
}

async function sha256(text) {
  const data = new TextEncoder().encode(text);
  const buf = await globalThis.crypto.subtle.digest("SHA-256", data);
  return "sha256:" + [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const canonical = (x) => (Array.isArray(x) ? `[${x.map(canonical).join(",")}]`
  : x && typeof x === "object" ? `{${Object.keys(x).sort().map((k) => `${JSON.stringify(k)}:${canonical(x[k])}`).join(",")}}`
    : JSON.stringify(x));

export function fullNetlist(bb) {
  const nl = derive(bb);
  return { schema: "remelec.netlist/1", nets: nl.nets, elements: nl.elements, sources: bb.sources, ...(bb.ranges ? { ranges: bb.ranges } : {}) };
}

// ctx: { library, catalog, version, engine: {runner, modelLib}, palette: Set|null, limits, onSimulationFailure, lang }
export async function validate(bb, mode, ctx) {
  const opts = { catalog: ctx.catalog, version: ctx.version, lang: ctx.lang };
  const err = schemaError(bb);
  if (err) return { report: build([new Issue("BB_SCHEMA", "error", { detail: err })], null, mode, undefined, opts), netlist: null };
  const netlist = fullNetlist(bb);
  const hash = await sha256(canonical(netlist));
  let issues = stage1(bb, netlist, ctx.library, ctx.palette, ctx.limits);
  const hasError = () => issues.some((i) => i.severity === "error");
  if (!hasError()) issues = issues.concat(stage2(netlist, ctx.library));
  let dc = null;
  if (!hasError() && netlist.elements.length) {
    try {
      const out = await spice.analyse(netlist, ctx.library, ctx.engine);
      issues = issues.concat(out.issues);
      dc = out.dc;
    } catch (e) {
      if (!(e instanceof spice.SimulationFailed)) throw e;
      issues.push(spice.simFailedIssue(ctx.onSimulationFailure));
    }
  }
  const nets = netlist.nets.map((n) => ({ id: n.id, ...(dc && n.id in dc ? { dc_v: Math.round(dc[n.id] * 1e6) / 1e6 } : {}) }));
  return { report: build(issues, hash, mode, nets, opts), netlist, dc };
}
