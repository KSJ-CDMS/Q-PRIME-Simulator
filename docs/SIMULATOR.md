# Simulator guide

Open <http://localhost:8080/simulator/> (or <http://localhost:8090>
directly). The header shows live connectivity: **Core** (Q-PRIME processing
service), **EdgeX** (platform reachability) and **Cloud** (`simulated` or
`AWS (real)`).

## 1 · Select devices

Click a card to enable a device; click **⚙ settings** to tune it:

| Knob | Affects | Notes |
|---|---|---|
| Interval | rate | per device |
| Records | volume | per device; only shown in *Fixed count* mode |
| Extra latency (ms) | **timeliness** | ages the record timestamp |
| Drop fields (%) | **completeness** | randomly removes payload fields |
| Corrupt values (%) | **correctness** | injects wrong types/ranges, drops `device_id` |
| Refresh rate (ms) | **resolution** | larger = coarser |
| Heartbeat events (%) | **significance** | replaces events with `heartbeat`/`status` |
| Inject PII | privacy accounting | synthetic identities on vision/health streams |
| Privacy filter | placement | `strict` pins every record to the Edge |

The six *experiment* devices reproduce the paper's testbed and default to its
configuration (e.g. the Tello drone ships with the strict filter ON).

## 2 · Criteria weights

Three modes, applied live to the whole pipeline with **Apply weights**:

- **Per-sensor (paper)** — the exact per-stream weight table used for the
  paper's results; editable.
- **Direct weights** — three sliders, normalised, applied to every stream.
- **AHP pairwise matrix** — answer three Saaty-scale questions
  (temporal vs content, temporal vs privacy, content vs privacy); the derived
  weights and the consistency ratio update live (CR < 0.10 = consistent).

Extras: a **privacy floor** (minimum `w_privacy` after renormalisation), the
**strict-all-PII** mitigation (every PII record forced to Edge), and the SLA
evaluation mode (`full` vs baseline-`cached`).

## 3 · Simulate

Choose the run **mode**:

- **Continuous (until Stop)** *(default)* — every selected device emits a
  record every *Interval* milliseconds and keeps going until you press
  **■ Stop**, the way a real deployment behaves. The per-device *Records*
  field is hidden and the progress bar becomes a running counter,
  `N records sent · X rec/s`. Stop halts every device thread within a
  fraction of a second.
- **Fixed count** — each device sends its configured number of records and
  the run ends by itself; the progress bar shows the percentage completed.

Then choose the injection path:

- **Auto** *(default)* — through EdgeX if it is up, otherwise direct;
- **Through EdgeX** — records go to `device-rest` exactly like physical
  devices (devices are auto-registered in EdgeX and visible at
  <http://localhost:4000>);
- **Direct** — straight into the core (useful without the EdgeX stack).

The **live feed** shows every record's outcome — e.g.
`🌡️ Aqara THP Sensor: record 812 → Cloud — ☁️ sent to cloud (simulated)` —
and the placement doughnut updates in real time. Full analytics are one click
away in the results dashboard, and everything the run produces is immediately
answerable in the [IoT assistant](../README.md#-the-iot-assistant-ainlp-application-service),
whichever tier a record landed in.

## API

The UI drives these endpoints; they are equally usable from a script:

| Endpoint | Purpose |
|---|---|
| `POST /api/simulate` | Start a run: `{"devices": [...], "target": "auto\|edgex\|direct", "continuous": true}`. Omit `continuous` and give every device a `count` for a bounded run; `"count": null` also means continuous. |
| `POST /api/stop` | Stop the current run; answers with the number of records sent. |
| `GET /api/status` | `running`, `sent`, `total` (`null` while streaming continuously), `continuous`, `rate_per_s`, `elapsed_s`, connectivity and the live feed. |
| `GET /api/catalog` | The device catalog. |
| `POST /api/preview` | One generated record for a device, without sending it. |
