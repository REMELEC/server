// Issues and validation reports (remelec.validation/1): port of remelec/validator/report.py.
// The message catalog (messages.json) comes from the server with the component library (GET /api/v1/library).

const SEVERITY_ORDER = { error: 0, warning: 1, info: 2 };

// Python's format(value, ".<p>g"): same rounding, same exponent switch, trailing zeros removed.
export function pyG(value, p = 3) {
  if (!isFinite(value)) return String(value);
  if (value === 0) return "0";
  const [mant, expStr] = Math.abs(value).toExponential(p - 1).split("e");
  const exp = parseInt(expStr, 10);
  const sign = value < 0 ? "-" : "";
  if (exp < -4 || exp >= p) {
    const m = mant.includes(".") ? mant.replace(/0+$/, "").replace(/\.$/, "") : mant;
    return `${sign}${m}e${exp < 0 ? "-" : "+"}${String(Math.abs(exp)).padStart(2, "0")}`;
  }
  let s = Math.abs(value).toFixed(Math.max(0, p - 1 - exp));
  if (s.includes(".")) s = s.replace(/0+$/, "").replace(/\.$/, "");
  return sign + s;
}

export function fmt(value) {
  if (typeof value === "number") return pyG(value, 3);
  if (Array.isArray(value)) return value.map(String).join(", ");
  return String(value);
}

export class Issue {
  constructor(code, severity, params = {}, where = {}, values = {}) {
    this.code = code;
    this.severity = severity;
    this.params = params;
    this.where = {};
    for (const [k, v] of Object.entries(where || {})) {
      if (v && v.length) this.where[k] = [...new Set(v)].sort((a, b) => (String(a) < String(b) ? -1 : String(a) > String(b) ? 1 : 0));
    }
    this.values = values || {};
  }

  toDict(catalog, lang = "es") {
    const entry = catalog[this.code];
    const texts = entry[lang] || entry.es;
    const fill = (s) => s.replace(/\{(\w+)\}/g, (_, k) => (k in this.params ? fmt(this.params[k]) : "?"));
    const out = { code: this.code, severity: this.severity, message: fill(texts.message).slice(0, 300), where: this.where };
    const hint = fill(texts.hint || "");
    if (hint) out.hint = hint.slice(0, 300);
    if (Object.keys(this.values).length) out.values = this.values;
    return out;
  }
}

export function build(issues, netlistHash, mode, nets, { catalog, version, lang = "es" }) {
  const sorted = [...issues].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] || (a.code < b.code ? -1 : a.code > b.code ? 1 : 0));
  const sev = new Set(sorted.map((i) => i.severity));
  const verdict = sev.has("error") ? "refused" : sev.has("warning") ? "warnings" : "ok";
  const report = { schema: "remelec.validation/1", verdict, mode, validator_version: version, netlist_hash: netlistHash,
    issues: sorted.map((i) => i.toDict(catalog, lang)), checked_in: "browser" };
  if (nets !== undefined && nets !== null) report.nets = nets;
  return report;
}
