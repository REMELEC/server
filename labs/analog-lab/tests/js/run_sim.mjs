// Runs the browser validator and simulator (static/js/sim/) under Node, with ngspice WebAssembly, for the parity tests.
// stdin: {engine, library, catalog, version, model_lib, cases: [{bb, mode, palette, limits, policy}], measures: [...]}
// stdout: {reports: [...], measures: [...]}
import { pathToFileURL } from "node:url";

const SIM = new URL("../../remelec_lab/static/js/sim/", import.meta.url);
const { validate, fullNetlist } = await import(new URL("validator.js", SIM));
const simulator = await import(new URL("simulator.js", SIM));

let input = "";
for await (const chunk of process.stdin) input += chunk;
const job = JSON.parse(input);

const { Simulation } = await import(pathToFileURL(job.engine).href);
const sim = new Simulation();
await sim.start();
const runner = async (decks) => {
  const outs = [];
  for (const deck of decks) {
    sim.setNetList(deck);
    const result = await sim.runSim();
    if (sim.getError().some((e) => /simulation\(s\) aborted/i.test(e))) { outs.push({ error: "aborted" }); continue; }
    const vectors = {};
    for (const d of result.data) {
      let name = d.name.toLowerCase();
      if (name.endsWith("#branch")) name = `i(${name.slice(0, -7)})`;
      vectors[name] = d.values;
    }
    outs.push({ vectors });
  }
  return outs;
};
const engine = { runner, modelLib: job.model_lib };

const reports = [];
for (const c of job.cases) {
  const out = await validate(c.bb, c.mode || "sim", {
    library: job.library, catalog: job.catalog, version: job.version, engine, lang: c.lang || "es",
    palette: c.palette ? new Set(c.palette) : null, limits: c.limits || null, onSimulationFailure: c.policy || "refuse",
  });
  reports.push(out.report);
}
const measures = [];
for (const m of job.measures || []) {
  const nl = fullNetlist(m.bb);
  if (m.kind === "voltage") measures.push(await simulator.measureVoltage(nl, job.library, m.channel, "high", engine));
  else if (m.kind === "current") measures.push(await simulator.measureCurrent(nl, job.library, "auto", "high", engine));
  else if (m.kind === "psu") measures.push(await simulator.psuReading(nl, job.library, engine));
  else measures.push(await simulator.scopeCapture(nl, job.library, m.params, m.bb.ranges, engine));
}
process.stdout.write(JSON.stringify({ reports, measures }), () => process.exit(0));
