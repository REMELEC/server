// Stages 1 (breadboard) and 2 (topology) of the validator: port of remelec/validator/rules.py.
// tests/test_validator_js.py checks that both give the same issues.
import { Issue, pyG } from "./report.js";

const SOURCES = ["PSU", "AFG", "VA+", "VA-"];
const LABEL = { PSU: "PSU", AFG: "AFG", "VA+": "+12 V", "VA-": "−12 V", GND: "GND" };
const HEADER = { PSU: "H.PSU", AFG: "H.AFG", "VA+": "H.VA+", "VA-": "H.VA-", CH1: "H.CH1", CH2: "H.CH2", "A+": "H.A+", "A-": "H.A-" };
const INSTR = { PSU: "psu", AFG: "afg", CH1: "ch1", CH2: "ch2", "A+": "ammeter", "A-": "ammeter" };

const push = (map, key, value) => { if (!map.has(key)) map.set(key, []); map.get(key).push(value); };
const sortedStr = (a) => [...a].sort();
const pyList = (a) => `[${a.map((x) => `'${x}'`).join(", ")}]`;      // Python's repr of a list of str

export function stage1(breadboard, netlist, library, palette, practiceLimits) {
  const issues = [];
  const used = new Map();
  for (const p of breadboard.parts) for (const [pin, hole] of Object.entries(p.legs)) push(used, hole, `${p.ref}.${pin}`);
  breadboard.wires.forEach((w, i) => {
    for (const end of [w.from, w.to]) if (!end.startsWith("H.")) push(used, end, `wire ${i + 1}`);
  });
  for (const hole of sortedStr(used.keys())) {
    const things = used.get(hole);
    if (things.length > 1) {
      issues.push(new Issue("BB_HOLE_CONFLICT", "error", { hole, what: things },
        { parts: things.filter((t) => !t.startsWith("wire")).map((t) => t.split(".")[0]) }));
    }
  }
  const refs = new Set();
  for (const p of breadboard.parts) {
    const lib = library[p.component];
    if (refs.has(p.ref)) issues.push(new Issue("BB_SCHEMA", "error", { detail: `reference ${p.ref} twice` }, { parts: [p.ref] }));
    refs.add(p.ref);
    if (!lib || (palette && !palette.has(p.component))) {
      issues.push(new Issue("BB_PART_UNKNOWN", "error", { ref: p.ref, part: lib ? lib.label : p.component }, { parts: [p.ref] }));
      continue;
    }
    const legs = sortedStr(lib.breadboard.legs.filter(Boolean));
    const have = sortedStr(Object.keys(p.legs));
    if (legs.join("|") !== have.join("|")) {
      issues.push(new Issue("BB_SCHEMA", "error", { detail: `${p.ref}: legs ${pyList(have)} != ${pyList(legs)}` }, { parts: [p.ref] }));
    }
  }
  const labels = {};
  for (const p of breadboard.parts) labels[p.ref] = library[p.component]?.label ?? p.component;
  for (const el of netlist.elements) {
    const nets = Object.values(el.pins).filter(Boolean);
    if (nets.length >= 2 && new Set(nets).size === 1 && Object.keys(el.pins).length === 2) {
      issues.push(new Issue("BB_PART_SHORTED", "warning", { ref: el.ref, part: labels[el.ref] }, { parts: [el.ref], nets: nets.slice(0, 1) }));
    }
    for (const [pin, net] of Object.entries(el.pins)) {
      if (net === null) {
        issues.push(new Issue("PIN_UNCONNECTED", "warning", { ref: el.ref, part: labels[el.ref], pin },
          { parts: [el.ref], pins: [`${el.ref}.${pin}`] }));
      }
    }
  }
  const lim = practiceLimits || {};
  const { psu, afg } = breadboard.sources;
  const checks = [];
  if (psu.enabled) checks.push(["PSU", psu.voltage, lim.psu_voltage_max, "V"], ["PSU", psu.current_limit_ma, lim.psu_current_max_ma, "mA"]);
  if (afg.enabled) {
    checks.push(["AFG", afg.amplitude_vpp, lim.afg_amplitude_max_vpp, "Vpp"], ["AFG", Math.abs(afg.offset_v), lim.afg_offset_max_v, "V"],
      ["AFG", afg.frequency_hz, lim.afg_frequency_max_hz, "Hz"]);
  }
  for (const [what, value, limit, unit] of checks) {
    if (limit !== undefined && limit !== null && value > limit) {
      issues.push(new Issue("STRUCT_PRACTICE_LIMIT", "error", { what, limit: `${pyG(limit, 6)} ${unit}` }, { instruments: [INSTR[what]] }, { value, limit }));
    }
  }
  return issues;
}

