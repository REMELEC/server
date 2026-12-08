const svg = document.querySelector("#circuit-canvas");
const hint = document.querySelector("#editor-hint");
const validationMessage = document.querySelector("#validation-message");
const resultView = document.querySelector("#result-view");
const practiceSelect = document.querySelector("#practice-select");
const csrfHeaders = () => ({ "X-CSRF-Token": csrf, "Content-Type": "application/json" });

let csrf = "";
let circuit = { schema_version: "1.0", nodes: [], connections: [] };
let selectedNode = null;
let selectedWire = null;
let wireStart = null;
let dragState = null;
let lastOutputs = {};
let practices = [];
let nodeSequence = 0;

async function api(path, options = {}) {
  const response = await fetch(`/api/v1${path}`, {
    credentials: "same-origin",
    ...options,
    headers: { ...(options.body ? csrfHeaders() : {}), ...options.headers },
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.message || body.error || `Error HTTP ${response.status}`);
  return body;
}

function showNotice(message, kind = "") {
  validationMessage.textContent = message;
  validationMessage.className = `notice ${kind}`;
}

function inputCount(type) {
  return type === "INPUT" || type === "OUTPUT" || type === "NOT" || type === "BUFFER" ? 1 : 2;
}

function addNode(type) {
  const index = circuit.nodes.filter((node) => node.type === type).length;
  const gateIndex = circuit.nodes.filter((node) => !["INPUT", "OUTPUT"].includes(node.type)).length;
  const label = type === "INPUT" ? String.fromCharCode(65 + index) :
    type === "OUTPUT" ? `Y${index ? index + 1 : ""}` :
      `${type}${index ? index + 1 : ""}`;
  const placement = {
    INPUT: [50, 80 + index * 100], OUTPUT: [820, 80 + index * 100],
    AND: [390, 100 + gateIndex * 90], OR: [390, 100 + gateIndex * 90],
    NOT: [390, 100 + gateIndex * 90], NAND: [390, 100 + gateIndex * 90],
    NOR: [390, 100 + gateIndex * 90], XOR: [390, 100 + gateIndex * 90],
    XNOR: [390, 100 + gateIndex * 90], BUFFER: [390, 100 + gateIndex * 90],
  }[type];
  const node = {
    node_id: `${type.toLowerCase()}-${Date.now().toString(36)}-${++nodeSequence}`,
    type, label, x: placement[0], y: Math.min(placement[1], 520),
  };
  if (type === "INPUT") node.value = false;
  circuit.nodes.push(node);
  selectNode(node.node_id);
  render();
  showNotice(`${type} «${label}» añadido. Pulsa una salida y una entrada para crear un cable.`);
}

function dimensions(node) {
  return ["INPUT", "OUTPUT"].includes(node.type) ? [116, 52] : [120, 80];
}

function sourcePoint(node) {
  return node.type === "INPUT" ? [node.x + 116, node.y + 26] : [node.x + 120, node.y + 40];
}

function targetPoint(node, pin) {
  if (node.type === "OUTPUT") return [node.x, node.y + 26];
  return [node.x, node.y + 20 + pin * 40];
}

function render() {
  svg.replaceChildren();
  const nodes = new Map(circuit.nodes.map((node) => [node.node_id, node]));
  for (const [index, connection] of circuit.connections.entries()) {
    const source = nodes.get(connection.from.node_id);
    const target = nodes.get(connection.to.node_id);
    if (!source || !target) continue;
    const [x1, y1] = sourcePoint(source);
    const [x2, y2] = targetPoint(target, connection.to.pin);
    const bend = Math.max(35, Math.abs(x2 - x1) * 0.45);
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`);
    path.setAttribute("class", `wire${selectedWire === index ? " selected" : ""}`);
    path.dataset.wireIndex = index;
    svg.append(path);
  }
  if (wireStart) {
    const source = nodes.get(wireStart.node_id);
    if (source) {
      const [x, y] = sourcePoint(source);
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", `M ${x} ${y} C ${x + 50} ${y}, ${x + 70} ${y + 20}, ${x + 100} ${y + 20}`);
      path.setAttribute("class", "wire pending");
      svg.append(path);
    }
  }
  for (const node of circuit.nodes) {
    const group = document.createElementNS("http://www.w3.org/2000/svg", "g");
    group.setAttribute("class", `node${selectedNode === node.node_id ? " selected" : ""}`);
    group.setAttribute("transform", `translate(${node.x} ${node.y})`);
    group.dataset.nodeId = node.node_id;
    const [width, height] = dimensions(node);
    const box = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    box.setAttribute("width", width);
    box.setAttribute("height", height);
    box.setAttribute("rx", "8");
    group.append(box);
    const kind = document.createElementNS("http://www.w3.org/2000/svg", "text");
    kind.setAttribute("x", "10");
    kind.setAttribute("y", node.type === "INPUT" || node.type === "OUTPUT" ? "16" : "17");
    kind.setAttribute("class", "kind");
    kind.textContent = node.type;
    group.append(kind);
    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
    label.setAttribute("x", "10");
    label.setAttribute("y", node.type === "INPUT" || node.type === "OUTPUT" ? "39" : "48");
    label.textContent = node.label;
    group.append(label);
    if (node.type === "INPUT") {
      const value = document.createElementNS("http://www.w3.org/2000/svg", "text");
      value.setAttribute("x", "88");
      value.setAttribute("y", "38");
      value.setAttribute("class", "value");
      value.setAttribute("data-toggle", node.node_id);
      value.textContent = node.value ? "1" : "0";
      group.append(value);
    } else if (node.type === "OUTPUT") {
      const value = document.createElementNS("http://www.w3.org/2000/svg", "text");
      value.setAttribute("x", "88");
      value.setAttribute("y", "38");
      value.setAttribute("class", "value");
      value.textContent = lastOutputs[node.label] === undefined ? "·" : Number(lastOutputs[node.label]);
      group.append(value);
    }
    if (node.type !== "OUTPUT") {
      const [x, y] = sourcePoint(node);
      appendPin(group, x - node.x, y - node.y, "output", 0);
    }
    if (node.type !== "INPUT") {
      for (let pin = 0; pin < inputCount(node.type); pin++) {
        const [x, y] = targetPoint(node, pin);
        appendPin(group, x - node.x, y - node.y, "input", pin);
      }
    }
    svg.append(group);
  }
  document.querySelector("#edit-node").disabled = !selectedNode;
  document.querySelector("#delete-node").disabled = !selectedNode;
  document.querySelector("#delete-wire").disabled = selectedWire === null;
}

function appendPin(group, x, y, direction, pin) {
  const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  circle.setAttribute("cx", x);
  circle.setAttribute("cy", y);
  circle.setAttribute("r", "6");
  circle.setAttribute("class", `pin ${direction}`);
  circle.dataset.direction = direction;
  circle.dataset.pin = pin;
  group.append(circle);
}

function selectNode(nodeId) {
  selectedNode = nodeId;
  selectedWire = null;
  render();
}

svg.addEventListener("click", (event) => {
  if (event.target.dataset.wireIndex !== undefined) {
    selectedWire = Number(event.target.dataset.wireIndex);
    selectedNode = null;
    wireStart = null;
    hint.textContent = "Cable seleccionado. Pulsa «Eliminar cable» para quitar esta conexión.";
    render();
    return;
  }
  const group = event.target.closest("[data-node-id]");
  if (!group) return;
  const node = circuit.nodes.find((item) => item.node_id === group.dataset.nodeId);
  if (!node) return;
  if (event.target.dataset.direction === "output") {
    selectedWire = null;
    selectedNode = node.node_id;
    wireStart = { node_id: node.node_id, pin: Number(event.target.dataset.pin) };
    hint.textContent = `Salida de «${node.label}» seleccionada; pulsa ahora una entrada (○).`;
    render();
    return;
  }
  if (event.target.dataset.direction === "input") {
    if (!wireStart) {
      showNotice("Primero selecciona una salida (●).", "error");
      return;
    }
    circuit.connections.push({
      from: wireStart,
      to: { node_id: node.node_id, pin: Number(event.target.dataset.pin) },
    });
    wireStart = null;
    selectedWire = null;
    hint.textContent = "Cable añadido. Puedes guardar y validar el circuito.";
    render();
    return;
  }
  if (event.target.dataset.toggle) {
    node.value = !node.value;
    render();
    return;
  }
  selectNode(node.node_id);
});

svg.addEventListener("pointerdown", (event) => {
  if (event.target.closest(".pin") || event.target.dataset.toggle) return;
  const group = event.target.closest("[data-node-id]");
  if (!group) return;
  const node = circuit.nodes.find((item) => item.node_id === group.dataset.nodeId);
  if (!node) return;
  selectedNode = node.node_id;
  const point = toCanvasPoint(event);
  dragState = { node, offsetX: point.x - node.x, offsetY: point.y - node.y };
  svg.setPointerCapture(event.pointerId);
  render();
});

svg.addEventListener("pointermove", (event) => {
  if (!dragState) return;
  const point = toCanvasPoint(event);
  dragState.node.x = Math.min(880, Math.max(0, Math.round(point.x - dragState.offsetX)));
  dragState.node.y = Math.min(540, Math.max(0, Math.round(point.y - dragState.offsetY)));
  render();
});

svg.addEventListener("pointerup", () => { dragState = null; });

function toCanvasPoint(event) {
  const point = svg.createSVGPoint();
  point.x = event.clientX;
  point.y = event.clientY;
  return point.matrixTransform(svg.getScreenCTM().inverse());
}

document.querySelectorAll("[data-add]").forEach((button) => {
  button.addEventListener("click", () => addNode(button.dataset.add));
});

document.querySelector("#edit-node").addEventListener("click", () => {
  const node = circuit.nodes.find((item) => item.node_id === selectedNode);
  if (!node) return;
  const label = prompt("Nueva etiqueta (máximo 64 caracteres):", node.label);
  if (label && label.trim()) {
    node.label = label.trim().slice(0, 64);
    render();
  }
});

document.querySelector("#delete-node").addEventListener("click", () => {
  circuit.nodes = circuit.nodes.filter((node) => node.node_id !== selectedNode);
  circuit.connections = circuit.connections.filter((connection) =>
    connection.from.node_id !== selectedNode && connection.to.node_id !== selectedNode);
  selectedNode = null;
  selectedWire = null;
  wireStart = null;
  render();
});

document.querySelector("#delete-wire").addEventListener("click", () => {
  if (selectedWire === null) return;
  circuit.connections.splice(selectedWire, 1);
  selectedWire = null;
  wireStart = null;
  render();
  showNotice("Conexión eliminada; valida el circuito antes de simular.");
});

async function saveCircuit() {
  const response = await api("/circuit", { method: "PUT", body: JSON.stringify(circuit) });
  circuit = response.circuit;
  render();
  if (response.valid) showNotice("Circuito guardado y estructuralmente válido.", "success");
  else showNotice("Circuito guardado; quedan conexiones por completar.", "error");
  await loadActivity();
  return response.valid;
}

document.querySelector("#save-circuit").addEventListener("click", async () => {
  try { await saveCircuit(); } catch (error) { showNotice(error.message, "error"); }
});

document.querySelector("#validate-circuit").addEventListener("click", async () => {
  try {
    await saveCircuit();
    const report = await api("/circuit/validate", { method: "POST", body: "{}" });
    showNotice(report.valid ? "Circuito válido: sin conexiones abiertas ni ciclos." : "El circuito contiene errores.", "success");
  } catch (error) {
    const body = error.message;
    showNotice(body, "error");
  }
});

document.querySelector("#simulate-circuit").addEventListener("click", async () => {
  try {
    if (!await saveCircuit()) return;
    const inputs = Object.fromEntries(circuit.nodes.filter((node) => node.type === "INPUT")
      .map((node) => [node.node_id, node.value]));
    const response = await api("/circuit/simulate", { method: "POST", body: JSON.stringify({ inputs }) });
    lastOutputs = response.simulation.outputs;
    render();
    showSimulation(response.simulation);
    await loadActivity();
    showNotice("Simulación completada por el motor lógico.", "success");
  } catch (error) { showNotice(error.message, "error"); }
});

function showSimulation(simulation) {
  resultView.replaceChildren();
  for (const [label, value] of Object.entries(simulation.inputs)) {
    const node = circuit.nodes.find((item) => item.node_id === label);
    appendResult(`${node?.label || label} · entrada`, value);
  }
  for (const [label, value] of Object.entries(simulation.outputs)) appendResult(`${label} · salida`, value);
}

function appendResult(label, value) {
  const row = document.createElement("div");
  row.className = "result-line";
  const name = document.createElement("span");
  name.textContent = label;
  const bit = document.createElement("span");
  bit.className = "logic-value";
  bit.textContent = Number(value);
  row.append(name, bit);
  resultView.append(row);
}

document.querySelector("#truth-table").addEventListener("click", async () => {
  try {
    if (!await saveCircuit()) return;
    const response = await api("/circuit/truth-table");
    showTruthTable(response.table);
  } catch (error) { showNotice(error.message, "error"); }
});

function showTruthTable(table) {
  resultView.replaceChildren();
  const tableElement = document.createElement("table");
  tableElement.className = "truth-table";
  const header = document.createElement("tr");
  [...table.input_labels.map((item) => item.label), ...table.output_labels].forEach((label) => {
    const cell = document.createElement("th");
    cell.textContent = label;
    header.append(cell);
  });
  tableElement.append(header);
  table.rows.forEach((row) => {
    const tr = document.createElement("tr");
    Object.values(row.inputs).concat(Object.values(row.outputs)).forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = Number(value);
      tr.append(cell);
    });
    tableElement.append(tr);
  });
  resultView.append(tableElement);
}

document.querySelector("#analyzer").addEventListener("click", async () => {
  try {
    if (!await saveCircuit()) return;
    const response = await api("/circuit/analyzer", {
      method: "POST", body: JSON.stringify({ samples: 16 }),
    });
    showAnalyzer(response.analysis);
    await loadActivity();
  } catch (error) { showNotice(error.message, "error"); }
});

function showAnalyzer(analysis) {
  resultView.replaceChildren();
  const title = document.createElement("p");
  title.className = "muted";
  title.textContent = `${analysis.samples} pasos · señal calculada, no datos de ejemplo`;
  resultView.append(title);
  for (const [label, values] of Object.entries(analysis.signals)) {
    const row = document.createElement("div");
    row.className = "signal";
    const name = document.createElement("span");
    name.textContent = label;
    const chart = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    chart.setAttribute("viewBox", `0 0 ${values.length * 12} 28`);
    chart.setAttribute("preserveAspectRatio", "none");
    const points = [];
    values.forEach((value, index) => {
      const x = index * 12;
      const y = value ? 5 : 23;
      if (index) points.push(`${x},${values[index - 1] ? 5 : 23}`);
      points.push(`${x},${y}`, `${x + 12},${y}`);
    });
    const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    line.setAttribute("points", points.join(" "));
    chart.append(line);
    row.append(name, chart);
    resultView.append(row);
  }
}

practiceSelect.addEventListener("change", () => {
  const practice = practices.find((item) => item.id === practiceSelect.value);
  document.querySelector("#practice-description").textContent = practice?.description || "";
  document.querySelector("#practice-result").textContent = "";
});

document.querySelector("#check-practice").addEventListener("click", async () => {
  try {
    if (!await saveCircuit()) return;
    const response = await api(`/practices/${encodeURIComponent(practiceSelect.value)}/check`, {
      method: "POST", body: "{}",
    });
    const check = response.check;
    const target = document.querySelector("#practice-result");
    target.className = `practice-result ${check.passed ? "success" : "error"}`;
    target.textContent = check.message;
    showTruthTable(check.actual);
    await loadActivity();
  } catch (error) { showNotice(error.message, "error"); }
});

async function loadActivity() {
  const response = await api("/activities");
  const target = document.querySelector("#activity-view");
  const entries = response.activities.slice(-4).reverse();
  target.textContent = entries.length
    ? entries.map((item) => `${new Date(item.occurred_at).toLocaleTimeString()} · ${item.activity_type}`).join("   /   ")
    : "Aún no hay actividad registrada.";
}

async function start() {
  try {
    const response = await api("/session");
    csrf = response.csrf;
    circuit = response.circuit;
    document.querySelector("#session-state").textContent = `Sesión local ${response.session.session_id.slice(0, 8)}`;
    const listed = await api("/practices");
    practices = listed.practices;
    for (const practice of practices) {
      const option = document.createElement("option");
      option.value = practice.id;
      option.textContent = `${practice.title} · ${practice.level}`;
      practiceSelect.append(option);
    }
    practiceSelect.dispatchEvent(new Event("change"));
    render();
    await loadActivity();
  } catch (error) {
    showNotice(`No se pudo iniciar la sesión: ${error.message}`, "error");
  }
}

start();
