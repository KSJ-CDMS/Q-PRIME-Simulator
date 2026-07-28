# Q-PRIME

**A Quality- and Privacy-Aware Edge–Cloud Continuum Framework for Internet of Things Applications**

[![Docker](https://img.shields.io/badge/docker-one--command%20deploy-2496ED?logo=docker&logoColor=white)](#-quick-start)
[![EdgeX Foundry](https://img.shields.io/badge/EdgeX%20Foundry-3.1%20Napa-blueviolet)](https://www.edgexfoundry.org/)
[![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)](#)
[![Tests](https://img.shields.io/badge/tests-29%20passing-2fbf71)](#-reproducing-the-papers-results)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Q-PRIME decides — per record, in real time — whether IoT data should be stored at the **edge** or in the **cloud**, by scoring each record on five Quality-of-Context (QoC) factors (*timeliness, completeness, correctness, resolution, significance*) and combining them with **privacy awareness** through criteria weights that can be set directly or derived from an **AHP pairwise comparison matrix**.

This repository is the research software release accompanying the paper:

> K. S. Jagarlamudi *et al.*, “A Quality- and Privacy-Aware Edge–Cloud Continuum Framework for Internet of Things Applications”, *IEEE Access* (under review), 2026.

![Q-PRIME architecture](docs/images/architecture.svg)

---

## ✨ What you get

One `docker compose up` brings up the **complete pipeline used in the paper**:

| Component | URL | What it does |
|---|---|---|
| 📊 **Results Dashboard** (application service) | <http://localhost:8080> | Live, clickable analytics: placements, QoC factors, decision scores, privacy leakage, weight-sensitivity replay, performance, CSV export |
| 🕹️ **Device Simulator** | <http://localhost:8090> | Pick devices (the paper's testbed + extras), shape their QoC, set weights directly or via AHP, click **Simulate** |
| ⚙️ **Q-PRIME Core** (processing service) | <http://localhost:5005> | QoC evaluation → placement decision → tiered storage + decision log (REST API) |
| 🧩 **EdgeX Foundry UI** | <http://localhost:4000> | Manage devices, profiles, and the rules engine of the underlying EdgeX 3.1 platform |
| 🗄️ MongoDB (edge store) | `localhost:27017` | Edge tier storage, exactly as in the paper's deployment |
| 📡 Mosquitto (MQTT) | `localhost:1883` | Entry point for real devices publishing over MQTT |

<p align="center">
  <img src="docs/images/dashboard_overview.png" width="49%" alt="Results dashboard overview">
  <img src="docs/images/simulator_devices.png" width="49%" alt="Device simulator">
</p>
<p align="center">
  <img src="docs/images/dashboard_sensitivity.png" width="49%" alt="Sensitivity explorer">
  <img src="docs/images/simulator_ahp.png" width="49%" alt="AHP pairwise weights">
</p>

---

## 🚀 Quick start

Requirements: Docker ≥ 24 with Compose v2, ~6 GB free RAM.

```bash
git clone https://github.com/KSJ-CDMS/Q-PRIME.git
cd Q-PRIME
docker compose up -d --build
```

Wait ~1–2 minutes for EdgeX to settle (the one-shot `qprime-provision` container registers the device profile, the six experimental devices, and the eKuiper forwarding rule automatically), then open:

- **<http://localhost:8090>** — select devices → *Simulate* (make sure to select *Direct to Q-PRIME core* in the Injection path)
- **<http://localhost:8080>** — watch the results live

> **Apple Silicon / ARM64:** copy `.env.example` to `.env` and uncomment `EDGEX_ARCH=-arm64` first (EdgeX publishes separate arm64 images; everything else is multi-arch).

To stop: `docker compose down` (add `-v` to also wipe stored data).

---

## 🧠 How Q-PRIME decides

Every record ingested (from a real device through EdgeX, or from the simulator) flows through:

1. **QoC / SLA evaluation** — five factor scores in `[0, 1]`:
   - *timeliness*: `1 − latency/threshold` with per-stream latency thresholds,
   - *completeness*: fraction of schema-expected fields present,
   - *correctness*: type/range checks,
   - *resolution*: derived from the reported refresh rate,
   - *significance*: event-content heuristic (heartbeats score low).
2. **Privacy accounting** — PII detection (person identities, names, SSNs, person detections) and a per-sensor privacy weight `P ∈ [0, 1]`.
3. **Placement decision** — criteria weights `w_temporal, w_content, w_privacy` combine the factors:

   ```text
   QoC_temporal = mean(timeliness, resolution)
   QoC_content  = mean(completeness, correctness, significance)

   S_edge  = w_temporal · QoC_temporal + w_privacy · P
   S_cloud = w_content  · QoC_content
   ```

   The record is stored at **Edge** if `S_edge > S_cloud`, in the **Cloud** if `S_cloud > S_edge`, and in **Both** on a tie. A record with `privacy_filter: "strict"` (or the optional *strict-all-PII* mitigation) bypasses scoring and is pinned to the Edge.

4. **Tiered storage + decision log** — edge records land in MongoDB; cloud records go to AWS Kinesis when credentials are configured, otherwise the cloud tier is **simulated** (see below). Every decision is logged with its full explanation (scores, weights, consistency ratio, PII flags) and drives the dashboard.

### Criteria weights: three modes

| Mode | Description |
|---|---|
| `per_sensor` *(paper default)* | Per-stream weights, e.g. door = temporal-led (0.5/0.3/0.2), THP = content-led (0.3/0.5/0.2), vision = privacy-led |
| `global_direct` | One weight triple applied to every stream |
| `global_ahp` | Weights derived from a 3×3 Saaty pairwise matrix via **AHP**, with the consistency ratio (CR < 0.10) reported — the intended workflow when a user knows the *priority order* but not the numbers |

All three are switchable at runtime from the simulator UI (or `PUT /api/config`), and the dashboard's **Sensitivity Explorer** replays every logged record under any alternative weights without re-ingesting anything.

### ☁️ The cloud tier: simulated by default, real if you want

Out of the box **no data leaves your machine**: records routed to the cloud are kept in a local *"cloud (simulated)"* collection and the UIs clearly show **“sent to cloud (simulated)”**.

To use a real cloud provider, paste your AWS credentials into `.env`:

```ini
AWS_ACCESS_KEY_ID=...
AWS_ACCESS_SECRET=...
AWS_REGION=us-east-1
KINESIS_STREAM_NAME=edgex-devices
```

and restart (`docker compose up -d`). Cloud-routed records are then genuinely pushed to AWS Kinesis — the same Kinesis → Firehose → S3 → Athena path used for the paper's experiments.

---

## 🕹️ The simulator

The simulator (<http://localhost:8090>) runs beside Q-PRIME on its own URL and is always connected to the pipeline. It offers:

- **Device catalog** — the paper's testbed (Misty II robot, ZED 2i depth camera, DJI Tello drone, 2× Aqara door sensors, Aqara THP sensor) plus extra types (soil moisture, heart-rate monitor, smoke detector, generic RGB camera).
- **Per-device QoC knobs** — extra latency (timeliness), field dropping (completeness), value corruption (correctness), refresh rate (resolution), heartbeat injection (significance), PII injection, strict privacy filter.
- **Weight configuration** — per-sensor table (paper values pre-loaded), direct global sliders, or the **AHP pairwise matrix** with live weight + CR preview.
- **Simulate** — records are injected **through EdgeX device-rest** (the same path physical devices use); if EdgeX is unavailable the simulator transparently falls back to direct ingestion. The live feed shows each record's outcome, including *“☁️ sent to cloud (simulated)”*.

See [docs/SIMULATOR.md](docs/SIMULATOR.md) for a full guide.

---

## 🔌 Connecting real devices

Real devices are onboarded through **EdgeX Foundry**, exactly as in the paper:

- **REST**: register a device against the `QPRIME-Gateway` profile (or reuse a pre-registered one) and `POST` the context record to `device-rest`:

  ```bash
  curl -X POST http://localhost:59986/api/v3/resource/Misty-Robot-1/json \
       -H "Content-Type: application/json" \
       -d '{"contextAttribute":"misty_vision","contextValue":{"event":"familiar_face_detected","person":"Alice","distance":56},"resource":{"device_id":"misty_03953","device_name":"Misty Robot 1"},"refreshRate":1000,"timestamp":'"$(date +%s)"',"privacy_filter":false}'
  ```

- **MQTT**: publish the same JSON to any topic on `localhost:1883`; the bridge auto-registers the device in EdgeX and forwards the record.

The eKuiper rule `qprime_forward` picks every record off the EdgeX message bus and delivers it to the Q-PRIME core. Devices appear in the EdgeX UI (<http://localhost:4000>) and their records in the dashboard. Details and payload schema: [docs/DEVICES.md](docs/DEVICES.md).

---

## 📊 The results dashboard

Six clickable tabs (see [docs/METRICS.md](docs/METRICS.md)):

| Tab | Plots |
|---|---|
| **Overview** | Totals, per-device Edge/Cloud/Both stacked bars, placement split, placement rate over time |
| **QoC Factors** | The five factor scores over time and per device |
| **Decisions** | `S_edge` vs `S_cloud` per record + explained decision table (weights used, CR, reason, PII) |
| **Privacy** | PII records vs *leaked-to-cloud* per device, live privacy weights |
| **Sensitivity Explorer** | Replay all logged records under any weights / privacy floor / strict-PII mitigation — the paper's sensitivity analysis, interactive |
| **Performance** | Per-record processing time (mean/p50/p95), estimated throughput, CSV export |

---

## 🔬 Reproducing the paper's results

```bash
# 29 unit + integration tests (placements, AHP weights & CR, privacy, API)
pip install -r services/core/requirements.txt pytest
python -m pytest tests/ -v

# Offline reproduction of the headline results
python scripts/reproduce_paper.py
```

The reproduction script verifies, without any services running:

1. **Placements** under the paper's configuration — vision + door streams → Edge, THP → Cloud, Tello pinned to Edge by the strict privacy filter;
2. **AHP priority profiles** — all six priority orderings map to permutations of weights **(0.539, 0.297, 0.164)** with **CR = 0.0079**;
3. **Privacy outcomes** — 0 PII leaks under the paper config, leakage under a no-privacy ablation, and 0 leaks again under the strict-all-PII mitigation.

`data/reference/` contains the recorded result tables from the physical testbed run used in the paper (placements & scores, PII storage, latency/scalability, privacy-weight sensitivity).

---

## 🗂️ Repository layout

```text
Q-PRIME/
├── docker-compose.yml        # one-command full stack (EdgeX + Q-PRIME + UIs)
├── .env.example              # optional: real AWS cloud tier, ARM64 switch
├── services/
│   ├── core/                 # Q-PRIME processing service (Flask, :5005)
│   │   ├── qprime/           # sla.py · decision.py · ahp.py · privacy.py ·
│   │   │                     # config.py · storage.py · metrics.py
│   │   ├── schema/           # per-stream expected-field schemas
│   │   └── config/qoc_thresholds.json   # paper configuration (defaults)
│   ├── dashboard/            # results dashboard (application service, :8080)
│   └── simulator/            # device simulator (:8090)
├── edgex/
│   ├── profiles/             # QPRIME-Gateway device profile
│   ├── provision/            # one-shot auto-provisioner (profile+devices+rule)
│   ├── mqtt-bridge/          # MQTT -> EdgeX bridge for real devices
│   └── mosquitto/            # broker config
├── tests/                    # pytest suite incl. testbed sample records
├── scripts/reproduce_paper.py
├── data/reference/           # recorded experiment results from the paper
└── docs/                     # architecture, simulator, devices, metrics
```

---

## 🧪 Development without Docker

```bash
pip install -r services/core/requirements.txt -r services/simulator/requirements.txt -r services/dashboard/requirements.txt
python services/core/app.py        &   # :5005  (falls back to in-memory store without MongoDB)
python services/simulator/app.py   &   # :8090  (falls back to direct ingestion without EdgeX)
python services/dashboard/app.py   &   # :8080
```

The core service degrades gracefully: no MongoDB → in-memory store; no EdgeX → direct ingestion; no AWS keys → simulated cloud. This makes the research pipeline itself runnable anywhere in seconds.

---

## 👤 Authors & Contributors

**Kanaka Sai Jagarlamudi** — Western Sydney University

Contributions are welcome — please open an issue or pull request on [github.com/KSJ-CDMS/Q-PRIME](https://github.com/KSJ-CDMS/Q-PRIME).

## 📖 Citation

If you use Q-PRIME in your research, please cite:

```bibtex
@article{jagarlamudi2026qprime,
  title   = {A Quality- and Privacy-Aware Edge--Cloud Continuum Framework
             for Internet of Things Applications},
  author  = {Jagarlamudi, Kanaka Sai and others},
  journal = {IEEE Access (under review)},
  year    = {2026}
}
```

See also [`CITATION.cff`](CITATION.cff).

## 📄 License

[MIT](LICENSE) — © 2026 Kanaka Sai Jagarlamudi (Western Sydney University) and contributors.

## 🙏 Acknowledgements

Built on [EdgeX Foundry](https://www.edgexfoundry.org/) (LF Edge), [eKuiper](https://ekuiper.org/), [MongoDB](https://www.mongodb.com/), [Eclipse Mosquitto](https://mosquitto.org/) and [Chart.js](https://www.chartjs.org/). The experimental testbed used Misty II, Stereolabs ZED 2i, DJI Tello and Aqara Zigbee sensors at the SDC lab, Western Sydney University.
