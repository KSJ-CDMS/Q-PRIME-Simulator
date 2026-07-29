/* Q-PRIME Results Dashboard */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);

const COLORS = {
  edge: "#2fbf71", cloud: "#4f8cff", both: "#f5a623",
  timeliness: "#4f8cff", completeness: "#2fbf71", correctness: "#f5a623",
  resolution: "#e5484d", significance: "#7c5cff",
  text: "#e8eefc", muted: "#93a4c3", grid: "#2a3a58",
};
Chart.defaults.color = COLORS.muted;
Chart.defaults.borderColor = COLORS.grid;

const charts = {};
function upsertChart(id, cfg) {
  if (charts[id]) {
    charts[id].data = cfg.data;
    charts[id].update("none");
  } else {
    charts[id] = new Chart($(`#${id}`), cfg);
  }
}

/* Base path of this UI. It is served both at the root (direct port) and
   under the Q-PRIME gateway (http://localhost:8080/dashboard/), so every
   request is made relative to wherever the page itself lives. */
const BASE = location.pathname.replace(/[^/]*$/, "");
const url = (path) => BASE + String(path).replace(/^\//, "");

/* The Home link only makes sense behind the Q-PRIME gateway. */
if (BASE === "/") $("#home-link")?.remove();

/* Sibling UI: "../<name>/" behind the Q-PRIME gateway, its own port when
   this page is opened directly. */
function siblingUrl(name, port) {
  return BASE === "/" ? `${location.protocol}//${location.hostname}:${port}` : `../${name}/`;
}

async function api(path, opts) {
  const r = await fetch(url(path), Object.assign({ headers: { "Content-Type": "application/json" } }, opts));
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  return r.json();
}

/* ------------------------------------------------------------------- tabs */
$$("#main-tabs .tab").forEach((tab) =>
  tab.addEventListener("click", () => {
    $$("#main-tabs .tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    $$(".tabpane").forEach((p) => p.classList.add("hidden"));
    $(`#tab-${tab.dataset.tab}`).classList.remove("hidden");
  })
);

function card(k, v, cls = "") {
  return `<div class="card"><div class="k">${k}</div><div class="v ${cls}">${v}</div></div>`;
}

/* ---------------------------------------------------------------- refresh */
async function refresh() {
  let sum, ts;
  try {
    [sum, ts] = await Promise.all([
      api("/core/api/metrics/summary"),
      api("/core/api/metrics/timeseries?bucket_ms=5000"),
    ]);
    $("#badge-core").className = "badge on";
    $("#badge-core").textContent = "Core: connected";
  } catch (e) {
    $("#badge-core").className = "badge off";
    $("#badge-core").textContent = "Core: offline";
    setTimeout(refresh, 3000);
    return;
  }

  $("#badge-backend").textContent = `store: ${sum.storage_backend}`;
  $("#badge-backend").className = "badge " + (sum.storage_backend === "mongodb" ? "on" : "sim");
  $("#badge-cloud").textContent = `cloud: ${sum.cloud_mode}`;
  $("#badge-cloud").className = "badge " + (sum.cloud_mode === "real" ? "on" : "sim");

  /* ---- overview ---- */
  $("#overview-cards").innerHTML =
    card("Records processed", sum.total) +
    card("Stored at Edge", sum.placements.edge, "green") +
    card("Sent to Cloud" + (sum.cloud_mode === "simulated" ? " (simulated)" : ""), sum.placements.cloud, "blue") +
    card("Both tiers", sum.placements.both, "amber") +
    card("PII records", sum.pii_records) +
    card("PII leaked to cloud", sum.pii_leaked_to_cloud, sum.pii_leaked_to_cloud > 0 ? "red" : "green");

  const devs = sum.devices || [];
  upsertChart("chart-device-placement", {
    type: "bar",
    data: {
      labels: devs.map((d) => d.device_name),
      datasets: [
        { label: "Edge", data: devs.map((d) => d.edge), backgroundColor: COLORS.edge, stack: "s" },
        { label: "Cloud", data: devs.map((d) => d.cloud), backgroundColor: COLORS.cloud, stack: "s" },
        { label: "Both", data: devs.map((d) => d.both), backgroundColor: COLORS.both, stack: "s" },
      ],
    },
    options: { responsive: true, scales: { x: { stacked: true }, y: { stacked: true } } },
  });

  upsertChart("chart-placement-pie", {
    type: "doughnut",
    data: {
      labels: ["Edge", "Cloud", "Both"],
      datasets: [{
        data: [sum.placements.edge, sum.placements.cloud, sum.placements.both],
        backgroundColor: [COLORS.edge, COLORS.cloud, COLORS.both], borderColor: "#161f30",
      }],
    },
  });

  const series = ts.series || [];
  const labels = series.map((b) => new Date(b.t).toLocaleTimeString());
  upsertChart("chart-placement-ts", {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "Edge", data: series.map((b) => b.edge), borderColor: COLORS.edge, backgroundColor: COLORS.edge, tension: 0.3 },
        { label: "Cloud", data: series.map((b) => b.cloud), borderColor: COLORS.cloud, backgroundColor: COLORS.cloud, tension: 0.3 },
        { label: "Both", data: series.map((b) => b.both), borderColor: COLORS.both, backgroundColor: COLORS.both, tension: 0.3 },
      ],
    },
    options: { scales: { y: { beginAtZero: true, title: { display: true, text: "records / 5s" } } } },
  });

  /* ---- QoC ---- */
  const factors = ["timeliness", "completeness", "correctness", "resolution", "significance"];
  upsertChart("chart-qoc-ts", {
    type: "line",
    data: {
      labels,
      datasets: factors.map((f) => ({
        label: f, data: series.map((b) => b.qoc[f]),
        borderColor: COLORS[f], backgroundColor: COLORS[f], tension: 0.3, spanGaps: true,
      })),
    },
    options: { scales: { y: { min: 0, max: 1.05, title: { display: true, text: "score" } } } },
  });

  upsertChart("chart-qoc-device", {
    type: "bar",
    data: {
      labels: devs.map((d) => d.device_name),
      datasets: factors.map((f) => ({
        label: f, data: devs.map((d) => d.avg_qoc[f]), backgroundColor: COLORS[f],
      })),
    },
    options: { scales: { y: { min: 0, max: 1.05 } } },
  });

  /* ---- decisions ---- */
  try {
    const rec = await api("/core/api/records?limit=150");
    const rows = rec.records || [];
    upsertChart("chart-scores", {
      type: "line",
      data: {
        labels: rows.map((r) => new Date(r.ingested_at_ms).toLocaleTimeString()),
        datasets: [
          { label: "S_edge", data: rows.map((r) => r.score_edge), borderColor: COLORS.edge, backgroundColor: COLORS.edge, tension: .25, spanGaps: true },
          { label: "S_cloud", data: rows.map((r) => r.score_cloud), borderColor: COLORS.cloud, backgroundColor: COLORS.cloud, tension: .25, spanGaps: true },
        ],
      },
      options: { scales: { y: { beginAtZero: true, title: { display: true, text: "layer score" } } } },
    });

    const tbody = $("#decisions-table tbody");
    tbody.innerHTML = rows.slice(-60).reverse().map((r) => {
      const w = r.weights ? `${r.weights.temporal}/${r.weights.spatial}/${r.weights.privacy}` : "— (strict)";
      const cls = `decision-${(r.decision || "").toLowerCase()}`;
      const cloudNote = r.decision !== "Edge" && r.cloud_mode === "simulated" ? " ☁sim" : "";
      return `<tr>
        <td>${new Date(r.ingested_at_ms).toLocaleTimeString()}</td>
        <td>${r.device_name || ""}</td>
        <td class="${cls}">${r.decision}${cloudNote}</td>
        <td>${r.score_edge ?? "—"}</td><td>${r.score_cloud ?? "—"}</td>
        <td>${w}</td>
        <td>${r.pii_detected ? "⚠️" : ""}</td>
        <td>${r.reason || ""}</td>
        <td>${r.source || ""}</td>
      </tr>`;
    }).join("");
  } catch (e) { /* ignore */ }

  /* ---- privacy ---- */
  $("#privacy-cards").innerHTML =
    card("PII records", sum.pii_records) +
    card("PII leaked to cloud", sum.pii_leaked_to_cloud, sum.pii_leaked_to_cloud > 0 ? "red" : "green") +
    card("Leak rate", sum.pii_records ? ((100 * sum.pii_leaked_to_cloud) / sum.pii_records).toFixed(1) + "%" : "—") +
    card("Cloud mode", sum.cloud_mode, sum.cloud_mode === "real" ? "blue" : "amber");

  upsertChart("chart-pii", {
    type: "bar",
    data: {
      labels: devs.map((d) => d.device_name),
      datasets: [
        { label: "PII records", data: devs.map((d) => d.pii), backgroundColor: COLORS.both },
        { label: "Leaked to cloud", data: devs.map((d) => d.pii_leaked), backgroundColor: "#e5484d" },
      ],
    },
  });

  upsertChart("chart-privacy-weights", {
    type: "bar",
    data: {
      labels: devs.map((d) => d.device_name),
      datasets: [{ label: "privacy weight P", data: devs.map((d) => d.privacy_weight), backgroundColor: "#7c5cff" }],
    },
    options: { scales: { y: { min: 0, max: 1 } } },
  });

  /* ---- performance ---- */
  $("#perf-cards").innerHTML =
    card("Mean processing / record", (sum.processing_ms.mean ?? "—") + " ms") +
    card("p50", (sum.processing_ms.p50 ?? "—") + " ms") +
    card("p95", (sum.processing_ms.p95 ?? "—") + " ms") +
    card("Throughput (est.)", sum.processing_ms.mean ? Math.round(1000 / sum.processing_ms.mean) + " rec/s" : "—", "blue") +
    card("Mean ingest latency", (sum.ingest_latency_ms.mean ?? "—") + " ms");

  try {
    const rec = await api("/core/api/records?limit=200");
    const rows = rec.records || [];
    upsertChart("chart-proc", {
      type: "line",
      data: {
        labels: rows.map((r) => new Date(r.ingested_at_ms).toLocaleTimeString()),
        datasets: [{ label: "processing ms", data: rows.map((r) => r.processing_ms), borderColor: COLORS.cloud, backgroundColor: COLORS.cloud, tension: .25 }],
      },
      options: { scales: { y: { beginAtZero: true } } },
    });
  } catch (e) { /* ignore */ }

  setTimeout(refresh, 2500);
}

