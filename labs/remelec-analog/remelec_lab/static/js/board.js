// The breadboard editor (T4.4): board remelec-bb30, header of fixed pins, parts placed on holes, wires.
import { nodeOf, strip } from "./derive.js";
import { t } from "./util.js";

const NS = "http://www.w3.org/2000/svg";
const COLS = 30, X0 = 58, DX = 26.6;
const ROWS = "abcdefghij";
const ROW_Y = { a: 128, b: 148, c: 168, d: 188, e: 208, f: 256, g: 276, h: 296, i: 316, j: 336 };
const RAIL_Y = { ra: 56, rb: 78 };
export const HEADER = [
  ["H.GND1", "GND", "#263238"], ["H.GND2", "GND", "#263238"], ["H.GND3", "GND", "#263238"], ["H.GND4", "GND", "#263238"],
  ["H.PSU", "PSU +", "#D32F2F"], ["H.VA+", "+12 V", "#C62828"], ["H.VA-", "−12 V", "#1565C0"], ["H.AFG", "AFG", "#F9A825"],
  ["H.CH1", "CH1", "#1E88E5"], ["H.CH2", "CH2", "#43A047"], ["H.A+", "A+", "#8E24AA"], ["H.A-", "A−", "#8E24AA"],
];
const HEADER_Y = 452;
export const WIRE_COLORS = { red: "#D32F2F", black: "#263238", blue: "#1E88E5", yellow: "#F9A825", green: "#43A047", orange: "#FB8C00", white: "#ECEFF1", purple: "#8E24AA" };
const PREFIX = { resistor: "R", capacitor: "C", inductor: "L", diode: "D", led: "D", zener: "D", bjt: "Q", opamp: "U", potentiometer: "RV" };
const BAND = ["#000", "#8D4E2A", "#D32F2F", "#FB8C00", "#FDD835", "#43A047", "#1E88E5", "#8E24AA", "#9E9E9E", "#FFF"];

const X = (c) => X0 + (c - 1) * DX;
const headerX = (i) => 70 + i * (760 / (HEADER.length - 1));

export function holeXY(id) {
  const h = HEADER.findIndex(([hid]) => hid === id);
  if (h >= 0) return [headerX(h), HEADER_Y];
  if (id[0] === "r") return [X(parseInt(id.slice(2), 10)), RAIL_Y[id.slice(0, 2)]];
  return [X(parseInt(id.slice(1), 10)), ROW_Y[id[0]]];
}

function svg(tag, attrs = {}, parent = null) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

// legs of a part placed with its first leg at `hole` and rotation 0 (along the row) or 90 (along the column)
export function legsFor(lib, hole, rot) {
  if (!hole || hole[0] === "r" || hole.startsWith("H.")) return null;
  const row = hole[0], col = parseInt(hole.slice(1), 10);
  const pkg = lib.breadboard.package;
  const out = {};
  if (pkg === "dip8") {
    if (col + 3 > COLS) return null;
    lib.breadboard.legs.forEach((pin, i) => {
      if (!pin) return;
      const n = i + 1;
      out[pin] = n <= 4 ? `e${col + n - 1}` : `f${col + 8 - n}`;
    });
    return out;
  }
  const legs = lib.breadboard.legs.filter(Boolean);
  const step = pkg === "axial" ? (lib.breadboard.span || 4) : 1;
  for (let k = 0; k < legs.length; k++) {
    if (rot === 0) {
      const c = col + k * (legs.length === 2 ? step : 1);
      if (c > COLS) return null;
      out[legs[k]] = `${row}${c}`;
    } else {
      const ri = ROWS.indexOf(row) + k * (pkg === "axial" ? 3 : 1);
      if (ri > 9) return null;
      out[legs[k]] = `${ROWS[ri]}${col}`;
    }
  }
  return out;
}

