/* Q-PRIME Simulator UI */
"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const state = {
  catalog: [],
  enabled: {},        // id -> bool
  settings: {},       // id -> per-device settings
  config: null,       // core runtime config
  placements: { edge: 0, cloud: 0, both: 0 },
  seenLogTs: 0,
};

/* ---------------------------------------------------------------- helpers */
/* Base path of this UI. It is served both at the root (direct port) and
   under the Q-PRIME gateway (http://localhost:8080/simulator/), so every
   request is made relative to wherever the page itself lives. */
const BASE = location.pathname.replace(/[^/]*$/, "");
const url = (path) => BASE + String(path).replace(/^\//, "");

/* The Home link only makes sense behind the Q-PRIME gateway. */
if (BASE === "/") $("#home-link")?.remove();

/* The results dashboard: "../dashboard/" behind the Q-PRIME gateway, its own
   port when this page is opened directly. */
const dashUrl = BASE === "/" ? `${location.protocol}//${location.hostname}:8080/dashboard/` : "../dashboard/";
$("#dashboard-link").href = dashUrl;
$("#dashboard-link2").href = dashUrl;

async function api(path, opts) {
  const r = await fetch(url(path), Object.assign({ headers: { "Content-Type": "application/json" } }, opts));
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r.json();
}

const SAATY = [
  [9, "9 — extremely more important"], [7, "7 — very strongly more"], [5, "5 — strongly more"],
  [3, "3 — moderately more"], [1, "1 — equally important"],
  [1 / 3, "1/3 — moderately less"], [1 / 5, "1/5 — strongly less"],
  [1 / 7, "1/7 — very strongly less"], [1 / 9, "1/9 — extremely less"],
];

/* ----------------------------------------------------------------- devices */
function deviceCard(dev) {
  const card = document.createElement("div");
  card.className = "device-card";
  card.dataset.id = dev.id;
  card.innerHTML = `
    <div class="device-head">
      <span class="device-icon">${dev.icon}</span>
      <span class="device-title">${dev.label}</span>
      <span class="pill ${dev.experiment ? "exp" : "extra"}">${dev.experiment ? "experiment" : "extra"}</span>
    </div>
    <div class="device-desc">${dev.description}</div>
    <button class="settings-toggle" type="button">⚙ settings</button>
    <div class="device-settings">
      <label class="count-field">Records <input type="number" class="s-count" value="20" min="1" max="5000"></label>
      <label>Interval (ms) <input type="number" class="s-interval" value="800" min="50" step="50"></label>
      <label>Extra latency (ms) — hurts timeliness <input type="range" class="s-latency" min="0" max="5000" step="100" value="0"><span class="s-latency-v">0</span></label>
      <label>Drop fields (%) — hurts completeness <input type="range" class="s-drop" min="0" max="80" value="0"><span class="s-drop-v">0</span></label>
      <label>Corrupt values (%) — hurts correctness <input type="range" class="s-corrupt" min="0" max="80" value="0"><span class="s-corrupt-v">0</span></label>
      <label>Refresh rate (ms) — affects resolution <input type="number" class="s-refresh" value="1000" min="1" step="100"></label>
      <label>Heartbeat events (%) — hurts significance <input type="range" class="s-lowsig" min="0" max="100" value="0"><span class="s-lowsig-v">0</span></label>
      ${dev.pii_capable ? `<label>Inject PII identities <input type="checkbox" class="s-pii" checked></label>` : ""}
      <label>Privacy filter
        <select class="s-privfilter">
          <option value="auto">device default${dev.default_privacy_filter ? " (strict)" : ""}</option>
          <option value="strict">strict (force Edge)</option>
          <option value="off">off</option>
        </select>
      </label>
    </div>`;

  card.addEventListener("click", (e) => {
    if (e.target.closest(".device-settings") || e.target.closest(".settings-toggle")) return;
    state.enabled[dev.id] = !state.enabled[dev.id];
    card.classList.toggle("enabled", state.enabled[dev.id]);
  });
  card.querySelector(".settings-toggle").addEventListener("click", (e) => {
    e.stopPropagation();
    if (!state.enabled[dev.id]) { state.enabled[dev.id] = true; card.classList.add("enabled"); }
    card.querySelector(".device-settings").classList.toggle("open");
  });
  ["latency", "drop", "corrupt", "lowsig"].forEach((k) => {
    const input = card.querySelector(`.s-${k}`);
    const label = card.querySelector(`.s-${k}-v`);
    input.addEventListener("input", () => (label.textContent = input.value));
  });
  return card;
}

function collectSpecs() {
  const specs = [];
  for (const dev of state.catalog) {
    if (!state.enabled[dev.id]) continue;
    const card = document.querySelector(`.device-card[data-id="${dev.id}"]`);
    const pf = card.querySelector(".s-privfilter").value;
    specs.push({
      id: dev.id,
      count: continuousMode() ? null : +card.querySelector(".s-count").value || 20,
      interval_ms: +card.querySelector(".s-interval").value || 800,
      extra_latency_ms: +card.querySelector(".s-latency").value || 0,
      drop_field_pct: +card.querySelector(".s-drop").value || 0,
      corrupt_pct: +card.querySelector(".s-corrupt").value || 0,
      refresh_rate_ms: +card.querySelector(".s-refresh").value || 1000,
      low_significance_pct: +card.querySelector(".s-lowsig").value || 0,
      inject_pii: dev.pii_capable ? card.querySelector(".s-pii").checked : false,
      privacy_filter: pf === "auto" ? null : pf === "strict",
    });
  }
  return specs;
}

/* ----------------------------------------------------------------- weights */
function fillPerSensorTable() {
  const tbody = $("#per-sensor-table tbody");
  tbody.innerHTML = "";
  const cw = state.config.criteria_weights || {};
  const pw = state.config.privacy_weights || {};
  for (const key of Object.keys(cw)) {
    const w = cw[key];
    const tr = document.createElement("tr");
    tr.dataset.key = key;
    tr.innerHTML = `
      <td>${key}</td>
      <td><input class="cw-t" type="number" step="0.05" min="0" max="1" value="${w.temporal}"></td>
      <td><input class="cw-s" type="number" step="0.05" min="0" max="1" value="${w.spatial}"></td>
      <td><input class="cw-p" type="number" step="0.05" min="0" max="1" value="${w.privacy}"></td>
      <td><input class="pw" type="number" step="0.05" min="0" max="1" value="${pw[key] ?? 0}"></td>`;
    tbody.appendChild(tr);
  }
}

let activeMode = "per_sensor";
$$("#weight-tabs .tab").forEach((tab) =>
  tab.addEventListener("click", () => {
    $$("#weight-tabs .tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    activeMode = tab.dataset.mode;
    $$(".mode-pane").forEach((p) => p.classList.add("hidden"));
    $(`#mode-${activeMode}`).classList.remove("hidden");
    if (activeMode === "global_ahp") updateAhpPreview();
  })
);

["w-temporal", "w-spatial", "w-privacy"].forEach((id) => {
  $(`#${id}`).addEventListener("input", () => {
    const t = +$("#w-temporal").value, s = +$("#w-spatial").value, p = +$("#w-privacy").value;
    const sum = t + s + p || 1;
    $("#w-temporal-val").textContent = (t / sum).toFixed(2);
    $("#w-spatial-val").textContent = (s / sum).toFixed(2);
    $("#w-privacy-val").textContent = (p / sum).toFixed(2);
  });
});

/* AHP */
let ahpChart = null;
function fillSaaty() {
  ["ahp-ts", "ahp-tp", "ahp-sp"].forEach((id) => {
    const sel = $(`#${id}`);
    sel.innerHTML = SAATY.map(([v, l]) => `<option value="${v}" ${v === 1 ? "selected" : ""}>${l}</option>`).join("");
    sel.addEventListener("change", updateAhpPreview);
  });
}

async function updateAhpPreview() {
  try {
    const res = await api("/core/api/config/ahp", {
      method: "POST",
      body: JSON.stringify({
        judgements: {
          temporal_vs_spatial: +$("#ahp-ts").value,
          temporal_vs_privacy: +$("#ahp-tp").value,
          spatial_vs_privacy: +$("#ahp-sp").value,
        },
      }),
    });
    $("#ahp-w-t").textContent = res.weights.temporal.toFixed(3);
    $("#ahp-w-s").textContent = res.weights.spatial.toFixed(3);
    $("#ahp-w-p").textContent = res.weights.privacy.toFixed(3);
    const crEl = $("#ahp-cr");
    crEl.textContent = res.consistency_ratio.toFixed(4);
    crEl.className = res.consistent ? "ok" : "bad";
    $("#ahp-cr-flag").textContent = res.consistent ? "✓ consistent" : "⚠ inconsistent";

    const data = [res.weights.temporal, res.weights.spatial, res.weights.privacy];
    if (!ahpChart) {
      ahpChart = new Chart($("#ahp-chart"), {
        type: "bar",
        data: {
          labels: ["Temporal", "Content", "Privacy"],
          datasets: [{ data, backgroundColor: ["#4f8cff", "#2fbf71", "#7c5cff"] }],
        },
        options: {
          indexAxis: "y", plugins: { legend: { display: false } },
          scales: { x: { min: 0, max: 1, grid: { color: "#2a3a58" }, ticks: { color: "#93a4c3" } }, y: { ticks: { color: "#e8eefc" } } },
        },
      });
    } else {
      ahpChart.data.datasets[0].data = data;
      ahpChart.update();
    }
  } catch (e) { console.warn("AHP preview failed:", e); }
}

/* Apply weights */
$("#apply-weights").addEventListener("click", async () => {
  const status = $("#apply-status");
  status.textContent = "applying…"; status.style.color = "";
  try {
    const patch = {
      privacy_floor: +$("#privacy-floor").value || 0,
      strict_privacy_all_pii: $("#strict-all-pii").checked,
      sla_mode: $("#sla-mode").value,
    };
    if (activeMode === "per_sensor") {
      patch.weight_mode = "per_sensor";
      const cw = {}, pw = {};
      $$("#per-sensor-table tbody tr").forEach((tr) => {
        cw[tr.dataset.key] = {
          temporal: +tr.querySelector(".cw-t").value,
          spatial: +tr.querySelector(".cw-s").value,
          privacy: +tr.querySelector(".cw-p").value,
        };
        pw[tr.dataset.key] = +tr.querySelector(".pw").value;
      });
      patch.criteria_weights = cw;
      patch.privacy_weights = pw;
    } else if (activeMode === "global_direct") {
      patch.weight_mode = "global_direct";
      const t = +$("#w-temporal").value, s = +$("#w-spatial").value, p = +$("#w-privacy").value;
      const sum = t + s + p || 1;
      patch.global_criteria_weights = { temporal: t / sum, spatial: s / sum, privacy: p / sum };
    } else {
      // AHP: apply matrix through the dedicated endpoint
      await api("/core/api/config/ahp", {
        method: "POST",
        body: JSON.stringify({
          judgements: {
            temporal_vs_spatial: +$("#ahp-ts").value,
            temporal_vs_privacy: +$("#ahp-tp").value,
            spatial_vs_privacy: +$("#ahp-sp").value,
          },
          apply: true,
        }),
      });
    }
    await api("/core/api/config", { method: "PUT", body: JSON.stringify(patch) });
    status.textContent = "✓ applied to live pipeline";
    status.style.color = "var(--green)";
  } catch (e) {
    status.textContent = "✗ " + e.message;
    status.style.color = "var(--red)";
  }
});

/* ---------------------------------------------------------------- simulate */
let placementChart = null;
function renderPlacements() {
  const d = [state.placements.edge, state.placements.cloud, state.placements.both];
  if (!placementChart) {
    placementChart = new Chart($("#placement-chart"), {
      type: "doughnut",
      data: {
        labels: ["Edge", "Cloud", "Both"],
        datasets: [{ data: d, backgroundColor: ["#2fbf71", "#4f8cff", "#f5a623"], borderColor: "#161f30" }],
      },
      options: { plugins: { legend: { labels: { color: "#e8eefc" } } } },
    });
  } else {
    placementChart.data.datasets[0].data = d;
    placementChart.update();
  }
}

/* Continuous is the default: devices stream until Stop is pressed. */
function continuousMode() {
  return ($("#sim-mode")?.value || "continuous") === "continuous";
}

function syncModeUi() {
  const streaming = continuousMode();
  document.querySelectorAll(".count-field").forEach((el) => {
    el.classList.toggle("hidden", streaming);
  });
}

$("#sim-mode")?.addEventListener("change", syncModeUi);

$("#btn-simulate").addEventListener("click", async () => {
  const specs = collectSpecs();
  if (!specs.length) { alert("Select at least one device first."); return; }
  try {
    await api("/api/simulate", {
      method: "POST",
      body: JSON.stringify({
        devices: specs,
        target: $("#sim-target").value,
        continuous: continuousMode(),
      }),
    });
    state.placements = { edge: 0, cloud: 0, both: 0 };
    renderPlacements();
    $("#btn-simulate").disabled = true;
    $("#btn-stop").disabled = false;
  } catch (e) { alert(e.message); }
});

$("#btn-stop").addEventListener("click", async () => {
  await api("/api/stop", { method: "POST" }).catch(() => {});
});

$("#btn-reset").addEventListener("click", async () => {
  if (!confirm("Clear ALL stored records and decisions in Q-PRIME?")) return;
  await api("/core/api/admin/reset", { method: "POST" }).catch((e) => alert(e.message));
  state.placements = { edge: 0, cloud: 0, both: 0 };
  renderPlacements();
});

/* ------------------------------------------------------------------- poll */
function renderLog(entries) {
  const logEl = $("#sim-log");
  for (const e of entries) {
    if (e.ts_ms <= state.seenLogTs) continue;
    const line = document.createElement("div");
    line.className = `log-line ${e.kind}`;
    const t = new Date(e.ts_ms).toLocaleTimeString();
    line.innerHTML = `<span class="t">${t}</span>${e.message}`;
    logEl.appendChild(line);
    if (e.kind === "decision" && e.decision) {
      const k = e.decision.toLowerCase();
      if (state.placements[k] !== undefined) state.placements[k] += 1;
    }
  }
  if (entries.length) state.seenLogTs = Math.max(state.seenLogTs, ...entries.map((e) => e.ts_ms));
  while (logEl.children.length > 400) logEl.removeChild(logEl.firstChild);
  logEl.scrollTop = logEl.scrollHeight;
}

async function poll() {
  try {
    const st = await api("/api/status");
    $("#badge-core").className = `badge ${st.core_connected ? "on" : "off"}`;
    $("#badge-core").textContent = `Core: ${st.core_connected ? "connected" : "offline"}`;
    $("#badge-edgex").className = `badge ${st.edgex_connected ? "on" : "off"}`;
    $("#badge-edgex").textContent = `EdgeX: ${st.edgex_connected ? "connected" : "offline"}`;
    if (st.core && st.core.cloud_mode) {
      const real = st.core.cloud_mode === "real";
      $("#badge-cloud").className = `badge ${real ? "on" : "sim"}`;
      $("#badge-cloud").textContent = `Cloud: ${real ? "AWS (real)" : "simulated"}`;
    }
    const streaming = st.total == null;
    const pct = streaming ? (st.running ? 100 : 0)
                          : (st.total ? Math.min(100, Math.round((100 * st.sent) / st.total)) : 0);
    $("#progress-bar").style.width = pct + "%";
    $("#progress-bar").classList.toggle("streaming", streaming && st.running);
    if (st.running) {
      $("#progress-text").textContent = streaming
        ? `${st.sent} records sent · ${st.rate_per_s} rec/s (${st.target})`
        : `${st.sent}/${st.total} records (${st.target})`;
    } else if (st.sent) {
      $("#progress-text").textContent = streaming
        ? `stopped — ${st.sent} records sent`
        : `done — ${st.sent}/${st.total} records sent`;
    } else {
      $("#progress-text").textContent = "idle";
    }
    $("#btn-simulate").disabled = st.running;
    $("#btn-stop").disabled = !st.running;
    renderLog(st.log || []);

    // In EdgeX mode decisions happen downstream; count them from core records.
    if (st.target === "edgex") {
      const sum = await api("/core/api/metrics/summary?limit=2000").catch(() => null);
      if (sum) {
        state.placements = {
          edge: sum.placements.edge, cloud: sum.placements.cloud, both: sum.placements.both,
        };
      }
    }
    renderPlacements();
  } catch (e) { /* backend restarting */ }
  setTimeout(poll, 1500);
}

/* ------------------------------------------------------------------- init */
(async function init() {
  const cat = await api("/api/catalog");
  state.catalog = cat.devices;
  const grid = $("#device-grid");
  state.catalog.forEach((dev) => grid.appendChild(deviceCard(dev)));
  syncModeUi();

  try {
    state.config = await api("/core/api/config");
    fillPerSensorTable();
    $("#privacy-floor").value = state.config.privacy_floor ?? 0;
    $("#strict-all-pii").checked = !!state.config.strict_privacy_all_pii;
    $("#sla-mode").value = state.config.sla_mode || "full";
  } catch (e) { console.warn("config load failed", e); }

  fillSaaty();
  renderPlacements();
  poll();
})();