/* ------------------------------------------------------------ sensitivity */
["sens-t", "sens-s", "sens-p"].forEach((id) => {
  $(`#${id}`).addEventListener("input", () => {
    const t = +$("#sens-t").value, s = +$("#sens-s").value, p = +$("#sens-p").value;
    const sumv = t + s + p || 1;
    $("#sens-t-v").textContent = (t / sumv).toFixed(2);
    $("#sens-s-v").textContent = (s / sumv).toFixed(2);
    $("#sens-p-v").textContent = (p / sumv).toFixed(2);
  });
});

$("#sens-run").addEventListener("click", async () => {
  const t = +$("#sens-t").value, s = +$("#sens-s").value, p = +$("#sens-p").value;
  const sumv = t + s + p || 1;
  try {
    const res = await api("/core/api/analysis/replay", {
      method: "POST",
      body: JSON.stringify({
        weights: { temporal: t / sumv, spatial: s / sumv, privacy: p / sumv },
        privacy_floor: +$("#sens-floor").value || 0,
        strict_privacy_all_pii: $("#sens-strict").checked,
      }),
    });
    const orig = await api("/core/api/metrics/summary");
    $("#sens-cards").innerHTML =
      card("Replayed records", res.total) +
      card("Placements changed", res.changed_vs_original, res.changed_vs_original ? "amber" : "green") +
      card("PII leaks (replayed)", res.pii_leaked_to_cloud, res.pii_leaked_to_cloud > 0 ? "red" : "green") +
      card("Weights T/C/P", `${res.weights.temporal} / ${res.weights.spatial} / ${res.weights.privacy}`);

    upsertChart("chart-sens-compare", {
      type: "bar",
      data: {
        labels: ["Edge", "Cloud", "Both"],
        datasets: [
          { label: "Original", data: [orig.placements.edge, orig.placements.cloud, orig.placements.both], backgroundColor: COLORS.muted },
          { label: "Replayed", data: [res.placements.edge, res.placements.cloud, res.placements.both], backgroundColor: COLORS.cloud },
        ],
      },
    });

    const devNames = Object.keys(res.per_device);
    upsertChart("chart-sens-device", {
      type: "bar",
      data: {
        labels: devNames,
        datasets: [
          { label: "Edge", data: devNames.map((d) => res.per_device[d].edge), backgroundColor: COLORS.edge, stack: "s" },
          { label: "Cloud", data: devNames.map((d) => res.per_device[d].cloud), backgroundColor: COLORS.cloud, stack: "s" },
          { label: "Both", data: devNames.map((d) => res.per_device[d].both), backgroundColor: COLORS.both, stack: "s" },
        ],
      },
      options: { scales: { x: { stacked: true }, y: { stacked: true } } },
    });
  } catch (e) { alert(e.message); }
});

$("#btn-reset").addEventListener("click", async () => {
  if (!confirm("Clear ALL stored records and decisions?")) return;
  await api("/core/api/admin/reset", { method: "POST" }).catch((e) => alert(e.message));
});

/* -------------------------------------------------------------------- init */
(async function init() {
  try {
    const cfg = await api("/api/ui-config");
    $("#sim-link").href = cfg.simulator_url || siblingUrl("simulator", 8090);
  } catch (e) {
    $("#sim-link").href = siblingUrl("simulator", 8090);
  }
  refresh();
})();
