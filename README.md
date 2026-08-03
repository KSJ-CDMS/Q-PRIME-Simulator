# Q-PRIME

**A Quality- and Privacy-Aware Edge–Cloud Continuum Framework for Internet of Things Applications**

[![Docker](https://img.shields.io/badge/docker-one--command%20deploy-2496ED?logo=docker&logoColor=white)](#-quick-start)
[![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)](#)
[![No config](https://img.shields.io/badge/config-none%20required-2fbf71)](#-quick-start)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Q-PRIME decides — per record, in real time — whether IoT data should be stored at the
**edge** or in the **cloud**. Every record is scored on five Quality-of-Context (QoC)
factors (*timeliness, completeness, correctness, resolution, significance*) and combined
with **privacy awareness** through criteria weights that can be set per sensor, globally,
or derived from an **AHP pairwise comparison matrix**.

This repository accompanies the paper:

> K. S. Jagarlamudi *et al.*, “A Quality- and Privacy-Aware Edge–Cloud Continuum Framework
> for Internet of Things Applications”, *IEEE Access* (under review), 2026.

A machine-readable citation is in [CITATION.cff](CITATION.cff).

> ### 📘 What this repository is
>
> **A simulation environment for exploring the paper's results — not the production
> Q-PRIME deployment.**
>
> Its purpose is to give readers of the paper hands-on access to the results: one command
> brings up the decision pipeline with a **simulated device fleet** in place of physical
> sensors, so you can watch placements, QoC scores, and privacy outcomes form in a
> dashboard, reproduce the behaviour reported in the paper, and push it **beyond** the
> paper by changing devices, data quality, and criteria weights to see how the decisions
> respond.
>
> The scoring and placement logic here is the real Q-PRIME decision engine; what is
> simulated is the **data reaching it**. It runs against generated device records rather
> than a live EdgeX/MQTT gateway, and its cloud tier is local by default.
>
> **The full Q-PRIME implementation — the deployable framework, EdgeX integration, and
> real-device pipeline — is maintained separately at
> [github.com/JahedulAnowar/Q-PRIME-2026](https://github.com/JahedulAnowar/Q-PRIME-2026).**
> Use that repository to deploy Q-PRIME; use this one to see and experiment with what it
> produces.

---

## ✨ What you get

One command — **no configuration, no `.env`, no source edits** — brings up the decision
pipeline and a simulated device fleet, both drivable from a browser:

| Component | URL | What it does |
|---|---|---|
| 📊 **Results Dashboard** | <http://localhost:18080> | Live analytics: placements, QoC factors, decision scores, privacy leakage, weight-sensitivity replay, pipeline timing, CSV export |
| 🕹️ **Device Simulator** | <http://localhost:8090> | Pick devices from the paper's testbed, shape their data quality, press **Simulate** |
| ⚙️ **Q-PRIME Core** | <http://localhost:15005> | QoC evaluation → placement decision → tiered storage + decision log (REST API) |
| 🗄️ MongoDB (edge tier) | internal Docker network only | Edge storage, as in the paper's deployment |

The simulator is pre-wired to the core service, so pressing **Simulate** is the only step
between `docker compose up` and live results.

<p align="center">
  <img src="docs/images/simulator.png" width="49%" alt="Device simulator">
  <img src="docs/images/dashboard_overview.png" width="49%" alt="Results dashboard overview">
</p>

---

## 📈 The results you get

Below is an actual run of this stack — 345 records across all ten simulated devices,
produced entirely by the steps in [Quick start](#-quick-start).

**Placement.** Records split **235 edge / 110 cloud**. Placement is per record, not per
device: the door sensors send some records to each tier depending on the QoC each record
happens to carry.

**Privacy.** 154 of the 345 records carried synthetic PII. Under the paper's default
per-sensor weights, **0 of them reached the cloud** — a 0.0% leak rate.

<p align="center">
  <img src="docs/images/dashboard_privacy.png" width="70%" alt="Privacy analytics: 154 PII records, 0 leaked to cloud">
</p>

**Why the weights matter.** The Sensitivity Explorer re-places every logged record under
different criteria weights without re-ingesting anything. Replaying the same 345 records
with **content-only weights** (temporal 0, content 1, privacy 0) changes **205 placements**
and leaks **124 PII records** to the cloud — the privacy term is what prevents this.

<p align="center">
  <img src="docs/images/dashboard_sensitivity.png" width="70%" alt="Weight sensitivity replay">
</p>

**Cost of the decision.** Scoring, deciding, and logging a record took **1.18 ms on
average** (p50 1.07 ms, p95 2.33 ms) on a laptop — small enough to sit in the ingest path.

> Numbers come from one local run against simulated devices, and will vary with your
> hardware and the quality knobs you set. They let you observe and interrogate the
> behaviour the paper reports; they are not the paper's measurements, which were taken on
> the physical testbed described there.

---

## 🚀 Quick start

Requirements: Docker ≥ 24 with Compose v2. No other setup.

```bash
git clone https://github.com/KSJ-CDMS/Q-PRIME-Simulator.git
cd Q-PRIME-Simulator
docker compose up -d --build
```

Then:

1. Open **<http://localhost:8090>** — the destination is already filled in.
2. Click a few device cards to enable them, then press **▶ Simulate**.
3. Open **<http://localhost:18080>** (or the *Results dashboard* link in the simulator
   header) and watch the placements arrive.

To stop: `docker compose down` — add `-v` to also wipe stored records.

There is **nothing to configure**. Service URLs, ports, and the database connection are
baked into [docker-compose.yml](docker-compose.yml) and resolved over the internal Docker
network. [.env.example](.env.example) exists only for the optional AWS credentials
described under **The cloud tier** below.

### Make targets

```bash
make up      # build and start everything
make logs    # follow logs from every service
make down    # stop
make clean   # stop and wipe stored records
```

---

## 🧠 How Q-PRIME decides

Every ingested record flows through:

1. **QoC / SLA evaluation** — five factor scores in `[0, 1]`:
   - *timeliness*: `1 − latency/threshold`, with per-stream latency thresholds,
   - *completeness*: fraction of schema-expected fields present,
   - *correctness*: type and range checks,
   - *resolution*: derived from the record's reported refresh rate,
   - *significance*: event-content heuristic — heartbeat and status events score low.
2. **Privacy accounting** — PII detection (person identities, names, SSNs, person
   detections) and a per-sensor privacy weight `P ∈ [0, 1]`.
3. **Placement decision** — criteria weights combine the factors:

   ```text
   QoC_temporal = mean(timeliness, resolution)
   QoC_content  = mean(completeness, correctness, significance)

   S_edge  = w_temporal · QoC_temporal + w_privacy · P
   S_cloud = w_content  · QoC_content
   ```

   The record goes to the **Edge** if `S_edge > S_cloud`, the **Cloud** if
   `S_cloud > S_edge`, and **Both** on a tie. A record carrying `privacy_filter: strict`
   bypasses scoring and is pinned to the edge.

4. **Tiered storage + decision log** — edge records land in MongoDB; cloud records go to
   AWS Kinesis when credentials are configured, otherwise to a local simulated cloud
   collection. Every decision is logged with its full explanation — scores, weights,
   consistency ratio, PII flags — and that log is what the dashboard reads.

<p align="center">
  <img src="docs/images/dashboard_qoc.png" width="49%" alt="QoC factor scores over time">
  <img src="docs/images/dashboard_decisions.png" width="49%" alt="Per-record decision log">
</p>

### Criteria weights: three modes

| Mode | Description |
|---|---|
| `per_sensor` *(paper default)* | Per-stream weights — door = temporal-led (0.5/0.3/0.2), THP = content-led, vision = privacy-led (0.3/0.2/0.5) |
| `global_direct` | One weight triple applied to every stream |
| `global_ahp` | Weights derived from a 3×3 Saaty pairwise matrix via **AHP**, with the consistency ratio (CR < 0.10) reported |

Switch modes at runtime with `PUT /api/config` on the core service, or explore the effect
of any weights without changing configuration at all using the dashboard's **Sensitivity
Explorer**, which replays the existing decision log.

### ☁️ The cloud tier: simulated by default, real if you want

Out of the box **no data leaves your machine**. Records routed to the cloud are written to
a local *cloud (simulated)* collection and both UIs label them as such.

To use a real cloud provider, copy [.env.example](.env.example) to `.env` and fill in:

```ini
AWS_ACCESS_KEY_ID=...
AWS_ACCESS_SECRET=...
AWS_REGION=us-east-1
KINESIS_STREAM_NAME=edgex-devices
```

then `docker compose up -d`. Cloud-routed records are pushed to AWS Kinesis — the same
Kinesis → Firehose → S3 → Athena path used for the paper's experiments.

---

## 🕹️ The simulator

The simulator generates realistic context records for ten devices — the paper's testbed
plus extras — and posts each one to the core service as JSON.

<p align="center">
  <img src="docs/images/simulator_devices.png" width="60%" alt="Per-device quality controls">
</p>

Each device has its own settings panel so you can drive any QoC factor:

| Control | Effect on the decision |
|---|---|
| **Records** / **Interval (ms)** | Run length and send rate |
| **Extra latency (ms)** | Backdates the timestamp → degrades *timeliness* |
| **Drop fields (%)** | Removes schema fields → degrades *completeness* |
| **Corrupt values (%)** | Writes wrong types/ranges → degrades *correctness* |
| **Refresh rate (ms)** | Sets the reported `refreshRate` → drives *resolution* |
| **Heartbeat events (%)** | Emits low-priority status events → degrades *significance* |
| **Inject synthetic identities** | Adds fake PII to capable devices → drives privacy weighting |
| **Privacy filter value** | Sends `strict` to pin records to the edge regardless of score |

Devices marked **testbed** are the six from the paper; the rest are extras for exploring
other sensor types.

### Generated record format

```json
{
  "contextAttribute": "thp",
  "contextValue": { "temperature": 24.7, "humidity": 51.2, "pressure": 1011.4 },
  "entity":   { "gateway_id": "edge-node-5", "location": "sdc-lab" },
  "resource": { "device_id": "0x54ef4410012f25d2", "device_name": "LabTHPSensor" },
  "refreshRate": 1000,
  "timestamp": 1785632400,
  "privacy_filter": false,
  "sla": null,
  "_source": "qprime-data-simulator"
}
```

All person and device data is synthetic and for testing only.

---

## 🔌 API reference

**Simulator** (<http://localhost:8090>)

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Container health; never contacts the destination |
| `GET /api/catalog` | List available simulated devices |
| `GET /api/status` | Current run, counters, destination, rate, delivery log |
| `POST /api/preview` | Generate one record without sending it |
| `POST /api/simulate` | Start a continuous or fixed-count run |
| `POST /api/stop` | Stop the current run |

**Core** (<http://localhost:5005>)

| Endpoint | Purpose |
|---|---|
| `POST /api/all_streams` | Ingest one record: score → decide → store → log |
| `GET`/`PUT` `/api/config` | Read or change weight mode, weights, thresholds |
| `POST /api/config/ahp` | Set the AHP pairwise matrix; returns derived weights + CR |
| `GET /api/records` | Stored records |
| `GET /api/metrics/summary` | Aggregate placements, PII, and timing |
| `GET /api/metrics/timeseries` | Placement rate over time |
| `POST /api/analysis/replay` | Re-place logged records under alternative weights |
| `GET /api/export/decisions.csv` | Full decision log as CSV |
| `POST /api/admin/reset` | Clear stored records and the decision log |

Example fixed-count run driven from the shell:

```bash
curl -X POST http://localhost:8090/api/simulate \
  -H 'Content-Type: application/json' \
  -d '{
    "continuous": false,
    "devices": [
      {"id": "thp",   "count": 20, "interval_ms": 200},
      {"id": "misty", "count": 20, "interval_ms": 200, "inject_pii": true}
    ]
  }'
```

---

## 🧪 Feeding a real Q-PRIME deployment

The simulator also works on its own as a device-data generator for any HTTP endpoint —
point it at a
[full Q-PRIME deployment](https://github.com/JahedulAnowar/Q-PRIME-2026) or your own
application instead of the bundled core:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
SIM_TARGET_URL=https://your-deployment.example.org/api/all_streams python3 app.py
```

Or override the destination for a single run from the UI's **Destination URL** field. Any
`2xx` response counts as delivered; failures are logged and never retried, so no duplicate
events.

---

## 🩺 Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `port is already allocated` | Another stack is using 8080/8090/5005/27017 | `docker compose down --remove-orphans`, then check `docker ps` for containers from an older project name |
| Dashboard shows zeros | No records ingested yet | Run a simulation at <http://localhost:8090> first |
| `Connection refused` running natively | `SIM_TARGET_URL` points at a container hostname | Use `http://localhost:15005/api/all_streams` outside Docker |
| Simulator can't reach your own app on the host | `localhost` resolves to the simulator container | Use `http://host.docker.internal:<port>/...` |
| Core unhealthy at startup | MongoDB still initialising | Compose waits for it; give it ~30 s, then `docker compose logs qprime-core` |

---

## 📄 License and citation

Released under the [MIT License](LICENSE). If you use Q-PRIME in your research, please
cite the paper — see [CITATION.cff](CITATION.cff).

For the deployable framework rather than this simulation environment, see
[github.com/JahedulAnowar/Q-PRIME-2026](https://github.com/JahedulAnowar/Q-PRIME-2026).