export function stage2(netlist, library) {
  const issues = [];
  const nets = new Map(netlist.nets.map((n) => [n.id, n]));
  const pinsOn = new Map();
  for (const el of netlist.elements) for (const [pin, net] of Object.entries(el.pins)) if (net) push(pinsOn, net, [el.ref, pin, el.component]);
  const on = (n) => pinsOn.get(n) || [];
  const ctype = (c) => library[c]?.type;
  const label = (c) => library[c]?.label ?? c;
  const where = (netId, fixed = [], refs = [], pins = []) => ({
    nets: [netId], header: fixed.filter((f) => f in HEADER).map((f) => HEADER[f]),
    instruments: fixed.filter((f) => f in INSTR).map((f) => INSTR[f]), parts: [...refs], pins: [...pins],
  });

  for (const [nid, net] of nets) {
    const srcs = net.fixed.filter((f) => SOURCES.includes(f));
    if (srcs.includes("PSU") && srcs.includes("AFG")) issues.push(new Issue("SRC_TOGETHER", "error", { net: nid }, where(nid, ["PSU", "AFG"])));
    const isPsuAfg = srcs.length === 2 && srcs.includes("PSU") && srcs.includes("AFG");
    if (srcs.length >= 2 && !(new Set(srcs).size === 2 && isPsuAfg)) {
      issues.push(new Issue("SUPPLIES_TOGETHER", "error", { sources: srcs.map((s) => LABEL[s]), net: nid }, where(nid, srcs)));
    }
    if (net.fixed.includes("GND")) for (const s of srcs) issues.push(new Issue("SRC_SHORT_GND", "error", { source: LABEL[s], net: nid }, where(nid, [s, "GND"])));
    const outs = on(nid).filter(([, p, c]) => ctype(c) === "opamp" && p === "OUT");
    for (const s of srcs) {
      for (const [r, , c] of outs) {
        issues.push(new Issue("SRC_ON_OPAMP_OUTPUT", "error", { source: LABEL[s], ref: r, part: label(c), net: nid }, where(nid, [s], [r], [`${r}.OUT`])));
      }
    }
    if (outs.length >= 2) {
      issues.push(new Issue("OPAMP_OUTPUTS_TOGETHER", "error", { refs: outs.map(([r]) => r), net: nid },
        where(nid, [], outs.map(([r]) => r), outs.map(([r]) => `${r}.OUT`))));
    }
    for (const [va, own] of [["VA+", "V+"], ["VA-", "V-"]]) {
      if (!net.fixed.includes(va)) continue;
      const others = on(nid).filter(([, p, c]) => !(ctype(c) === "opamp" && p === own));
      const extra = net.fixed.filter((f) => f !== va && f !== "GND" && !SOURCES.includes(f));
      for (const [r, p] of others) issues.push(new Issue("VA_MISUSE", "error", { net: nid, ref: r }, where(nid, [va], [r], [`${r}.${p}`])));
      for (const f of extra) issues.push(new Issue("VA_MISUSE", "error", { net: nid, ref: f }, where(nid, [va, f])));
    }
  }
  for (const el of netlist.elements) {
    if (ctype(el.component) !== "opamp") continue;
    for (const [pin, va] of [["V+", "VA+"], ["V-", "VA-"]]) {
      const net = el.pins[pin];
      if (!net || !nets.get(net).fixed.includes(va)) {
        issues.push(new Issue("OPAMP_SUPPLY", "error", { ref: el.ref, part: label(el.component) },
          { parts: [el.ref], pins: [`${el.ref}.V+`, `${el.ref}.V-`], header: ["H.VA+", "H.VA-"] }));
        break;
      }
    }
  }
  const amm = {};
  for (const [nid, n] of nets) for (const f of n.fixed) if (f === "A+" || f === "A-") amm[f] = nid;
  const ammKeys = Object.keys(amm);
  if (ammKeys.length === 1) {
    const present = ammKeys[0];
    issues.push(new Issue("AMM_OPEN", "info", { present, missing: present === "A+" ? "A-" : "A+" }, { instruments: ["ammeter"], header: [HEADER[present]] }));
  } else if (ammKeys.length === 2) {
    const a = amm["A+"], b = amm["A-"];
    if (a === b) {
      issues.push(new Issue("AMM_SAME_NET", "warning", { net: a }, where(a, ["A+", "A-"])));
    } else {
      const kind = (n) => {
        const s = nets.get(n).fixed.filter((f) => SOURCES.includes(f));
        return s.length ? s : (nets.get(n).fixed.includes("GND") ? ["GND"] : []);
      };
      const ka = kind(a), kb = kind(b);
      if (ka.length && kb.length && (ka.some((x) => SOURCES.includes(x)) || kb.some((x) => SOURCES.includes(x)))) {
        issues.push(new Issue("AMM_ACROSS_SOURCE", "error", { source: LABEL[ka[0]], other: LABEL[kb[0]] },
          { nets: [a, b], instruments: ["ammeter"], header: ["H.A+", "H.A-"] }));
      }
    }
  }
  // floating groups: nodes joined through parts (and the ammeter) with no ground or source among them
  const parent = new Map([...nets.keys()].map((n) => [n, n]));
  const find = (x) => { while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); } return x; };
  for (const el of netlist.elements) {
    const ns = Object.values(el.pins).filter(Boolean);
    for (const n of ns.slice(1)) parent.set(find(n), find(ns[0]));
  }
  if (ammKeys.length === 2) parent.set(find(amm["A+"]), find(amm["A-"]));
  const groups = new Map();
  for (const n of nets.keys()) push(groups, find(n), n);
  for (const members of groups.values()) {
    const anchored = members.some((n) => nets.get(n).fixed.includes("GND") || nets.get(n).fixed.some((f) => SOURCES.includes(f)));
    if (!anchored && members.some((n) => on(n).length)) for (const n of members) issues.push(new Issue("NET_FLOATING", "warning", { net: n }, { nets: [n] }));
  }
  for (const [nid, net] of nets) {
    if (on(nid).length + net.fixed.length === 1) {
      issues.push(new Issue("NET_SINGLE", "info", { net: nid }, { nets: [nid], header: net.fixed.filter((f) => f in HEADER).map((f) => HEADER[f]) }));
    }
  }
  return issues;
}
