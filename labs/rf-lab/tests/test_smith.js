const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "../src/rf_lab/resources/app.js"), "utf8");
const start = source.indexOf("function drawMarker(");
const end = source.indexOf('\n$("#load-kind")', start);
assert(start >= 0 && end > start);
const elements = Object.fromEntries(
  ["#smith-marker-group", "#smith-marker", ".marker-halo", "#smith-value", "#smith-warning"]
    .map((selector) => [selector, {
      attributes: {}, textContent: "",
      setAttribute(name, value) { this.attributes[name] = String(value); },
    }]),
);
const context = {
  $: (selector) => {
    assert(elements[selector], `unexpected selector: ${selector}`);
    return elements[selector];
  },
  complexText: (gamma) => `${gamma.real} + j${gamma.imag}`,
};
vm.runInNewContext(source.slice(start, end), context);
context.drawMarker({real: 1.5, imag: 0}, 1.5);
assert.equal(elements["#smith-marker-group"].attributes.visibility, "hidden");
assert.match(elements["#smith-warning"].textContent, /fuera.*carta/i);
assert.equal(elements["#smith-value"].textContent, "Γ = 1.5 + j0");
context.drawMarker({real: 0.2, imag: 0.3}, Math.hypot(0.2, 0.3));
assert.equal(elements["#smith-marker-group"].attributes.visibility, "visible");
assert.equal(elements["#smith-marker"].attributes.cx, "232");
assert.equal(elements["#smith-marker"].attributes.cy, "152");
assert.equal(elements[".marker-halo"].attributes.cx, "232");
assert.equal(elements[".marker-halo"].attributes.cy, "152");
assert.equal(elements["#smith-warning"].textContent, "");
context.drawMarker({real: -1, imag: 0}, 1);
assert.equal(elements["#smith-marker-group"].attributes.visibility, "visible");
assert.equal(elements["#smith-marker"].attributes.cx, "40");