export class Board {
  constructor(svgEl, { onChange, onSelect } = {}) {
    this.svg = svgEl;
    this.svg.setAttribute("viewBox", "0 0 900 520");
    this.onChange = onChange || (() => {});
    this.onSelect = onSelect || (() => {});
    this.doc = null; this.applied = null; this.lib = {}; this.stock = {};
    this.mode = { kind: "idle" }; this.selection = null; this.hover = null;
    this.issues = []; this.serverNets = []; this.wireColor = "red"; this.readOnly = false;
    this.svg.addEventListener("pointermove", (e) => this._move(e));
    this.svg.addEventListener("pointerdown", (e) => this._down(e));
    this.svg.addEventListener("pointerup", (e) => this._up(e));
    this.svg.addEventListener("pointerleave", () => { this.hover = null; this.render(); });
    window.addEventListener("keydown", (e) => this._key(e));
  }

  setLibrary(palette) {
    this.lib = {}; this.stock = {};
    for (const p of palette) { this.lib[p.component] = p; this.stock[p.component] = p.count; }
  }

  load(doc, applied) {
    this.doc = JSON.parse(JSON.stringify(doc));
    this.applied = applied ? JSON.parse(JSON.stringify(applied)) : null;
    this.selection = null; this.mode = { kind: "idle" };
    this.render();
  }

  remaining(component) {
    const n = this.stock[component];
    if (n === null || n === undefined) return null;
    return n - this.doc.parts.filter((p) => p.component === component).length;
  }

  // ---- interaction --------------------------------------------------------------------------
  startPlace(component) {
    if (this.readOnly) return;
    if (this.remaining(component) === 0) return;
    this.mode = { kind: "place", component, rot: 0, legs: null };
    this.selection = null;
    this.render();
  }

  _point(e) {
    const p = this.svg.createSVGPoint();
    p.x = e.clientX; p.y = e.clientY;
    return p.matrixTransform(this.svg.getScreenCTM().inverse());
  }

  _nearest(pt, withHeader = true) {
    let best = null, bestD = 13;
    const consider = (id) => {
      const [x, y] = holeXY(id);
      const d = Math.hypot(x - pt.x, y - pt.y);
      if (d < bestD) { bestD = d; best = id; }
    };
    for (let c = 1; c <= COLS; c++) {
      for (const r of ROWS) consider(`${r}${c}`);
      consider(`ra${c}`); consider(`rb${c}`);
    }
    if (withHeader) for (const [id] of HEADER) consider(id);
    return best;
  }

  _occupied(except = null) {
    const used = new Map();
    for (const p of this.doc.parts) if (p.ref !== except) for (const h of Object.values(p.legs)) used.set(h, p.ref);
    this.doc.wires.forEach((w, i) => { for (const end of [w.from, w.to]) if (!end.startsWith("H.")) used.set(end, `wire${i}`); });
    return used;
  }

  _fits(legs, except = null) {
    if (!legs) return false;
    const used = this._occupied(except);
    return Object.values(legs).every((h) => !used.has(h)) && new Set(Object.values(legs)).size === Object.values(legs).length;
  }

  _move(e) {
    const pt = this._point(e);
    const hole = this._nearest(pt);
    this.hover = hole;
    if (this.mode.kind === "place") {
      this.mode.legs = legsFor(this.lib[this.mode.component], hole, this.mode.rot);
    } else if (this.mode.kind === "move") {
      const m = this.mode;
      const target = hole && !hole.startsWith("H.") ? shiftHole(hole, -m.dr, -m.dc) : null;
      m.legs = target ? legsFor(this.lib[m.part.component], target, m.part.rotation === 90 ? 90 : 0) : null;
      if (m.legs) m.moved = true;
    } else if (this.mode.kind === "wire") {
      this.mode.cursor = [pt.x, pt.y];
    }
    this.render();
  }

