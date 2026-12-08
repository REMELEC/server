// Breadboard -> netlist, the JavaScript port of remelec/derive.py (reference: T4.2 netlist_ref.py).
// Used in the browser for highlights and the node list; the server derives again and only trusts its own.
// tests/test_derive_js.py runs this file under Node on the T4.2 vectors.

export const FIXED = {
  "H.GND1": "GND", "H.GND2": "GND", "H.GND3": "GND", "H.GND4": "GND", "H.PSU": "PSU", "H.VA+": "VA+",
  "H.VA-": "VA-", "H.AFG": "AFG", "H.CH1": "CH1", "H.CH2": "CH2", "H.A+": "A+", "H.A-": "A-",
};

export function strip(endpoint) {
  if (endpoint in FIXED) { const n = FIXED[endpoint]; return ["fixed:" + n, [2, 0, n]]; }
  if (endpoint[0] === "r") { const rail = endpoint.slice(0, 2); return ["rail:" + rail, [1, 0, rail]]; }
  const row = endpoint[0], col = parseInt(endpoint.slice(1), 10);
  const half = "abcde".includes(row) ? "top" : "bottom";
  return [`col:${col}:${half}`, [0, col, half === "top" ? 0 : 1]];
}

function cmp(a, b) {
  for (let i = 0; i < a.length; i++) {
    if (a[i] < b[i]) return -1;
    if (a[i] > b[i]) return 1;
  }
  return 0;
}

function firstHole(node) {
  const [kind, ...rest] = node.split(":");
  if (kind === "col") return (rest[1] === "top" ? "a" : "f") + rest[0];
  if (kind === "rail") return rest[0] + "1";
  return null;
}

export function derive(bb) {
  const parent = new Map();
  const find = (x) => {
    if (!parent.has(x)) parent.set(x, x);
    while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); }
    return x;
  };
  const union = (a, b) => {
    const ra = find(a), rb = find(b);
    if (ra !== rb) { if (ra < rb) parent.set(rb, ra); else parent.set(ra, rb); }
  };
  const order = new Map();
  const node = (endpoint) => { const [n, key] = strip(endpoint); order.set(n, key); find(n); return n; };

  for (const w of bb.wires) union(node(w.from), node(w.to));
  const pinNode = new Map();
  for (const p of bb.parts) for (const [pin, hole] of Object.entries(p.legs)) pinNode.set(`${p.ref}\u0000${pin}`, node(hole));

  const groups = new Map();
  for (const n of order.keys()) { const r = find(n); if (!groups.has(r)) groups.set(r, []); groups.get(r).push(n); }
  const attach = new Map();
  for (const [k, n] of pinNode) { const r = find(n); if (!attach.has(r)) attach.set(r, []); attach.get(r).push(k); }
  const minKey = (members) => members.map((m) => order.get(m)).sort(cmp)[0];
  const sorted = [...groups.entries()].sort((a, b) => cmp(minKey(a[1]), minKey(b[1])));
  const nets = [];
  for (const [root, members] of sorted) {
    const fixed = [...new Set(members.filter((m) => m.startsWith("fixed:")).map((m) => m.split(":")[1]))].sort();
    const pins = attach.get(root) || [];
    if (pins.length + fixed.length < 2 && fixed.length === 0) continue;
    const holes = members.map(firstHole).filter(Boolean).sort((a, b) => cmp(strip(a)[1], strip(b)[1]));
    nets.push({ root, fixed, holes });
  }
  let k = 0;
  const names = new Map();
  for (const net of nets) {
    net.id = net.fixed.includes("GND") ? "GND" : `N${++k}`;
    names.set(net.root, net.id);
  }
  const elements = bb.parts.map((p) => {
    const pins = {};
    for (const pin of Object.keys(p.legs)) pins[pin] = names.get(find(pinNode.get(`${p.ref}\u0000${pin}`))) ?? null;
    return { ref: p.ref, component: p.component, pins };
  });
  return { nets: nets.map((n) => ({ id: n.id, fixed: n.fixed, holes: n.holes })), elements };
}

// Node of every endpoint (hole or header pin) touched by the circuit, for the hover highlight.
export function nodeOf(bb) {
  const nl = derive(bb);
  const byStrip = new Map();
  for (const net of nl.nets) {
    for (const h of net.holes) byStrip.set(strip(h)[0], net.id);
    for (const f of net.fixed) byStrip.set("fixed:" + f, net.id);
  }
  return { netlist: nl, netOfEndpoint: (e) => byStrip.get(strip(e)[0]) || null };
}
