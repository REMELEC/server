// API client, translations and engineering units.

export class Api {
  constructor(base) { this.base = base; this.csrf = ""; this.lang = "es"; }

  async call(method, path, body) {
    const sep = path.includes("?") ? "&" : "?";
    const res = await fetch(`${this.base}${path}${sep}lang=${this.lang}`, {
      method, credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": this.csrf },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = {};
    try { data = await res.json(); } catch (e) { data = { success: false, error: { code: "http", message: res.statusText } }; }
    data.status = res.status;
    return data;
  }

  get(path) { return this.call("GET", path); }
  post(path, body = {}) { return this.call("POST", path, body); }
  put(path, body) { return this.call("PUT", path, body); }
  del(path) { return this.call("DELETE", path); }
}

const dicts = {};
let current = "es";

export async function loadLang(staticBase, lang) {
  if (!dicts[lang]) {
    const res = await fetch(`${staticBase}i18n/${lang}.json`);
    dicts[lang] = await res.json();
  }
  current = lang;
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
}

export function lang() { return current; }

export function t(key, vars = {}) {
  let s = (dicts[current] && dicts[current][key]) || key;
  if (typeof s !== "string") s = key;
  for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
  return s;
}

export function tList(key) {
  const v = dicts[current] && dicts[current][key];
  return Array.isArray(v) ? [...v] : [];
}

export function localText(obj) {
  if (!obj || typeof obj === "string") return obj || "";
  return obj[current] || obj.es || Object.values(obj)[0] || "";
}

const PREFIX = { p: 1e-12, n: 1e-9, u: 1e-6, "µ": 1e-6, m: 1e-3, k: 1e3, K: 1e3, M: 1e6 };

// "1k5" -> 1500, "100n" -> 1e-7, "2.2 µ" -> 2.2e-6, "4,7" -> 4.7
export function parseEng(text) {
  const s = String(text).trim().replace(",", ".").replace(/\s+/g, "");
  const m = s.match(/^([-+]?\d*\.?\d+)([pnuµmkKM]?)(\d*)$/);
  if (!m) return NaN;
  let num = m[1];
  if (m[3]) num = `${m[1]}.${m[3]}`;
  return parseFloat(num) * (m[2] ? PREFIX[m[2]] : 1);
}

export function fmtEng(value, unit = "", digits = 3) {
  if (!isFinite(value)) return "—";
  value = Number(value.toPrecision(digits));      // round first: 999.99 µs is 1 ms, not "1.00e+3 µs"
  const a = Math.abs(value);
  if (a === 0) return `0 ${unit}`;
  const steps = [[1e6, "M"], [1e3, "k"], [1, ""], [1e-3, "m"], [1e-6, "µ"], [1e-9, "n"]];
  for (const [f, p] of steps) {
    if (a >= f || f === 1e-9) {
      let num = (value / f).toPrecision(digits);
      if (num.includes(".")) num = num.replace(/0+$/, "").replace(/\.$/, "");
      return `${num} ${p}${unit}`.replace(".", current === "es" ? "," : ".");
    }
  }
  return `0 ${unit}`;
}

export function fmtNum(value, digits = 3) {
  if (!isFinite(value)) return "—";
  const s = Number(value).toFixed(digits);
  return current === "es" ? s.replace(".", ",") : s;
}

export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v !== null && v !== undefined) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
}