  _down(e) {
    if (this.readOnly) return;
    const target = e.target.closest("[data-part],[data-wire]");
    const pt = this._point(e);
    const hole = this._nearest(pt);
    if (this.mode.kind === "place") {
      if (this._fits(this.mode.legs)) {
        const lib = this.lib[this.mode.component];
        const ref = this._newRef(lib.type);
        this.doc.parts.push({ ref, component: this.mode.component, legs: this.mode.legs, rotation: this.mode.rot });
        this.mode = { kind: "idle" };
        this.selection = { kind: "part", id: ref };
        this._changed();
      }
      return;
    }
    if (this.mode.kind === "wire") {
      const start = this.mode.from;
      if (hole && hole !== start && (hole.startsWith("H.") || !this._occupied().has(hole))) {
        this.doc.wires.push({ from: start, to: hole, color: this.wireColor });
        this.mode = { kind: "idle" };
        this.selection = { kind: "wire", id: this.doc.wires.length - 1 };
        this._changed();
      }
      return;
    }
    if (target && target.dataset.part) {
      const part = this.doc.parts.find((p) => p.ref === target.dataset.part);
      this.selection = { kind: "part", id: part.ref };
      const first = Object.values(part.legs)[0];
      const [r0, c0] = rc(first);
      const [r1, c1] = hole && !hole.startsWith("H.") && hole[0] !== "r" ? rc(hole) : [r0, c0];
      this.mode = { kind: "move", part, dr: r1 - r0, dc: c1 - c0, legs: null, moved: false };
      this.svg.setPointerCapture(e.pointerId);
      this.onSelect(this.selection);
      this.render();
      return;
    }
    if (target && target.dataset.wire !== undefined) {
      this.selection = { kind: "wire", id: Number(target.dataset.wire) };
      this.onSelect(this.selection);
      this.render();
      return;
    }
    if (hole && (hole.startsWith("H.") || !this._occupied().has(hole))) {
      this.mode = { kind: "wire", from: hole, cursor: [pt.x, pt.y] };
      this.selection = null;
      this.render();
      return;
    }
    this.selection = null;
    this.onSelect(null);
    this.render();
  }

  _up(e) {
    if (this.mode.kind !== "move") return;
    const m = this.mode;
    if (m.moved && this._fits(m.legs, m.part.ref)) {
      m.part.legs = m.legs;
      this.mode = { kind: "idle" };
      this._changed();
    } else {
      this.mode = { kind: "idle" };
      this.render();
    }
  }

