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
   - `continuum.py` mirrors every record into an embedded DuckDB database so
     both tiers can be queried as one table (see below);
   - `athena.py` reaches a genuinely remote cloud tier when AWS is configured;
   - `metrics.py` aggregates the decision log for the dashboard, including the
     *sensitivity replay* that re-places all logged records under alternative
     weights.

4. **Application services.**
   - `services/dashboard` is the **gateway**: it serves the landing page and
     the results dashboard, and proxies the simulator, the assistant and the
     core API so the whole stack lives behind <http://localhost:8080>.
   - `services/simulator` injects records and manages the weight
     configuration; by default its devices stream continuously until stopped.
   - `services/nlp` + `services/nlp-web` are the **AI/NLP application
     service**: natural language → SQL → continuum query → summary.

## Querying the continuum

A placement decision splits the data across tiers; the query surface must
not. `continuum.py` keeps a SQL mirror of both tiers inside the core:

```text
edge_store  ─┐
             ├─►  continuum   (+ storage_location: 'edge' | 'cloud')
cloud_store ─┘
```

- **Writes.** `storage.edge_insert()` / `storage.cloud_insert()` mirror each
  flattened record into the matching table. Columns follow
  `flatten_payload()` and are added (or widened to text) as new payload keys
  appear. `timestamp` is normalised to seconds whether the record carried
  seconds or milliseconds.
- **Reads.** `GET /api/all_streams?query=<SQL>&isCloud=<scope>` transpiles
  the incoming Presto/Athena SQL to DuckDB with `sqlglot`, rewrites every
  table reference to the requested slice (`continuum` unless one tier was
  explicitly asked for), and folds struct-style columns
  (`resource.device_name`) onto the flattened columns while keeping their
  leaf names in the result — exactly the labels Athena produced.
- **Tier reporting.** Row-returning queries carry `storage_location` per row;
  aggregates are attributed by re-running the query's filter grouped by tier.
  Both surface as `edge_count` / `cloud_count`.
- **Durability.** MongoDB stays the system of record; the mirror is rebuilt
  from it at start-up, so query history survives a restart.
- Only `SELECT` / `WITH` statements are accepted.

## Fault tolerance / degraded modes

| Missing dependency | Behaviour |
|---|---|
| MongoDB unreachable | Core falls back to an in-memory ring buffer (capacity `QPRIME_MEMORY_CAP`, default 20k records) |
| EdgeX unreachable | Simulator falls back to direct ingestion into the core (`target=direct`) |
| No AWS credentials | Cloud tier is simulated locally; records are labelled `cloud (simulated)` and never leave the machine |
| No Athena configuration | Continuum queries are answered entirely from the local mirror |
| No Ollama | The AI/NLP service summarises with the rule-based `InfSummary` |

## Ports and routes

Everything is reachable through the gateway on port 8080; the individual
ports remain published for backwards compatibility.

| Route (gateway) | Service | Container | Host port |
|---|---|---|---|
| `/` | Landing page | `qprime-dashboard` | 8080 |
| `/dashboard/` | Results dashboard | `qprime-dashboard` | 8080 |
| `/simulator/` | Device simulator | `qprime-simulator` | 8090 |
| `/assistant/` | IoT assistant UI | `qprime-nlp-web` | 3000 |
| `/core/` | Core REST API | `qprime-core` | 5005 |
| *(direct link)* | EdgeX console | `edgex-ui-go` | 4000 |
| — | AI/NLP service | `qprime-nlp` | 5500 |

| Service | Container | Host port |
|---|---|---|
| device-rest | `edgex-device-rest` | 59986 |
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
| `/api/all_streams` | GET | Query the continuum: `query` (Presto SQL), `isCloud` (`true`/`false`/`hybrid`/`continuum`), `query_timestamp`. Answers with `results`, `edge_count`, `cloud_count` |
| `/api/health` | GET | Liveness + store/cloud mode + counts + query availability |
| `/api/config` | GET / PUT | Runtime configuration (weights, modes, thresholds, floors) |
| `/api/config/ahp` | POST | Evaluate a pairwise matrix (weights, λ_max, CI, CR); `apply: true` activates it |
| `/api/records` | GET | Recent decision documents |
| `/api/metrics/summary` | GET | Aggregated metrics (per device, placements, PII, performance) |
| `/api/metrics/timeseries` | GET | Bucketed time series for charts |
| `/api/analysis/replay` | POST | Sensitivity replay under alternative weights |
| `/api/export/decisions.csv` | GET | Full decision log as CSV |
| `/api/admin/reset` | POST | Clear all stored data |
| `/api/admin/reload-config` | POST | Re-load configuration defaults from disk |
