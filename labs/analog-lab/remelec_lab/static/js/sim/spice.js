// Stage 3 of the validator (electrical) and the engine of the simulator mode: port of remelec/validator/spice.py.
// The deck is written from the structured netlist only. Ground is node 0. Each element gets a 0 V sense source on its
// first pin (and on the base of a transistor, and on an op amp output); every node has 1 GOhm to ground.
//
// ngspice runs in the browser (WebAssembly, engine.js). One analysis per run: the operating points that Python makes
// with "alter" are separate runs here, with the source's DC value written into the deck.
import { Issue, pyG } from "./report.js";

export const VA_V = 11.8;
export const CH_INPUT_OHM = 1.11e6;
export const AFG_SERIES_OHM = 49.9;
export const PSU_OFF_OHM = 59.9e3;
export const PSU_RAIL_V = 15.0, PSU_P_MAX_W = 1.2;
export const AFG_I_MAX = 0.050, OPAMP_I_MAX = 0.010, VA_I_MAX = 0.150;
export const AMM_SHUNT = { high: 0.1, low: 10.1 };
export const RANGE_V = { high: 12.5, low: 1.25 };

export class SimulationFailed extends Error {}

export const node = (net) => (net === "GND" ? "0" : "n_" + net.toLowerCase());

const SENSED = { resistor: null, potentiometer: ["1"], capacitor: null, inductor: null, diode: ["A"], led: ["A"], zener: ["A"],
  bjt: ["C", "B"], opamp: ["OUT"] };

export function build(netlist, library) {
  const c = { lines: [], nodes: {}, senses: {}, elements: [], fixed: {}, afg: null, psu: null };
  for (const net of netlist.nets) {
    c.nodes[net.id] = node(net.id);
    for (const f of net.fixed) c.fixed[f] = node(net.id);
  }
  const L = c.lines;
  if ("VA+" in c.fixed) L.push(`Vvap ${c.fixed["VA+"]} 0 DC ${VA_V}`);
  if ("VA-" in c.fixed) L.push(`Vvan ${c.fixed["VA-"]} 0 DC ${-VA_V}`);
  const src = netlist.sources;
  if ("PSU" in c.fixed) {
    if (src.psu.enabled) { c.psu = src.psu; L.push(`Vpsu ${c.fixed.PSU} 0 DC ${src.psu.voltage}`); }
    else L.push(`Rpsuoff ${c.fixed.PSU} 0 ${PSU_OFF_OHM}`);
    L.push(`Cpsu ${c.fixed.PSU} 0 1u`);
  }
  if ("AFG" in c.fixed) {
    const a = src.afg;
    if (a.enabled) {
      c.afg = a;
      const off = a.offset_v, amp = a.amplitude_vpp / 2, f = a.frequency_hz, T = 1 / f;
      let wave;
      if (a.waveform === "sine") wave = `SIN(${off} ${amp} ${f})`;
      else if (a.waveform === "square") wave = `PULSE(${off - amp} ${off + amp} 0 ${pyG(T / 1000, 4)} ${pyG(T / 1000, 4)} ${pyG(T / 2, 6)} ${pyG(T, 6)})`;
      else wave = `PULSE(${off - amp} ${off + amp} 0 ${pyG(T / 2, 6)} ${pyG(T / 2, 6)} ${pyG(T / 1000, 4)} ${pyG(T, 6)})`;
      L.push(`Vafg afgi 0 DC ${off} ${wave}`);
    } else {
      L.push("Vafg afgi 0 DC 0");
    }
    L.push(`Rafg afgi ${c.fixed.AFG} ${AFG_SERIES_OHM}`);
  }
  for (const ch of ["CH1", "CH2"]) if (ch in c.fixed) L.push(`R${ch.toLowerCase()} ${c.fixed[ch]} 0 ${CH_INPUT_OHM}`);
  if ("A+" in c.fixed && "A-" in c.fixed) L.push(`Ramm ${c.fixed["A+"]} ${c.fixed["A-"]} ${AMM_SHUNT.high}`);
  else if ("A+" in c.fixed || "A-" in c.fixed) L.push(`Ramm1 ${c.fixed["A+"] || c.fixed["A-"]} 0 1G`);

  for (const el of netlist.elements) {
    const lib = library[el.component];
    const ref = el.ref.replace(/[^A-Za-z0-9]/g, "").toLowerCase();
    const pinNode = {};
    for (const [pin, net] of Object.entries(el.pins)) pinNode[pin] = net ? c.nodes[net] : `nc_${ref}_${Object.keys(pinNode).length}`;
    const t = lib.type;
    const sensed = SENSED[t] || [lib.pins[0]];
    const inner = { ...pinNode };
    sensed.forEach((pin, k) => {
      const name = `vs_${ref}_${k}`;
      inner[pin] = `s_${ref}_${k}`;
      L.push(`${name} ${pinNode[pin]} ${inner[pin]} DC 0`);
      c.senses[`${el.ref}\u0000${pin}`] = name;
    });
    const p = (x) => inner[x];
    if (t === "resistor") L.push(`R_${ref} ${p(lib.pins[0])} ${p(lib.pins[1])} ${lib.value}`);
    else if (t === "potentiometer") { L.push(`R_${ref}a ${p("1")} ${p("W")} ${lib.value / 2}`); L.push(`R_${ref}b ${p("W")} ${p("2")} ${lib.value / 2}`); }
    else if (t === "capacitor") L.push(`C_${ref} ${p(lib.pins[0])} ${p(lib.pins[1])} ${lib.value}`);
    else if (t === "inductor") L.push(`L_${ref} ${p(lib.pins[0])} ${p(lib.pins[1])} ${lib.value}`);
    else if (["diode", "led", "zener"].includes(t)) L.push(`D_${ref} ${p("A")} ${p("K")} ${lib.spice.model}`);
    else if (t === "bjt") L.push(`Q_${ref} ${p("C")} ${p("B")} ${p("E")} ${lib.spice.model}`);
    else if (t === "opamp") L.push(`X_${ref} ${p("IN+")} ${p("IN-")} ${p("V+")} ${p("V-")} ${p("OUT")} OPAMP_GENERIC`);
    c.elements.push([el, lib, pinNode]);
  }
  const used = new Set(Object.values(c.nodes));
  if ("AFG" in c.fixed) used.add("afgi");
  for (const [, , pn] of c.elements) for (const n of Object.values(pn)) used.add(n);
  for (const line of L) if (line.startsWith("vs_")) used.add(line.split(" ")[2]);
  used.delete("0");
  [...used].sort().forEach((n, i) => L.push(`Rgmin${i} ${n} 0 1G`));
  return c;
}

