# Dashboard metrics guide

Open <http://localhost:8080/dashboard/>. All charts update live (2.5 s polling) from the
core decision log; they cover both simulator traffic and real device traffic.

## Overview

- **Cards**: records processed, stored at Edge, sent to Cloud (labelled
  *(simulated)* unless real AWS credentials are configured), both tiers,
  PII records, **PII leaked to cloud** (the paper's headline privacy metric).
- **Storage placement per device** — stacked Edge/Cloud/Both counts; the
  live equivalent of the paper's placement figure.
- **Placement rate over time** — records per 5 s bucket per tier.

## QoC Factors

- Five factor scores (timeliness, completeness, correctness, resolution,
  significance) averaged per 5 s bucket over time — degradations applied in
  the simulator are visible here immediately.
- Mean factor scores per device.

## Decisions

- **S_edge vs S_cloud per record** — the two layer scores whose comparison
  decides placement.
- **Decision table** — for every record: decision, scores, the weight triple
  actually used (or *strict* for filter overrides), consistency ratio when
  AHP mode is active, PII flag, reason and source (`edgex`,
  `simulator-direct`, …).

## Privacy

- PII records vs PII **leaked to cloud** per device (leak = PII record placed
  in Cloud/Both).
- Privacy weights currently in effect per device.

## Sensitivity Explorer

Interactive version of the paper's weight-sensitivity analysis. Choose a
weight triple (plus optional privacy floor and strict-all-PII mitigation) and
**Replay placements**: every logged record is re-scored offline and compared
with the original decisions — placements changed, per-device shifts, and the
would-be PII leakage. Strict-filter records remain pinned to Edge, matching
the deployed behaviour.

## Performance

- Mean / p50 / p95 per-record processing time in the core pipeline and the
  derived single-thread throughput estimate (cf. the paper's ingest
  throughput analysis), plus per-record processing time over time.
- **Export decisions CSV** — the full decision log for offline analysis
  (same columns as `data/reference/sensor_storage.csv` and more).
- **Reset all data** — clears both storage tiers and the log.
