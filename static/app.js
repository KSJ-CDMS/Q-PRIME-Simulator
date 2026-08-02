"use strict";

const $ = (selector) => document.querySelector(selector);

const state = {
  catalog: [],
  enabled: {},
  seenLogId: 0,
  targetInitialized: false,
};

async function api(path, options) {
  const response = await fetch(path, Object.assign(
    { headers: { "Content-Type": "application/json" } },
    options,
  ));
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || response.statusText);
  }
  return response.json();
}

function continuousMode() {
  return $("#sim-mode").value === "continuous";
}

function syncModeUi() {
  document.querySelectorAll(".count-field").forEach((element) => {
    element.classList.toggle("hidden", continuousMode());
  });
}

function deviceCard(device) {
  const card = document.createElement("div");
  card.className = "device-card";
  card.dataset.id = device.id;
  card.innerHTML = `
    <div class="device-head">
      <span class="device-icon">${device.icon}</span>
      <span class="device-title">${device.label}</span>
      <span class="pill ${device.experiment ? "exp" : "extra"}">
        ${device.experiment ? "testbed" : "extra"}
      </span>
    </div>
    <div class="device-desc">${device.description}</div>
    <button class="settings-toggle" type="button">⚙ settings</button>
    <div class="device-settings">
      <label class="count-field">Records
        <input type="number" class="s-count" value="20" min="1" max="5000">
      </label>
      <label>Interval (ms)
        <input type="number" class="s-interval" value="800" min="50" step="50">
      </label>
      <label>Extra latency (ms)
        <input type="range" class="s-latency" min="0" max="5000" step="100" value="0">
        <span class="s-latency-v">0</span>
      </label>
      <label>Drop fields (%)
        <input type="range" class="s-drop" min="0" max="80" value="0">
        <span class="s-drop-v">0</span>
      </label>
      <label>Corrupt values (%)
        <input type="range" class="s-corrupt" min="0" max="80" value="0">
        <span class="s-corrupt-v">0</span>
      </label>
      <label>Refresh rate (ms)
        <input type="number" class="s-refresh" value="1000" min="1" step="100">
      </label>
      <label>Heartbeat events (%)
        <input type="range" class="s-lowsig" min="0" max="100" value="0">
        <span class="s-lowsig-v">0</span>
      </label>
      ${device.pii_capable ? `
        <label>Inject synthetic identities
          <input type="checkbox" class="s-pii" checked>
        </label>` : ""}
      <label>Privacy filter value
        <select class="s-privfilter">
          <option value="auto">device default${device.default_privacy_filter ? " (strict)" : ""}</option>
          <option value="strict">strict</option>
          <option value="off">off</option>
        </select>
      </label>
    </div>`;

  card.addEventListener("click", (event) => {
    if (event.target.closest(".device-settings") || event.target.closest(".settings-toggle")) return;
    state.enabled[device.id] = !state.enabled[device.id];
    card.classList.toggle("enabled", state.enabled[device.id]);
  });

  card.querySelector(".settings-toggle").addEventListener("click", (event) => {
    event.stopPropagation();
    if (!state.enabled[device.id]) {
      state.enabled[device.id] = true;
      card.classList.add("enabled");
    }
    card.querySelector(".device-settings").classList.toggle("open");
  });

  ["latency", "drop", "corrupt", "lowsig"].forEach((key) => {
    const input = card.querySelector(`.s-${key}`);
    const value = card.querySelector(`.s-${key}-v`);
    input.addEventListener("input", () => { value.textContent = input.value; });
  });
  return card;
}

function collectSpecs() {
  return state.catalog.flatMap((device) => {
    if (!state.enabled[device.id]) return [];
    const card = document.querySelector(`.device-card[data-id="${device.id}"]`);
    const privacyFilter = card.querySelector(".s-privfilter").value;
    return [{
      id: device.id,
      count: continuousMode() ? null : Number(card.querySelector(".s-count").value) || 20,
      interval_ms: Number(card.querySelector(".s-interval").value) || 800,
      extra_latency_ms: Number(card.querySelector(".s-latency").value) || 0,
      drop_field_pct: Number(card.querySelector(".s-drop").value) || 0,
      corrupt_pct: Number(card.querySelector(".s-corrupt").value) || 0,
      refresh_rate_ms: Number(card.querySelector(".s-refresh").value) || 1000,
      low_significance_pct: Number(card.querySelector(".s-lowsig").value) || 0,
      inject_pii: device.pii_capable ? card.querySelector(".s-pii").checked : false,
      privacy_filter: privacyFilter === "auto" ? null : privacyFilter === "strict",
    }];
  });
}

