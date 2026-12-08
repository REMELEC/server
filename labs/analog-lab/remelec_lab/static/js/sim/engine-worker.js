// Web Worker that owns ngspice (eecircuit-engine, WebAssembly): the page never blocks while a circuit is solved.
// Messages: {type: "init", url, size, cacheName} -> {type: "progress", fraction} ... {type: "ready", cached} | {type: "failed", error}
//           {type: "run", id, decks: [string]} -> {type: "result", id, outs: [{vectors} | {error}]}
//
// The engine (5.7 MB compressed) is downloaded once, here, and kept in the Cache Storage under its version: later
// sessions import it from there without touching the network. It is imported from a blob: URL, so the same bytes
// that were downloaded (with progress) are the ones that run.
let sim = null;
// emscripten reports a failed start through console.error / abort without rejecting: forward it, so the page falls
// back to the server at once instead of waiting
self.addEventListener("error", (e) => self.postMessage({ type: "failed", error: String(e.message || e) }));
self.addEventListener("unhandledrejection", (e) => self.postMessage({ type: "failed", error: String(e.reason?.message || e.reason) }));

async function openCache(name) {
  try {
    const cache = await caches.open(name);
    for (const key of await caches.keys()) if (key.startsWith("remelec-engine-") && key !== name) caches.delete(key);
    return cache;
  } catch (e) {
    return null;                                  // private mode or storage blocked: download every time
  }
}

async function engineBlob(url, size, cacheName) {
  const cache = await openCache(cacheName);
  const hit = cache && (await cache.match(url));
  if (hit) {
    self.postMessage({ type: "progress", fraction: 1 });
    return { blob: await hit.blob(), cached: true };
  }
  const res = await fetch(url);
  if (!res.ok || !res.body) throw new Error(`engine download: ${res.status}`);
  const reader = res.body.getReader(), chunks = [];
  let got = 0, last = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    got += value.length;
    if (got - last > 200000) { last = got; self.postMessage({ type: "progress", fraction: Math.min(1, got / size) }); }
  }
  self.postMessage({ type: "progress", fraction: 1 });
  const blob = new Blob(chunks, { type: "text/javascript" });
  if (cache) { try { await cache.put(url, new Response(blob, { headers: { "Content-Type": "text/javascript" } })); } catch (e) { /* quota */ } }
  return { blob, cached: false };
}

function vectorsOf(result) {
  const out = {};
  for (const d of result.data) {
    let name = d.name.toLowerCase();
    if (name.endsWith("#branch")) name = `i(${name.slice(0, -7)})`;
    out[name] = Float64Array.from(d.values);
  }
  return out;
}

self.onmessage = async (ev) => {
  const msg = ev.data;
  if (msg.type === "init") {
    try {
      const { blob, cached } = await engineBlob(msg.url, msg.size, msg.cacheName);
      self.postMessage({ type: "phase", phase: "compile" });
      const blobUrl = URL.createObjectURL(blob);
      const { Simulation } = await import(blobUrl);
      URL.revokeObjectURL(blobUrl);
      sim = new Simulation();
      await sim.start();
      self.postMessage({ type: "ready", cached });
    } catch (e) {
      self.postMessage({ type: "failed", error: String(e && e.message ? e.message : e) });
    }
    return;
  }
  if (msg.type === "run") {
    const outs = [];
    for (const deck of msg.decks) {
      try {
        sim.setNetList(deck);
        const result = await sim.runSim();
        // A failed analysis may hand back the previous result: spice.js checks each deck's own marker vector.
        const aborted = sim.getError().some((e) => /simulation\(s\) aborted/i.test(e));
        outs.push(aborted ? { error: "analysis failed" } : { vectors: vectorsOf(result) });
      } catch (e) {
        outs.push({ error: String(e && e.message ? e.message : e) });
      }
    }
    const transfer = outs.flatMap((o) => (o.vectors ? Object.values(o.vectors).map((a) => a.buffer) : []));
    self.postMessage({ type: "result", id: msg.id, outs }, transfer);
  }
};
