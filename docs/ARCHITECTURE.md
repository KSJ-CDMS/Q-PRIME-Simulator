# Q-PRIME architecture

![Architecture](images/architecture.svg)

## Data flow

1. **Ingestion.** Devices (real or simulated) push *context records* into EdgeX
   through `device-rest` (or MQTT via the bridge). A context record is a JSON
   object carrying `contextAttribute` (stream type), `contextValue` (payload),
   `resource` (device identity), `entity` (gateway), `refreshRate`,
   `timestamp` and an optional `privacy_filter` flag. All devices share the
   `QPRIME-Gateway` device profile, whose single `json` resource (valueType
   `Object`) carries the whole record.

2. **Message bus + rules engine.** `core-data` publishes device events on the
   Redis message bus; `app-rules-engine` republishes them on
   `edgex/rules-events`, where the eKuiper stream `qprime` picks them up. The
   rule `qprime_forward` (`SELECT json FROM qprime WHERE json IS NOT NULL`)
   POSTs each record to the Q-PRIME core (`/api/all_streams`) — the exact
   pipeline used for the paper's deployment.

3. **Q-PRIME core** (`services/core`):
   - `sla.py` scores the five QoC factors (full or baseline-cached mode);
   - `privacy.py` detects PII in the payload;
   - `config.py` holds the runtime configuration (weights, thresholds, modes)
     behind a thread-safe API;
   - `ahp.py` derives weights from pairwise matrices and reports λ_max, CI, CR;
   - `decision.py` computes `S_edge` / `S_cloud` and picks the tier;
   - `storage.py` writes the record to MongoDB (edge) and/or the cloud tier,
     and logs a fully-explained decision document;
   - `metrics.py` aggregates the decision log for the dashboard, including the
     *sensitivity replay* that re-places all logged records under alternative
     weights.

4. **Application service** (`services/dashboard`) renders the live analytics
   and proxies the core API. The **simulator** (`services/simulator`) injects
   records and manages the weight configuration.

## Fault tolerance / degraded modes

| Missing dependency | Behaviour |
|---|---|
| MongoDB unreachable | Core falls back to an in-memory ring buffer (capacity `QPRIME_MEMORY_CAP`, default 20k records) |
| EdgeX unreachable | Simulator falls back to direct ingestion into the core (`target=direct`) |
| No AWS credentials | Cloud tier is simulated locally; records are labelled `cloud (simulated)` and never leave the machine |

## Ports

| Service | Container | Host port |
|---|---|---|
| Q-PRIME core | `qprime-core` | 5005 |
| Dashboard | `qprime-dashboard` | 8080 |
| Simulator | `qprime-simulator` | 8090 |
| EdgeX UI | `edgex-ui-go` | 4000 |
| device-rest | `edgex-device-rest` | 59986 |
| core-metadata | `edgex-core-metadata` | 59881 |
| core-data | `edgex-core-data` | 59880 |
| eKuiper | `edgex-kuiper` | 59720 (localhost) |
| MongoDB | `qprime-mongodb` | 27017 (localhost) |
| Mosquitto | `qprime-mosquitto` | 1883 |
| Consul | `edgex-core-consul` | 8500 (localhost) |

## Core REST API

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/all_streams` | POST | Ingest a context record (accepts raw records and eKuiper envelopes) |
| `/api/health` | GET | Liveness + store/cloud mode + counts |
| `/api/config` | GET / PUT | Runtime configuration (weights, modes, thresholds, floors) |
| `/api/config/ahp` | POST | Evaluate a pairwise matrix (weights, λ_max, CI, CR); `apply: true` activates it |
| `/api/records` | GET | Recent decision documents |
| `/api/metrics/summary` | GET | Aggregated metrics (per device, placements, PII, performance) |
| `/api/metrics/timeseries` | GET | Bucketed time series for charts |
| `/api/analysis/replay` | POST | Sensitivity replay under alternative weights |
| `/api/export/decisions.csv` | GET | Full decision log as CSV |
| `/api/admin/reset` | POST | Clear all stored data |
| `/api/admin/reload-config` | POST | Re-load configuration defaults from disk |