let runCounter = 0;

// ops: list of {source: dc value} (one operating point each); tran: [step, stop] or null.
// runner(decks) -> [{ vectors: {name: number[]} } | { error }], in order.
export async function run(c, ops, tran, { runner, modelLib }) {
  const opList = ops && ops.length ? ops : [{}];
  const decks = [], markers = [];
  const deckFor = (alter, analysis) => {
    const k = ++runCounter;
    const mark = `vmark${k}`;
    markers.push(`i(${mark})`);
    const lines = c.lines.map((line) => {
      const name = line.split(" ")[0].toLowerCase();
      return name in alter ? line.replace(/ DC \S+.*$/, ` DC ${alter[name]}`) : line;
    });
    return ["* REMELEC validator deck", modelLib, ...lines, `${mark} mark${k} 0 DC 0`, `Rmark${k} mark${k} 0 1`, analysis, ".end"].join("\n");
  };
  for (const alter of opList) decks.push(deckFor(alter, ".op"));
  if (tran) decks.push(deckFor({}, `.tran ${pyG(tran[0], 6)} ${pyG(tran[1], 6)} 0 ${pyG(tran[0], 6)}`));
  const outs = await runner(decks);
  const result = { ops: [], tran: null, time: null };
  outs.forEach((out, k) => {
    if (out.error || !out.vectors || !(markers[k] in out.vectors)) throw new SimulationFailed(out.error || "analysis failed");
  });
  for (let k = 0; k < opList.length; k++) {
    const values = {};
    for (const [name, vals] of Object.entries(outs[k].vectors)) values[name] = vals[0];
    result.ops.push(values);
  }
  if (tran) {
    const v = outs[opList.length].vectors;
    if (!v.time || !v.time.length) throw new SimulationFailed("transient empty");
    result.time = Array.from(v.time);
    result.tran = {};
    for (const [name, vals] of Object.entries(v)) if (name !== "time") result.tran[name] = Array.from(vals);
  }
  return result;
}