  _key(e) {
    if (this.readOnly || ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
    if (e.key === "Escape") { this.mode = { kind: "idle" }; this.render(); }
    if (e.key === "r" || e.key === "R") this.rotate();
    if ((e.key === "Delete" || e.key === "Backspace") && this.selection) { e.preventDefault(); this.deleteSelection(); }
  }

  rotate() {
    if (this.mode.kind === "place") {
      this.mode.rot = this.mode.rot === 0 ? 90 : 0;
      this.mode.legs = legsFor(this.lib[this.mode.component], this.hover, this.mode.rot);
      this.render();
      return;
    }
    if (this.selection?.kind !== "part") return;
    const part = this.doc.parts.find((p) => p.ref === this.selection.id);
    const rot = part.rotation === 90 ? 0 : 90;
    const legs = legsFor(this.lib[part.component], Object.values(part.legs)[0], rot);
    if (this._fits(legs, part.ref)) { part.legs = legs; part.rotation = rot; this._changed(); }
  }

  deleteSelection() {
    if (!this.selection) return;
    if (this.selection.kind === "part") this.doc.parts = this.doc.parts.filter((p) => p.ref !== this.selection.id);
    else this.doc.wires.splice(this.selection.id, 1);
    this.selection = null;
    this._changed();
  }

  _newRef(type) {
    const prefix = PREFIX[type] || "X";
    const used = new Set(this.doc.parts.map((p) => p.ref));
    for (let k = 1; k < 100; k++) if (!used.has(`${prefix}${k}`)) return `${prefix}${k}`;
    return `${prefix}99`;
  }

  _changed() { this.render(); this.onChange(this.doc); }

  setIssues(issues, nets) { this.issues = issues || []; this.serverNets = nets || []; this.render(); }

  pendingChanges() {
    if (!this.applied) return this.doc.parts.length + this.doc.wires.length;
    const key = (o) => JSON.stringify(o);
    const ap = new Set(this.applied.parts.map((p) => key([p.ref, p.component, p.legs])));
    const aw = new Set(this.applied.wires.map((w) => key([w.from, w.to])));
    const dp = new Set(this.doc.parts.map((p) => key([p.ref, p.component, p.legs])));
    const dw = new Set(this.doc.wires.map((w) => key([w.from, w.to])));
    let n = 0;
    for (const k of dp) if (!ap.has(k)) n++;
    for (const k of ap) if (!dp.has(k)) n++;
    for (const k of dw) if (!aw.has(k)) n++;
    for (const k of aw) if (!dw.has(k)) n++;
    if (key(this.doc.sources) !== key(this.applied.sources) || key(this.doc.ranges || {}) !== key(this.applied.ranges || {})) n++;
    return n;
  }

  // ---- drawing --------------------------------------------------------------------------------
  render() {
    if (!this.doc) return;
    const s = this.svg;
    s.innerHTML = "";
    const { netlist, netOfEndpoint } = nodeOf(this.doc);
    this.netlist = netlist;
    const hoverNet = this.hover ? netOfEndpoint(this.hover) : null;
    const hoverStrips = new Set();
    if (this.hover) {
      if (hoverNet) {
        const net = netlist.nets.find((n) => n.id === hoverNet);
        for (const h of net.holes) hoverStrips.add(strip(h)[0]);
        for (const f of net.fixed) hoverStrips.add("fixed:" + f);
      } else hoverStrips.add(strip(this.hover)[0]);
    }
    const issueStrips = new Map();
    const sev = (i) => (i.severity === "error" ? "err" : "warn");
    for (const i of this.issues) {
      for (const nid of i.where?.nets || []) {
        const net = (this.serverNets.find((n) => n.id === nid)) || netlist.nets.find((n) => n.id === nid);
        for (const h of net?.holes || []) issueStrips.set(strip(h)[0], sev(i));
      }
    }
    svg("rect", { x: 22, y: 24, width: 856, height: 340, rx: 12, class: "bb" }, s);
    svg("line", { x1: 40, y1: RAIL_Y.ra - 12, x2: 860, y2: RAIL_Y.ra - 12, class: "rail-plus" }, s);
    svg("line", { x1: 40, y1: RAIL_Y.rb + 12, x2: 860, y2: RAIL_Y.rb + 12, class: "rail-minus" }, s);
    svg("rect", { x: 34, y: ROW_Y.e + 14, width: 832, height: 20, rx: 4, class: "gap" }, s);
    for (const r of ROWS) { const tx = svg("text", { x: 38, y: ROW_Y[r] + 4, class: "lbl" }, s); tx.textContent = r; }
    for (const c of [1, 5, 10, 15, 20, 25, 30]) { const tx = svg("text", { x: X(c), y: 108, class: "lbl mid" }, s); tx.textContent = c; }
    const hole = (id) => {
      const [x, y] = holeXY(id);
      const st = strip(id)[0];
      let cls = "hole";
      if (hoverStrips.has(st)) cls += " hl";
      if (issueStrips.has(st)) cls += " " + issueStrips.get(st);
      svg("rect", { x: x - 4.5, y: y - 4.5, width: 9, height: 9, rx: 2, class: cls, "data-hole": id }, s);
    };
    for (let c = 1; c <= COLS; c++) { for (const r of ROWS) hole(`${r}${c}`); hole(`ra${c}`); hole(`rb${c}`); }
    // header
    svg("rect", { x: 22, y: 386, width: 856, height: 118, rx: 10, class: "header" }, s);
    const ht = svg("text", { x: 36, y: 408, class: "lbl strong" }, s); ht.textContent = t("header_title");
    const hn = svg("text", { x: 866, y: 408, class: "lbl end" }, s); hn.textContent = t("va_note");
    const issueHeader = new Map();
    for (const i of this.issues) for (const h of i.where?.header || []) issueHeader.set(h, sev(i));
    HEADER.forEach(([id, label, color], i) => {
      const x = headerX(i);
      let cls = "hpin";
      if (hoverStrips.has(strip(id)[0])) cls += " hl";
      if (issueHeader.has(id)) cls += " " + issueHeader.get(id);
      svg("rect", { x: x - 12, y: HEADER_Y - 12, width: 24, height: 24, rx: 5, fill: color, class: cls, "data-hole": id }, s);
      svg("circle", { cx: x, cy: HEADER_Y, r: 4, class: "hpin-hole" }, s);
      const tx = svg("text", { x, y: HEADER_Y + 32, class: "lbl mid strong" }, s); tx.textContent = label;
    });
    // wires
    const appliedWires = new Set((this.applied?.wires || []).map((w) => `${w.from}|${w.to}`));
    const issueWires = new Map();
    for (const i of this.issues) for (const k of i.where?.wires || []) issueWires.set(k, sev(i));
    this.doc.wires.forEach((w, i) => {
      const d = wirePath(holeXY(w.from), holeXY(w.to));
      const g = svg("g", { "data-wire": i, class: "wire" }, s);
      svg("path", { d, class: "wire-hit" }, g);
      let cls = "wire-line";
      if (!appliedWires.has(`${w.from}|${w.to}`)) cls += " draft";
      if (this.selection?.kind === "wire" && this.selection.id === i) cls += " sel";
      if (issueWires.has(i)) cls += " " + issueWires.get(i);
      svg("path", { d, class: cls, stroke: WIRE_COLORS[w.color || "red"] }, g);
    });
    if (this.mode.kind === "wire") {
      const [x, y] = holeXY(this.mode.from);
      svg("path", { d: `M${x},${y} L${this.mode.cursor[0]},${this.mode.cursor[1]}`, class: "wire-line draft", stroke: WIRE_COLORS[this.wireColor] }, s);
    }
    // parts
    const appliedParts = new Set((this.applied?.parts || []).map((p) => JSON.stringify([p.ref, p.component, p.legs])));
    const issueParts = new Map(), issuePins = new Map();
    for (const i of this.issues) {
      for (const r of i.where?.parts || []) issueParts.set(r, sev(i));
      for (const p of i.where?.pins || []) issuePins.set(p, sev(i));
    }
    for (const part of this.doc.parts) {
      const moving = this.mode.kind === "move" && this.mode.part === part && this.mode.legs;
      const legs = moving ? this.mode.legs : part.legs;
      const g = drawPart(s, this.lib[part.component], part.ref, legs, part.rotation);
      g.setAttribute("data-part", part.ref);
      let cls = "part";
      if (!appliedParts.has(JSON.stringify([part.ref, part.component, part.legs]))) cls += " draft";
      if (this.selection?.kind === "part" && this.selection.id === part.ref) cls += " sel";
      if (issueParts.has(part.ref)) cls += " " + issueParts.get(part.ref);
      if (moving && !this._fits(legs, part.ref)) cls += " bad";
      g.setAttribute("class", cls);
      for (const [pin, h] of Object.entries(legs)) {
        const k = `${part.ref}.${pin}`;
        if (issuePins.has(k)) { const [x, y] = holeXY(h); svg("circle", { cx: x, cy: y, r: 8, class: "pin-mark " + issuePins.get(k) }, s); }
      }
    }
    if (this.mode.kind === "place" && this.mode.legs) {
      const g = drawPart(s, this.lib[this.mode.component], "", this.mode.legs, this.mode.rot);
      g.setAttribute("class", "part ghost" + (this._fits(this.mode.legs) ? "" : " bad"));
    }
  }

  nodeSummary() {
    const nl = this.netlist || nodeOf(this.doc).netlist;
    const lines = nl.nets.map((n) => {
      const pins = [];
      for (const e of nl.elements) for (const [pin, net] of Object.entries(e.pins)) if (net === n.id) pins.push(`${e.ref}.${pin}`);
      return `${n.id} (${[...n.fixed, ...pins].join(", ")})`;
    });
    return { count: nl.nets.length, text: lines.join(" · ") };
  }
}

function rc(hole) { return [ROWS.indexOf(hole[0]), parseInt(hole.slice(1), 10)]; }

function shiftHole(hole, dr, dc) {
  if (hole[0] === "r" || hole.startsWith("H.")) return null;
  const [r, c] = rc(hole);
  const nr = r + dr, nc = c + dc;
  if (nr < 0 || nr > 9 || nc < 1 || nc > COLS) return null;
  return `${ROWS[nr]}${nc}`;
}

function wirePath([x1, y1], [x2, y2]) {
  const sag = Math.min(60, Math.hypot(x2 - x1, y2 - y1) / 3);
  return `M${x1},${y1} C${x1},${y1 - sag} ${x2},${y2 - sag} ${x2},${y2}`;
}

function bands(value) {
  const exp = Math.floor(Math.log10(value)) - 1;
  const digits = Math.round(value / 10 ** exp);
  return [Math.floor(digits / 10), digits % 10, Math.max(0, Math.min(9, exp))];
}

function drawPart(s, lib, ref, legs, rot) {
  const g = svg("g", {}, s);
  if (!lib) return g;
  const pts = Object.entries(legs).map(([pin, h]) => [pin, holeXY(h)]);
  const xs = pts.map(([, p]) => p[0]), ys = pts.map(([, p]) => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const pkg = lib.breadboard.package;
  const label = (x, y) => { const tx = svg("text", { x, y, class: "part-label" }, g); tx.textContent = `${ref} ${lib.label}`.trim(); };
  if (pkg === "dip8") {
    const x0 = Math.min(...xs) - 9, x1 = Math.max(...xs) + 9;
    svg("rect", { x: x0, y: ROW_Y.e - 2, width: x1 - x0, height: ROW_Y.f - ROW_Y.e + 4, rx: 3, class: "ic" }, g);
    svg("circle", { cx: x0 + 7, cy: ROW_Y.e + 6, r: 2.5, class: "ic-dot" }, g);
    const tx = svg("text", { x: (x0 + x1) / 2, y: (ROW_Y.e + ROW_Y.f) / 2 + 4, class: "ic-label" }, g); tx.textContent = `${ref} ${lib.label}`.trim();
    for (const [, [x, y]] of pts) svg("rect", { x: x - 3, y: y - 3, width: 6, height: 6, class: "leg-end" }, g);
    return g;
  }
  for (const [, [x, y]] of pts) svg("line", { x1: x, y1: y, x2: cx, y2: cy, class: "lead" }, g);
  for (const [, [x, y]] of pts) svg("circle", { cx: x, cy: y, r: 3, class: "leg-end" }, g);
  const vertical = rot === 90;
  if (lib.type === "resistor") {
    const w = vertical ? 12 : 34, h = vertical ? 34 : 12;
    svg("rect", { x: cx - w / 2, y: cy - h / 2, width: w, height: h, rx: 6, class: "res-body" }, g);
    bands(lib.value).forEach((b, k) => {
      const o = -9 + k * 7;
      if (vertical) svg("rect", { x: cx - 6, y: cy + o, width: 12, height: 4, fill: BAND[b] }, g);
      else svg("rect", { x: cx + o, y: cy - 6, width: 4, height: 12, fill: BAND[b] }, g);
    });
    label(cx, cy - (vertical ? 22 : 12));
  } else if (lib.type === "capacitor") {
    svg("circle", { cx, cy: cy - 14, r: 10, class: lib.polarized ? "cap-elec" : "cap-cer" }, g);
    svg("line", { x1: cx, y1: cy, x2: cx, y2: cy - 4, class: "lead" }, g);
    label(cx + 14, cy - 22);
  } else if (lib.type === "led") {
    svg("circle", { cx, cy: cy - 14, r: 9, class: "led" }, g);
    label(cx + 14, cy - 22);
  } else if (lib.type === "bjt" || lib.type === "potentiometer") {
    svg("path", { d: `M${cx - 16},${cy - 4} A16,16 0 0 1 ${cx + 16},${cy - 4} Z`, class: lib.type === "bjt" ? "to92" : "trim" }, g);
    label(cx, cy - 24);
  } else {
    const w = vertical ? 12 : 30, h = vertical ? 30 : 12;
    svg("rect", { x: cx - w / 2, y: cy - h / 2, width: w, height: h, rx: 3, class: "diode" }, g);
    const k = legs.K ? holeXY(legs.K) : null;
    if (k) svg("rect", { x: vertical ? cx - 6 : (k[0] > cx ? cx + w / 2 - 6 : cx - w / 2 + 2), y: vertical ? (k[1] > cy ? cy + h / 2 - 6 : cy - h / 2 + 2) : cy - 6, width: vertical ? 12 : 4, height: vertical ? 4 : 12, class: "diode-band" }, g);
    label(cx, cy - 12);
  }
  return g;
}
