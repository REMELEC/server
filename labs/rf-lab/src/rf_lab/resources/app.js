const $ = (selector) => document.querySelector(selector);
const api = async (path, payload) => {
  const response = await fetch(path, {
    method: payload === undefined ? "GET" : "POST",
    headers: payload === undefined ? {} : { "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || data.error || `HTTP ${response.status}`);
  return data;
};
const finite = (value) => Number.isFinite(Number(value));
const fmt = (value, digits = 5) => Number(value).toLocaleString("es-ES", {
  maximumSignificantDigits: digits,
});
const complexText = (z) => `${fmt(z.real)} ${z.imag < 0 ? "−" : "+"} j${fmt(Math.abs(z.imag))}`;
const setError = (element, error) => { element.textContent = error?.message || ""; };

function drawSmithGrid() {
  const resistance = $("#resistance-grid");
  const reactance = $("#reactance-grid");
  const scale = 160;
  for (const r of [0.2, 0.5, 1, 2, 5]) {
    const center = 200 + scale * r / (1 + r);
    const radius = scale / (1 + r);
    resistance.insertAdjacentHTML("beforeend", `<circle cx="${center}" cy="200" r="${radius}"/>`);
  }
  for (const x of [-5, -2, -1, -0.5, -0.2, 0.2, 0.5, 1, 2, 5]) {
    const centerX = 200 + scale;
    const centerY = 200 - scale / x;
    const radius = scale / Math.abs(x);
    reactance.insertAdjacentHTML("beforeend", `<circle class="reactance" cx="${centerX}" cy="${centerY}" r="${radius}"/>`);
  }
}

function drawMarker(gamma, magnitude) {
  const group = $("#smith-marker-group");
  const warning = $("#smith-warning");
  $("#smith-value").textContent = `Γ = ${complexText(gamma)}`;
  if (magnitude > 1) {
    group.setAttribute("visibility", "hidden");
    warning.textContent = "Carga activa: |Γ| > 1, fuera de la carta pasiva; marcador oculto.";
    return;
  }
  group.setAttribute("visibility", "visible");
  warning.textContent = "";
  const marker = $("#smith-marker");
  const halo = $(".marker-halo");
  const scale = 160;
  const x = 200 + gamma.real * scale;
  const y = 200 - gamma.imag * scale;
  marker.setAttribute("cx", x);
  marker.setAttribute("cy", y);
  halo.setAttribute("cx", x);
  halo.setAttribute("cy", y);
}

$("#load-kind").addEventListener("change", (event) => {
  const disabled = event.target.value !== "finite";
  $("#load-real").disabled = disabled;
  $("#load-imag").disabled = disabled;
});
$("#load-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError($("#load-error"));
  const kind = $("#load-kind").value;
  const impedance = kind === "finite"
    ? { real: Number($("#load-real").value), imag: Number($("#load-imag").value) }
    : { kind };
  try {
    const result = await api("/api/v1/load/analyze", {
      impedance, reference_ohms: Number($("#load-ref").value),
    });
    const gamma = result.reflection_coefficient;
    $("#gamma-out").textContent = complexText(gamma);
    $("#gamma-mag").textContent = fmt(result.magnitude);
    $("#gamma-phase").textContent = `${fmt(result.phase_degrees)}°`;
    $("#vswr-out").textContent = result.vswr_infinite ? "∞" : (
      result.vswr_defined ? fmt(result.vswr) : "No definida (|Γ| > 1)"
    );
    drawMarker(gamma, result.magnitude);
  } catch (error) { setError($("#load-error"), error); }
});

for (const letter of ["A", "B", "C", "D"]) {
  const label = document.createElement("label");
  label.innerHTML = `${letter} <span>real</span><input id="abcd-${letter}-real" type="number" step="any" value="${letter === "A" || letter === "D" ? "1" : "0"}" required><span>imaginaria</span><input id="abcd-${letter}-imag" type="number" step="any" value="0" required>`;
  $("#abcd-fields").append(label);
}
$("#abcd-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError($("#abcd-error"));
  const abcd = Object.fromEntries(["A", "B", "C", "D"].map((letter) => [
    letter, { real: Number($(`#abcd-${letter}-real`).value), imag: Number($(`#abcd-${letter}-imag`).value) },
  ]));
  try {
    const { s_parameters } = await api("/api/v1/network/abcd-to-s", {
      abcd, reference_ohms: Number($("#abcd-ref").value),
    });
    $("#s-output").replaceChildren(...Object.entries(s_parameters).map(([name, value]) => {
      const card = document.createElement("div");
      card.className = "s-card";
      const mag = Math.hypot(value.real, value.imag);
      card.innerHTML = `<span>${name}</span><strong>${complexText(value)}<br>|S| = ${fmt(mag)} · ${mag ? fmt(20 * Math.log10(mag)) : "−∞"} dB</strong>`;
      return card;
    }));
  } catch (error) { setError($("#abcd-error"), error); }
});

function addElement(topology = "series", component = "capacitor", value = "1e-9") {
  const row = document.createElement("div");
  row.className = "element-row";
  row.innerHTML = `<label>Conexión<select class="element-topology"><option value="series">Serie</option><option value="shunt">Derivación</option></select></label>
    <label>Componente<select class="element-component"><option value="resistor">Resistencia (Ω)</option><option value="inductor">Inductancia (H)</option><option value="capacitor">Capacitancia (F)</option></select></label>
    <label>Valor SI<input class="element-value" type="number" min="0" step="any" required></label>
    <button type="button" class="remove-element" aria-label="Eliminar elemento">Eliminar</button>`;
  row.querySelector(".element-topology").value = topology;
  row.querySelector(".element-component").value = component;
  row.querySelector(".element-value").value = value;
  row.querySelector(".remove-element").addEventListener("click", () => row.remove());
  $("#elements-list").append(row);
}
$("#add-element").addEventListener("click", () => addElement());
addElement();

function plotSweep(points) {
  const canvas = $("#sweep-plot");
  const context = canvas.getContext("2d");
  const width = canvas.width, height = canvas.height;
  const margin = { left: 62, right: 18, top: 20, bottom: 45 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const lower = Math.min(...points.flatMap((point) => [
    point.s_parameters.S11_db ?? -80, point.s_parameters.S21_db ?? -80,
  ]), -80);
  const minDb = Math.max(-120, Math.floor(lower / 10) * 10);
  context.clearRect(0, 0, width, height);
  context.font = "12px system-ui, sans-serif";
  context.strokeStyle = "#dce5e8";
  context.fillStyle = "#526674";
  context.lineWidth = 1;
  for (let db = minDb; db <= 0; db += 10) {
    const y = margin.top + (0 - db) / -minDb * plotHeight;
    context.beginPath(); context.moveTo(margin.left, y); context.lineTo(width - margin.right, y); context.stroke();
    context.fillText(`${db} dB`, 8, y + 4);
  }
  const minLog = Math.log10(points[0].frequency_hz);
  const maxLog = Math.log10(points.at(-1).frequency_hz);
  const xAt = (f) => margin.left + (Math.log10(f) - minLog) / (maxLog - minLog) * plotWidth;
  const yAt = (db) => margin.top + (0 - Math.max(minDb, Math.min(0, db ?? minDb))) / -minDb * plotHeight;
  const traces = [
    { key: "S11_db", color: "#d87528" }, { key: "S21_db", color: "#267da7" },
  ];
  for (const trace of traces) {
    context.strokeStyle = trace.color; context.lineWidth = 2;
    context.beginPath();
    points.forEach((point, index) => {
      const x = xAt(point.frequency_hz), y = yAt(point.s_parameters[trace.key]);
      if (index === 0) context.moveTo(x, y); else context.lineTo(x, y);
    });
    context.stroke();
  }
  context.fillStyle = "#526674";
  context.textAlign = "center";
  context.fillText(`${fmt(points[0].frequency_hz)} Hz`, margin.left + 24, height - 12);
  context.fillText(`${fmt(points.at(-1).frequency_hz)} Hz`, width - margin.right - 45, height - 12);
  context.save(); context.translate(18, height / 2); context.rotate(-Math.PI / 2);
  context.fillText("|S| (dB)", 0, 0); context.restore();
}

$("#sweep-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError($("#sweep-error"));
  const elements = [...document.querySelectorAll(".element-row")].map((row) => ({
    topology: row.querySelector(".element-topology").value,
    component: row.querySelector(".element-component").value,
    value: Number(row.querySelector(".element-value").value),
  }));
  try {
    const result = await api("/api/v1/network/sweep", {
      start_hz: Number($("#sweep-start").value),
      stop_hz: Number($("#sweep-stop").value),
      points: Number($("#sweep-points").value),
      reference_ohms: Number($("#sweep-ref").value),
      elements,
    });
    $("#sweep-results").hidden = false;
    plotSweep(result.points);
    const rows = result.points.map((point) => {
      const row = document.createElement("tr");
      row.innerHTML = `<td>${fmt(point.frequency_hz, 8)}</td><td>${point.s_parameters.S11_db === null ? "−∞" : fmt(point.s_parameters.S11_db)}</td><td>${point.s_parameters.S21_db === null ? "−∞" : fmt(point.s_parameters.S21_db)}</td>`;
      return row;
    });
    $("#sweep-table").replaceChildren(...rows);
  } catch (error) { setError($("#sweep-error"), error); }
});

let practices = [];
$("#practice-select").addEventListener("change", () => {
  const practice = practices.find((item) => item.id === $("#practice-select").value);
  $("#practice-prompt").textContent = practice?.prompt || "";
  const scalar = practice?.id === "quarter-wave";
  $("#practice-complex").hidden = scalar;
  $("#practice-scalar-label").hidden = !scalar;
});
$("#practice-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const practice = $("#practice-select").value;
  const selected = practices.find((item) => item.id === practice);
  const answer = practice === "quarter-wave"
    ? Number($("#answer-scalar").value)
    : { real: Number($("#answer-real").value), imag: Number($("#answer-imag").value) };
  try {
    const result = await api(`/api/v1/practices/${encodeURIComponent(practice)}/check`, { answer });
    const output = $("#practice-result");
    output.className = `practice-result ${result.correct ? "good" : "bad"}`;
    output.innerHTML = `<strong>${result.correct ? "Correcto" : "Todavía no"}</strong><span>${result.explanation}</span>`;
    const sessionId = sessionStorage.getItem("rfLabSession");
    if (sessionId) {
      await api(`/api/v1/sessions/${sessionId}/activities`, {
        activity_type: "practice.attempt", data: { practice_id: practice, correct: result.correct },
      });
      await api(`/api/v1/sessions/${sessionId}/results`, {
        status: "completed", data: { practice_id: practice, correct: result.correct },
      });
    }
  } catch (error) { $("#practice-result").textContent = error.message; }
});

async function initialize() {
  drawSmithGrid();
  try {
    const health = await api("/api/v1/health");
    $("#api-status").textContent = `API v1 activa · ${health.version}`;
    practices = (await api("/api/v1/practices")).practices;
    $("#practice-select").replaceChildren(...practices.map((practice) => {
      const option = document.createElement("option");
      option.value = practice.id; option.textContent = practice.title;
      return option;
    }));
    $("#practice-select").dispatchEvent(new Event("change"));
    const session = await api("/api/v1/sessions", { context: { source: "standalone-browser" } });
    sessionStorage.setItem("rfLabSession", session.session_id);
  } catch (error) {
    $("#api-status").textContent = `API no disponible: ${error.message}`;
    $("#api-status").classList.add("bad");
  }
  $("#load-form").requestSubmit();
}
initialize();