function series(result, vec) {
  const vals = result.ops.filter((op) => vec in op).map((op) => op[vec]);
  if (result.tran && vec in result.tran) vals.push(...result.tran[vec]);
  return vals.length ? vals : [0.0];
}

const max = (a) => a.reduce((m, x) => (x > m ? x : m), -Infinity);
const min = (a) => a.reduce((m, x) => (x < m ? x : m), Infinity);

// Stage 3. Returns { issues, dc: {net id: V}, result }.
export async function analyse(netlist, library, engine) {
  const reactive = netlist.elements.some((e) => ["capacitor", "inductor"].includes(library[e.component].type));
  const c = build(netlist, library);
  let ops = [{}];
  if (c.afg) {
    const off = c.afg.offset_v, amp = c.afg.amplitude_vpp / 2;
    ops = [{ vafg: off + amp }, { vafg: off - amp }];
  }
  let tran = null;
  if (c.afg && reactive) { const T = 1 / c.afg.frequency_hz; tran = [T / 200, 3 * T]; }
  const result = await run(c, ops, tran, engine);
  const v = (n) => (n !== "0" ? series(result, `v(${n})`) : [0.0]);
  const i = (s) => series(result, `i(${s})`);
  const sense = (ref, pin) => c.senses[`${ref}\u0000${pin}`];
  const issues = [];
  const pair = (a, b) => { const va = v(a), vb = v(b), n = Math.min(va.length, vb.length); return Array.from({ length: n }, (_, k) => va[k] - vb[k]); };
  const nops = result.ops.length;

  for (const [el, lib, pn] of c.elements) {
    const ref = el.ref, t = lib.type, r = lib.ratings || {}, label = lib.label, where = { parts: [ref] };
    if (t === "resistor" || t === "potentiometer") {
      let p;
      if (t === "resistor") {
        const vab = pair(pn[lib.pins[0]], pn[lib.pins[1]]), ia = i(sense(ref, lib.pins[0]));
        const n = Math.min(vab.length, ia.length);
        p = Array.from({ length: n }, (_, k) => Math.abs(vab[k] * ia[k]));
      } else {
        p = [...pair(pn["1"], pn.W).map((x) => (x * x) / (lib.value / 2)), ...pair(pn.W, pn["2"]).map((x) => (x * x) / (lib.value / 2))];
      }
      const head = p.slice(0, nops), tail = p.slice(nops);
      const pw = !tran ? max(p) : Math.max(head.length ? max(head) : 0, tail.reduce((s, x) => s + x, 0) / Math.max(1, p.length - nops));
      if (pw > r.power_w) issues.push(new Issue("ELEC_POWER", "error", { part: label, ref, power_w: pw, rating_w: r.power_w }, where, { power_w: pw }));
      else if (pw > 0.7 * r.power_w) issues.push(new Issue("ELEC_POWER", "warning", { part: label, ref, power_w: pw, rating_w: r.power_w }, where, { power_w: pw }));
    } else if (["diode", "led", "zener"].includes(t)) {
      const ia = max(i(sense(ref, "A")));
      if (ia > r.current_a) {
        issues.push(new Issue("ELEC_DIODE_CURRENT", "error", { part: label, ref, current_ma: ia * 1e3, rating_ma: r.current_a * 1e3 }, where, { current_ma: ia * 1e3 }));
      }
      const vr = max(pair(pn.K, pn.A));
      if (t !== "zener" && vr > r.reverse_voltage_v) {
        issues.push(new Issue("ELEC_REVERSE_VOLTAGE", "error", { part: label, ref, voltage_v: vr, rating_v: r.reverse_voltage_v }, where, { voltage_v: vr }));
      }
    } else if (t === "capacitor") {
      const vc = pair(pn[lib.pins[0]], pn[lib.pins[1]]);
      const peak = max(vc.map(Math.abs));
      if (peak > r.voltage_v) issues.push(new Issue("ELEC_CAP_VOLTAGE", "error", { part: label, ref, voltage_v: peak, rating_v: r.voltage_v }, where));
      if (lib.polarized && min(vc) < -0.5) issues.push(new Issue("ELEC_CAP_POLARITY", "error", { ref, voltage_v: min(vc) }, where));
    } else if (t === "bjt") {
      const sign = lib.polarity === "npn" ? 1 : -1;
      const ic = i(sense(ref, "C")), ib = i(sense(ref, "B")), vce = pair(pn.C, pn.E), vbe = pair(pn.B, pn.E);
      const n = Math.min(ic.length, vce.length, ib.length, vbe.length);
      const power = max(Array.from({ length: n }, (_, k) => Math.abs(ic[k] * vce[k]) + Math.abs(ib[k] * vbe[k])));
      for (const [what, value, rating, unit] of [["Ic", max(ic.map((x) => sign * x)), r.current_a, "A"],
        ["V_CE", max(vce.map((x) => sign * x)), r.vce_v, "V"], ["P", power, r.power_w, "W"]]) {
        if (value > rating) {
          issues.push(new Issue("ELEC_BJT_LIMIT", "error", { part: label, ref, what, value: `${pyG(value, 3)} ${unit}`, rating: `${pyG(rating, 6)} ${unit}` }, where));
        }
      }
    } else if (t === "opamp") {
      const io = max(i(sense(ref, "OUT")).map(Math.abs));
      const limit = r.output_current_a;
      if (io > limit) {
        issues.push(new Issue("ELEC_OPAMP_LOAD", "error", { part: label, ref, current_ma: io * 1e3, limit_ma: limit * 1e3 }, { parts: [ref], pins: [`${ref}.OUT`] }));
      }
    }
  }
  for (const va of ["vvap", "vvan"]) {
    if (`i(${va})` in result.ops[0]) {
      const total = max(i(va).map(Math.abs));
      if (total > VA_I_MAX) issues.push(new Issue("ELEC_VA_BUDGET", "error", { current_ma: total * 1e3, limit_ma: VA_I_MAX * 1e3 }, { header: ["H.VA+", "H.VA-"] }));
    }
  }
  if ("AFG" in c.fixed && c.afg) {
    const ia = max(pair("afgi", c.fixed.AFG).map(Math.abs)) / AFG_SERIES_OHM;
    if (ia > AFG_I_MAX) issues.push(new Issue("ELEC_AFG_LOAD", "error", { current_ma: ia * 1e3, limit_ma: AFG_I_MAX * 1e3 }, { instruments: ["afg"], header: ["H.AFG"] }));
  }
  if (c.psu) {
    const ip = max(i("vpsu").map((x) => -x));
    const ilim = c.psu.current_limit_ma / 1e3, vset = c.psu.voltage;
    if ((PSU_RAIL_V - vset) * Math.min(ip, ilim) > PSU_P_MAX_W) {
      issues.push(new Issue("ELEC_PSU_TRIP", "error", { current_ma: Math.min(ip, ilim) * 1e3, voltage_v: vset }, { instruments: ["psu"], header: ["H.PSU"] }));
    } else if (ip > ilim) {
      issues.push(new Issue("ELEC_PSU_LIMIT", "warning", { limit_ma: ilim * 1e3, voltage_v: vset }, { instruments: ["psu"], header: ["H.PSU"] }));
    }
  }
  if ("A+" in c.fixed && "A-" in c.fixed) {
    const iamm = max(pair(c.fixed["A+"], c.fixed["A-"]).map(Math.abs)) / AMM_SHUNT.high;
    if (iamm > 0.010) issues.push(new Issue("ELEC_AMM_RANGE", "info", { current_ma: iamm * 1e3 }, { instruments: ["ammeter"] }));
  }
  const ranges = netlist.ranges || {};
  for (const ch of ["CH1", "CH2"]) {
    if (!(ch in c.fixed)) continue;
    const rng = ranges[ch.toLowerCase()] || "high";
    const peak = max(v(c.fixed[ch]).map(Math.abs));
    if (peak > RANGE_V[rng]) {
      issues.push(new Issue("ELEC_RANGE_CLIP", "warning", { channel: ch.slice(-1), voltage_v: peak, range_v: RANGE_V[rng] },
        { instruments: [ch.toLowerCase()], header: [`H.${ch}`] }));
    }
  }
  const dc = {};
  for (const [nid, n] of Object.entries(c.nodes)) dc[nid] = n !== "0" ? (result.ops[0][`v(${n})`] ?? 0.0) : 0.0;
  return { issues, dc, result };
}

export function simFailedIssue(policy) {
  return new Issue("ELEC_SIM_FAILED", policy === "warn" ? "warning" : "error");
}
