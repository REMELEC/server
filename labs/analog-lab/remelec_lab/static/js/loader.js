// Loading screen while the simulation engine arrives: progress, and phrases so the wait is lighter.
// Shown only if loading takes longer than SHOW_AFTER_MS: later visits find the engine in the Cache Storage and only
// compile it (under a second), so they never see it.
import { t, tList } from "./util.js";

const SHOW_AFTER_MS = 1000, PHRASE_MS = 2200;

export class Loader {
  constructor(root) {
    this.root = root;
    this.bar = root.querySelector("#loader-bar");
    this.phrase = root.querySelector("#loader-phrase");
    this.detail = root.querySelector("#loader-detail");
    this.timer = null; this.rotor = null; this.order = [];
  }

  start() {
    this.timer = setTimeout(() => {
      this.root.hidden = false;
      this.next();
      this.rotor = setInterval(() => this.next(), PHRASE_MS);
    }, SHOW_AFTER_MS);
  }

  next() {
    if (!this.order.length) {
      this.order = tList("loading_phrases").map((p) => [Math.random(), p]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
    }
    this.phrase.classList.remove("in");
    void this.phrase.offsetWidth;                 // restart the fade
    this.phrase.textContent = this.order.pop() || "";
    this.phrase.classList.add("in");
  }

  progress(fraction, sizeBytes) {
    this.bar.style.width = `${Math.round(fraction * 100)}%`;
    const mb = (sizeBytes / 1e6).toFixed(1);
    this.detail.textContent = t("loading_detail", { pct: Math.round(fraction * 100), mb });
  }

  phase(name) {
    if (name === "compile") { this.bar.style.width = "100%"; this.detail.textContent = t("loading_compile"); }
  }

  done() {
    clearTimeout(this.timer);
    clearInterval(this.rotor);
    if (this.root.hidden) return;
    this.root.classList.add("out");
    setTimeout(() => { this.root.hidden = true; this.root.classList.remove("out"); }, 350);
  }
}
