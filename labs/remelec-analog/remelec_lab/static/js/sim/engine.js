// The browser's simulation engine: a Web Worker with ngspice (engine-worker.js downloads it once, with progress, and
// keeps it in the Cache Storage), and the runner that spice.js uses.

const RUN_TIMEOUT_MS = 15000;

export class Engine {
  constructor({ url, sizeBytes, modelLib, workerUrl, version }) {
    Object.assign(this, { url, sizeBytes, modelLib, workerUrl });
    this.cacheName = `remelec-engine-${version || "1"}`;
    this.worker = null; this.ready = null; this.pending = new Map(); this.nextId = 1; this.queue = Promise.resolve();
    this.cached = false;
  }

  start(onProgress, onPhase) {
    if (!this.ready) this.ready = this._spawn(onProgress, onPhase).then(() => onPhase?.("ready"));
    return this.ready;
  }

  _spawn(onProgress, onPhase) {
    return new Promise((resolve, reject) => {
      const w = new Worker(this.workerUrl, { type: "module" });
      w.onmessage = (ev) => {
        const m = ev.data;
        if (m.type === "progress") onProgress?.(m.fraction);
        else if (m.type === "phase") onPhase?.(m.phase);
        else if (m.type === "ready") { this.worker = w; this.cached = m.cached; resolve(); }
        else if (m.type === "failed" && this.worker !== w) { w.terminate(); reject(new Error(m.error)); }
        else if (m.type === "result") { const p = this.pending.get(m.id); if (p) { this.pending.delete(m.id); clearTimeout(p.timer); p.resolve(m.outs); } }
      };
      w.onerror = (e) => reject(new Error(e.message || "worker error"));
      w.postMessage({ type: "init", url: new URL(this.url, location.href).href, size: this.sizeBytes, cacheName: this.cacheName });
    });
  }

  // A deck that never ends would block the worker: after the timeout it is replaced by a fresh one (from the cache).
  async _restart() {
    try { this.worker?.terminate(); } catch (e) { /* already gone */ }
    this.worker = null;
    await this._spawn();
  }

  runner = (decks) => {
    const job = this.queue.then(() => new Promise((resolve) => {
      const id = this.nextId++;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        resolve(decks.map(() => ({ error: "timeout" })));
        this._restart().catch(() => {});
      }, RUN_TIMEOUT_MS);
      this.pending.set(id, { resolve, timer });
      this.worker.postMessage({ type: "run", id, decks });
    }));
    this.queue = job.catch(() => {});
    return job;
  };

  get spice() { return { runner: this.runner, modelLib: this.modelLib }; }
}
