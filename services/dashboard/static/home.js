/* Q-PRIME gateway landing page: live health badges + pipeline counters. */
"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const LABELS = {
  dashboard: "dashboard",
  simulator: "simulator",
  assistant: "assistant",
  edgex: "EdgeX",
};

function setBadge(el, ok, text) {
  el.classList.toggle("on", !!ok);
  el.classList.toggle("off", !ok);
  el.textContent = text;
}

async function refresh() {
  let health;
  try {
    health = await (await fetch("api/gateway/health")).json();
  } catch (e) {
    health = { services: {}, core: null };
  }

  const core = health.core || {};
  const coreOk = !!health.services?.core?.ok;
  setBadge($("#badge-core"), coreOk, `Core: ${coreOk ? "connected" : "unreachable"}`);
  setBadge($("#badge-store"), coreOk, `store: ${core.storage_backend || "–"}`);

  const cloudBadge = $("#badge-cloud");
  const simulated = core.cloud_mode !== "real";
  cloudBadge.className = "badge " + (coreOk ? (simulated ? "sim" : "on") : "off");
  cloudBadge.textContent = `cloud: ${coreOk ? (simulated ? "simulated" : "AWS (real)") : "–"}`;

  for (const el of $$("[data-health]")) {
    const key = el.dataset.health;
    const service = health.services?.[key];
    setBadge(el, service?.ok, service?.ok ? "online" : "offline");
    el.title = service?.detail || `${LABELS[key]} health check`;
  }

  const counts = core.counts || {};
  $("#fact-decisions").textContent = counts.decisions ?? "–";
  $("#fact-edge").textContent = counts.edge_records ?? "–";
  $("#fact-cloud").textContent = counts.cloud_sim_records ?? "–";
  $("#fact-query").textContent = core.continuum_query ? "ready" : "unavailable";

  // The EdgeX console does not tolerate sub-paths, so it is a plain link.
  const edgexCard = $("#edgex-card");
  if (edgexCard && health.edgex_url) edgexCard.href = health.edgex_url;
}

refresh();
setInterval(refresh, 5000);