function renderLog(entries) {
  const log = $("#sim-log");
  for (const entry of entries) {
    if (entry.id <= state.seenLogId) continue;
    const line = document.createElement("div");
    line.className = `log-line ${entry.kind}`;
    const timestamp = new Date(entry.ts_ms).toLocaleTimeString();
    line.textContent = `${timestamp}  ${entry.message}`;
    log.appendChild(line);
    state.seenLogId = Math.max(state.seenLogId, entry.id);
  }
  while (log.children.length > 400) log.removeChild(log.firstChild);
  log.scrollTop = log.scrollHeight;
}

function renderStatus(status) {
  const configuredTarget = status.target_url || status.default_target_url;
  const badge = $("#badge-target");
  badge.className = `badge ${configuredTarget ? "on" : "off"}`;
  badge.textContent = `Destination: ${configuredTarget ? "configured" : "not configured"}`;
  badge.title = configuredTarget || "Set SIM_TARGET_URL or enter a URL below";

  if (!state.targetInitialized && status.default_target_url) {
    $("#target-url").value = status.default_target_url;
    state.targetInitialized = true;
  }

  const dashboardLink = $("#dashboard-link");
  dashboardLink.classList.toggle("hidden", !status.dashboard_url);
  if (status.dashboard_url) dashboardLink.href = status.dashboard_url;

  $("#stat-sent").textContent = status.sent;
  $("#stat-failed").textContent = status.failed;
  $("#stat-attempted").textContent = status.attempted;

  const streaming = status.total == null;
  const percent = streaming
    ? (status.running ? 100 : 0)
    : (status.total ? Math.min(100, Math.round((100 * status.attempted) / status.total)) : 0);
  $("#progress-bar").style.width = `${percent}%`;
  $("#progress-bar").classList.toggle("streaming", streaming && status.running);

  if (status.stopping) {
    $("#progress-text").textContent = `stopping · ${status.sent} delivered · ${status.failed} failed`;
  } else if (status.running) {
    $("#progress-text").textContent = streaming
      ? `${status.sent} delivered · ${status.failed} failed · ${status.rate_per_s} records/s`
      : `${status.attempted}/${status.total} attempted · ${status.failed} failed`;
  } else if (status.attempted) {
    $("#progress-text").textContent = `finished · ${status.sent} delivered · ${status.failed} failed`;
  } else {
    $("#progress-text").textContent = "idle";
  }

  $("#btn-simulate").disabled = status.running;
  $("#btn-stop").disabled = !status.running || status.stopping;
  renderLog(status.log || []);
}

$("#sim-mode").addEventListener("change", syncModeUi);

$("#btn-simulate").addEventListener("click", async () => {
  const devices = collectSpecs();
  if (!devices.length) {
    alert("Select at least one device first.");
    return;
  }
  const targetUrl = $("#target-url").value.trim();
  if (!targetUrl) {
    alert("Enter the complete destination URL.");
    return;
  }

  try {
    await api("/api/simulate", {
      method: "POST",
      body: JSON.stringify({
        devices,
        target_url: targetUrl,
        continuous: continuousMode(),
      }),
    });
    $("#sim-log").innerHTML = "";
    $("#btn-simulate").disabled = true;
    $("#btn-stop").disabled = false;
  } catch (error) {
    alert(error.message);
  }
});

$("#btn-stop").addEventListener("click", async () => {
  await api("/api/stop", { method: "POST" }).catch(() => {});
});

async function poll() {
  try {
    renderStatus(await api("/api/status"));
  } catch (_) {
    // The local simulator may be restarting; the next poll will recover.
  }
  setTimeout(poll, 1000);
}

(async function initialize() {
  const catalog = await api("/api/catalog");
  state.catalog = catalog.devices;
  state.catalog.forEach((device) => $("#device-grid").appendChild(deviceCard(device)));
  syncModeUi();
  poll();
})();
