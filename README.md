# Q-PRIME

**A Quality- and Privacy-Aware Edge–Cloud Continuum Framework for Internet of Things Applications**

[![Docker](https://img.shields.io/badge/docker-one--command%20deploy-2496ED?logo=docker&logoColor=white)](#-quick-start)
[![EdgeX Foundry](https://img.shields.io/badge/EdgeX%20Foundry-3.1%20Napa-blueviolet)](https://www.edgexfoundry.org/)
[![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)](#)
[![Tests](https://img.shields.io/badge/tests-96%20passing-2fbf71)](#-reproducing-the-papers-results)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Q-PRIME decides — per record, in real time — whether IoT data should be stored at the **edge** or in the **cloud**, by scoring each record on five Quality-of-Context (QoC) factors (*timeliness, completeness, correctness, resolution, significance*) and combining them with **privacy awareness** through criteria weights that can be set directly or derived from an **AHP pairwise comparison matrix**.

Placement is only half the story: the data must stay **usable** afterwards. Q-PRIME therefore exposes the whole edge–cloud continuum as **one queryable surface**, and ships the AI/NLP application service from the paper — ask *“how many door events today?”* in plain English and the answer spans both tiers.

This repository is the research software release accompanying the paper:

> K. S. Jagarlamudi *et al.*, “A Quality- and Privacy-Aware Edge–Cloud Continuum Framework for Internet of Things Applications”, *IEEE Access* (under review), 2026.

![Q-PRIME architecture](docs/images/architecture.svg)

---

## ✨ What you get

One `docker compose up` brings up the **complete pipeline used in the paper**, behind a single URL — **<http://localhost:8080>**:

| Component | URL | What it does |
|---|---|---|
| 🏠 **Home** | <http://localhost:8080> | Landing page with live health badges and links to everything below |
| 📊 **Results Dashboard** (application service) | <http://localhost:8080/dashboard/> | Live, clickable analytics: placements, QoC factors, decision scores, privacy leakage, weight-sensitivity replay, performance, CSV export |
| 🕹️ **Device Simulator** | <http://localhost:8080/simulator/> | Pick devices (the paper's testbed + extras), shape their QoC, set weights directly or via AHP, click **Simulate** — records stream until you press **■ Stop** |
| 🤖 **IoT Assistant — NLP** (application service) | <http://localhost:8080/assistant/> | Ask questions in plain English; answers span the **whole continuum** and report how many records came from each tier |
| 🧩 **EdgeX Foundry UI** | <http://localhost:4000> | Manage devices, profiles, and the rules engine of the underlying EdgeX 3.1 platform |
| ⚙️ **Q-PRIME Core** (processing service) | <http://localhost:5005> | QoC evaluation → placement decision → tiered storage + decision log + continuum query API |
| 🗄️ MongoDB (edge store) | `localhost:27017` | Edge tier storage, exactly as in the paper's deployment |
| 📡 Mosquitto (MQTT) | `localhost:1883` | Entry point for real devices publishing over MQTT |

Every service also keeps its own port, unchanged from earlier releases: simulator `:8090`, assistant `:3000`, NLP API `:5500`, core API `:5005`.

![Q-PRIME home page](docs/images/home.png)

<p align="center">
  <img src="docs/images/dashboard_overview.png" width="49%" alt="Results dashboard overview">
  <img src="docs/images/simulator_devices.png" width="49%" alt="Device simulator">
</p>
<p align="center">
  <img src="docs/images/assistant_chat.png" width="49%" alt="IoT assistant answering across the continuum">
  <img src="docs/images/dashboard_sensitivity.png" width="49%" alt="Sensitivity explorer">
</p>

---

## 🚀 Quick start

Requirements: Docker ≥ 24 with Compose v2, ~6 GB free RAM.

```bash
git clone https://github.com/KSJ-CDMS/Q-PRIME.git
cd Q-PRIME
docker compose up -d --build
```

Wait ~1–2 minutes for EdgeX to settle (the one-shot `qprime-provision` container registers the device profile, the six experimental devices, and the eKuiper forwarding rule automatically), then open **<http://localhost:8080>** and:

1. **Device Simulator** — select devices → *Simulate* (make sure to select *Direct to Q-PRIME core* in the Injection path). The default **Continuous** mode keeps streaming until you press **■ Stop**.
2. **Results Dashboard** — watch the placements arrive live.
3. **IoT Assistant** — ask *“how many door events today”* or *“latest temperature reading”* while the simulation runs.

No AWS credentials, no LLM download and no internet access are needed beyond pulling the images.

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

and restart (`docker compose up -d`). Cloud-routed records are then genuinely pushed to AWS Kinesis — the same Kinesis → Firehose → S3 → Athena path used for the paper's experiments. Adding `ATHENA_DB`, `ATHENA_TABLE` and `ATHENA_QUERY_RESULTS_BUCKET` also makes continuum queries reach out to Athena and merge those rows in, so the assistant keeps seeing the whole continuum once the cloud tier is genuinely remote.

---

## 🌐 Querying the continuum

A placement decision splits the data; a *continuum* framework must not split the questions you can ask of it. Q-PRIME therefore keeps a **queryable SQL mirror of both tiers** inside the core service (embedded DuckDB, rebuilt from MongoDB on restart):

```text
edge_store   ──┐
               ├──►  continuum   (+ storage_location: 'edge' | 'cloud')
cloud_store  ──┘
```

`GET /api/all_streams` is the query API the application services use:

```bash
curl -G http://localhost:5005/api/all_streams \
     --data-urlencode "query=SELECT resource.device_name, contextvalue.event FROM qprime.continuum LIMIT 5;" \
     --data-urlencode "isCloud=continuum"
```

```json
{
  "query": "...", "query_timestamp": 1785312000000,
  "results": [{"device_name": "LabDoorSensor_1", "event": "opened", "storage_location": "edge"}, ...],
  "edge_count": 4, "cloud_count": 1,
  "response_timestamp": 1785312000042
}
```

- **Dialect.** Incoming SQL is Presto/Athena — exactly what the paper's deployment generated. It is transpiled to DuckDB with `sqlglot`, and struct-style references (`resource.device_name`, `contextvalue.event`) are folded onto the flattened storage columns and returned under their original leaf names.
- **Scope.** `isCloud` accepts `true` / `false` / `hybrid` / `continuum`; **anything unspecified means the whole continuum**. Edge-only and cloud-only are filters, not separate data sources.
- **Tier reporting.** Every response says how many records came from each tier, which is how the assistant can answer *“…(24 records: 18 edge, 6 cloud)”*.
- **Timestamps.** Records carrying seconds or milliseconds are normalised to seconds on insert, so `from_unixtime("timestamp")` behaves the same either way.
- Only `SELECT` / `WITH` statements are accepted.

---

## 🤖 The IoT assistant (AI/NLP application service)

The application service from the paper ships with the stack: **<http://localhost:8080/assistant/>** (`services/nlp-web`, Next.js) talking to **`services/nlp`** (Flask, `:5500`). Ask a question in plain English; the service turns it into SQL, runs it across the continuum, and writes the answer back in words.

![IoT assistant chat](docs/images/assistant_chat.png)

Every answer ends with the **tier split** — `(590 records: 333 edge, 257 cloud)` — so it is visible at a glance that the reply drew on both sides of the placement decision. **Converted SQL** shows the statement that was generated, and **View raw data** the rows it returned.

### How a question becomes an answer

```text
"how many door events today"
   │
   ├─ AINatural.py    → device aliases, event vocabulary, time expressions
   │                    → SELECT COUNT(*) FROM qprime.continuum
   │                      WHERE resource.device_name IN ('LabDoorSensor_1', …)
   │                        AND "timestamp" >= …            (Presto/Athena SQL)
   │
   ├─ Q-PRIME core    → transpile to DuckDB, run over edge_store ∪ cloud_store
   │                    → rows + edge_count / cloud_count
   │
   └─ InfSummary.py   → "The door was opened 590 times today
                         (590 records: 333 edge, 257 cloud)."
```

**No model download, no GPU, no network.** SQL generation is rule-based — device/event/time templates with fuzzy matching, plus a deterministic fallback so an unrecognised question still produces a sensible query rather than an error. Summaries are rule-based too. A local LLM is strictly optional:

```bash
docker compose --profile llm up -d ollama                       # or: make llm
docker compose --profile llm exec ollama ollama pull qwen2.5:7b-instruct-q4_K_M
# then in .env:  USE_LLM_SUMMARY=1   (nicer prose)
#                USE_LLM_SQL=1       (model gets first attempt at unmatched questions)
docker compose up -d qprime-nlp
```

With the profile off — the default — nothing is downloaded and every question is still answered.

### Things to ask

| Question | Answer shape |
|---|---|
| *how many door events today* | a count, with the tier split |
| *latest temperature reading* | the actual reading: temperature, humidity, pressure |
| *average temperature today* / *…in the last 2 hours* | an aggregate over the window |
| *which devices are active* / *list all devices* | device inventory with per-device record counts |
| *what happened in the last hour* | the most recent records |
| *any smoke alarms today*, *who was seen by misty* | filtered event history |

Greetings and gibberish are recognised as such and answered with suggestions instead of a query.

### The sensor dashboard

The assistant's landing page is a live sensor dashboard over the same continuum data — cards for the current readings and a per-device activity chart:

![IoT assistant sensor dashboard](docs/images/assistant_dashboard.png)

- **No AWS.** These cards and charts used to query Athena directly and needed credentials to show anything. They now read the core's continuum API, so they work out of the box.
- The data-source selector defaults to **Continuum (edge + cloud)**, with *Edge only* and *Cloud only* available as filters — the same three scopes as the chat toggle.

---

## 🕹️ The simulator

The simulator (<http://localhost:8080/simulator/>, or <http://localhost:8090> directly) is always connected to the pipeline. It offers:

- **Device catalog** — the paper's testbed (Misty II robot, ZED 2i depth camera, DJI Tello drone, 2× Aqara door sensors, Aqara THP sensor) plus extra types (soil moisture, heart-rate monitor, smoke detector, generic RGB camera).
- **Per-device QoC knobs** — extra latency (timeliness), field dropping (completeness), value corruption (correctness), refresh rate (resolution), heartbeat injection (significance), PII injection, strict privacy filter.
- **Weight configuration** — per-sensor table (paper values pre-loaded), direct global sliders, or the **AHP pairwise matrix** with live weight + CR preview.
- **Continuous streaming** *(default)* — devices keep emitting records at their configured interval until you press **■ Stop**, the way a real deployment behaves; the progress bar becomes a running counter (`N records sent · X rec/s`). Switch **Mode** to *Fixed count* for a bounded run of N records per device.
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

<http://localhost:8080/dashboard/> — six clickable tabs (see [docs/METRICS.md](docs/METRICS.md)):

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
# 96 unit + integration tests (placements, AHP weights & CR, privacy, API,
# continuum querying, NL->SQL generation, simulator run modes)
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
├── .env.example              # optional: real AWS cloud tier, ARM64 switch, LLM
├── services/
│   ├── core/                 # Q-PRIME processing service (Flask, :5005)
│   │   ├── qprime/           # sla.py · decision.py · ahp.py · privacy.py ·
│   │   │                     # config.py · storage.py · metrics.py ·
│   │   │                     # continuum.py (SQL mirror) · athena.py (opt.)
│   │   ├── schema/           # per-stream expected-field schemas
│   │   └── config/qoc_thresholds.json   # paper configuration (defaults)
│   ├── dashboard/            # gateway + results dashboard (:8080)
│   ├── simulator/            # device simulator (:8090)
│   ├── nlp/                  # AI/NLP application service (Flask, :5500)
│   └── nlp-web/              # IoT assistant UI (Next.js, :3000, /assistant/)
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
pip install -r services/core/requirements.txt -r services/simulator/requirements.txt \
            -r services/dashboard/requirements.txt -r services/nlp/requirements.txt
python services/core/app.py        &   # :5005  (falls back to in-memory store without MongoDB)
python services/simulator/app.py   &   # :8090  (falls back to direct ingestion without EdgeX)
python services/dashboard/app.py   &   # :8080  (gateway + dashboard)
EDGE_SERVER_API=http://localhost:5005/api/all_streams python services/nlp/app.py &   # :5500

cd services/nlp-web && npm install && npm run dev   # :3000
```

The core service degrades gracefully: no MongoDB → in-memory store; no EdgeX → direct ingestion; no AWS keys → simulated cloud; no Ollama → rule-based summaries. This makes the research pipeline itself runnable anywhere in seconds.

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
