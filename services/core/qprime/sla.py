"""Quality-of-Context (QoC) / SLA evaluation.

Faithful port of the experiment code (``SLAs.py``): five QoC factors are
scored in ``[0, 1]`` per record:

- **timeliness**   1 - latency/threshold (per-stream latency thresholds)
- **completeness** fraction of schema-expected fields present
- **correctness**  light type/range checks
- **resolution**   derived from the reported ``refreshRate``
- **significance** event-content heuristic (heartbeat/status score low)

Two evaluation modes are supported, as in the paper's ingest-throughput
analysis:

- ``full``    evaluate every record against the schema set (default)
- ``cached``  compute a per-sensor baseline once, then validate cheaply
              (adaptive EWMA latency thresholds; kept in memory here rather
              than a cache file, which the paper flagged as an I/O bottleneck)
"""

import json
import os
import threading
import time
from glob import glob
from typing import Any, Dict, Optional

from .config import RuntimeConfig

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.environ.get("QPRIME_SCHEMA_DIR", os.path.join(BASE_DIR, "schema"))

_schema_lock = threading.RLock()
_expected_keys: Optional[Dict[str, list]] = None

# In-memory baseline cache for `cached` mode (per sensor key).
_baseline_lock = threading.RLock()
_baselines: Dict[str, Dict[str, Any]] = {}


# ----------------------------------------------------------------- schemas
def _collect(obj, prefix=""):
    keys = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            new_prefix = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                keys.extend(_collect(v, new_prefix))
            elif isinstance(v, list) and v:
                first = v[0]
                if isinstance(first, dict):
                    keys.extend(_collect(first, new_prefix))
                else:
                    keys.append(new_prefix)
            else:
                keys.append(new_prefix)
    return keys


def expected_keys() -> Dict[str, list]:
    """Load (once) the expected key paths per stream from ``schema/``."""
    global _expected_keys
    with _schema_lock:
        if _expected_keys is None:
            result: Dict[str, list] = {}
            for path in glob(os.path.join(SCHEMA_DIR, "*-schema.json")):
                try:
                    with open(path, "r") as sf:
                        schema = json.load(sf)
                except Exception:
                    continue
                name = os.path.basename(path).replace("-schema.json", "")
                result[name.lower()] = _collect(schema)
            _expected_keys = result
        return _expected_keys


def reset_baselines() -> None:
    """Clear cached-mode baselines (used by /api/admin/reset)."""
    with _baseline_lock:
        _baselines.clear()


# ----------------------------------------------------------------- helpers
def _has_path(obj, path):
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True


def _latency_threshold(stream_key: str, cfg: Dict[str, Any]) -> int:
    thresholds = {
        str(k).lower(): int(v)
        for k, v in (cfg.get("latency_thresholds") or {}).items()
    }
    if stream_key in thresholds:
        return thresholds[stream_key]
    for k in thresholds:
        if k in stream_key or stream_key in k:
            return thresholds[k]
    return int(cfg.get("default_latency_threshold_ms", 30))


def _find_expected(stream_key: str):
    exp = expected_keys()
    if stream_key in exp:
        return exp[stream_key]
    for k in exp:
        if k in stream_key or stream_key in k:
            return exp[k]
    return ["timestamp"]


def _sensor_key(data: dict) -> str:
    resource = data.get("resource", {}) or {}
    for k in ("device_id", "sensor_id", "device_name"):
        v = resource.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    return (data.get("contextAttribute") or "").strip().lower() or "unknown"


def _ts_to_ms(ts) -> Optional[int]:
    if not isinstance(ts, (int, float)):
        return None
    ts_int = int(ts)
    return ts_int if ts_int > 1_000_000_000_000 else ts_int * 1000


# --------------------------------------------------------------- full mode
def compute_slas(data: dict, cfg: Dict[str, Any]) -> dict:
    """Full QoC evaluation of a record. Returns per-factor scores + passes."""
    pass_threshold = float(cfg.get("pass_threshold", 0.6))
    stream_key = (data.get("contextAttribute") or "").lower()

    # Timeliness
    latency_ms = None
    timeliness_score = 0.0
    ts_ms = _ts_to_ms(data.get("timestamp"))
    if ts_ms is not None:
        latency_ms = max(0, int(time.time() * 1000) - ts_ms)
        max_allowed_ms = _latency_threshold(stream_key, cfg)
        timeliness_score = max(0.0, 1.0 - (latency_ms / max(max_allowed_ms, 1)))

    # Completeness
    exp = _find_expected(stream_key)
    present = sum(1 for k in exp if _has_path(data, k))
    completeness_score = present / len(exp) if exp else 0.0

    # Correctness
    correctness_checks = []
    cv = data.get("contextValue", {}) or {}
    if "distance" in cv:
        try:
            d = float(cv.get("distance"))
            correctness_checks.append(1.0 if 0 <= d < 10000 else 0.0)
        except Exception:
            correctness_checks.append(0.0)
    if "event" in cv:
        correctness_checks.append(1.0 if isinstance(cv.get("event"), str) else 0.0)
    correctness_checks.append(1.0 if _has_path(data, "resource.device_id") else 0.0)
    correctness_score = (
        sum(correctness_checks) / len(correctness_checks) if correctness_checks else 0.0
    )

    # Resolution
    refresh = data.get("refreshRate")
    if isinstance(refresh, (int, float)) and refresh > 0:
        r = float(refresh)
        resolution_score = 1.0 - min(max((r - 1) / 10000.0, 0.0), 1.0)
    else:
        resolution_score = 0.5

    # Significance
    low_priority = {"heartbeat", "status", "ok"}
    event_val = (cv.get("event") or "").lower()
    if event_val and event_val not in low_priority:
        significance_score = 1.0
    elif event_val in low_priority:
        significance_score = 0.2
    else:
        significance_score = 0.5

    def passed(score):
        return bool(score >= pass_threshold)

    return {
        "timeliness": {
            "score": round(timeliness_score, 3),
            "latency_ms": int(latency_ms) if latency_ms is not None else None,
            "passed": passed(timeliness_score),
        },
        "completeness": {
            "score": round(completeness_score, 3),
            "present": present,
            "expected": len(exp),
            "passed": passed(completeness_score),
        },
        "correctness": {"score": round(correctness_score, 3), "passed": passed(correctness_score)},
        "resolution": {"score": round(resolution_score, 3), "passed": passed(resolution_score)},
        "significance": {"score": round(significance_score, 3), "passed": passed(significance_score)},
    }


# ------------------------------------------------------------- cached mode
def get_or_validate_sla(data: dict, cfg: Dict[str, Any]) -> dict:
    """Baseline-cached QoC evaluation (paper's `get_or_validate_sla`).

    First record per sensor computes the full SLA and stores a compact
    baseline; subsequent records run lightweight checks with an adaptive
    (EWMA-based) latency threshold.
    """
    sensor = _sensor_key(data)
    stream_key = (data.get("contextAttribute") or "").lower()
    now_ms = int(time.time() * 1000)

    with _baseline_lock:
        baseline = _baselines.get(sensor)

        if baseline is None:
            slas = compute_slas(data, cfg)

            def collect_paths(obj, prefix=""):
                paths = []
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        new_p = f"{prefix}.{k}" if prefix else k
                        if isinstance(v, dict):
                            paths.extend(collect_paths(v, new_p))
                        else:
                            paths.append(new_p)
                return paths

            expected_paths = [
                p
                for p in collect_paths(data)
                if p.startswith("resource") or p.startswith("contextValue") or p == "timestamp"
            ]
            thr = _latency_threshold(stream_key, cfg)
            _baselines[sensor] = {
                "stream_key": stream_key,
                "latency_threshold_ms": thr,
                "latency_base_ms": thr,
                "latency_ewma_ms": None,
                "latency_samples": 0,
                "expected_paths": expected_paths,
                "resolution_baseline_ms": data.get("refreshRate"),
                "expect_distance": "distance" in (data.get("contextValue", {}) or {}),
                "expect_event": "event" in (data.get("contextValue", {}) or {}),
                "updated_at_ms": now_ms,
            }
            return slas

        # Subsequent records: light validation against the baseline
        ts_ms = _ts_to_ms(data.get("timestamp"))
        latency_ms = max(0, now_ms - ts_ms) if ts_ms is not None else None

        max_allowed_ms = int(baseline.get("latency_threshold_ms") or 30)
        base_ms = int(baseline.get("latency_base_ms") or max_allowed_ms)
        alpha = 0.2
        if latency_ms is not None:
            prev_ewma = baseline.get("latency_ewma_ms")
            ewma = (
                (alpha * float(latency_ms)) + (1 - alpha) * float(prev_ewma)
                if isinstance(prev_ewma, (int, float))
                else float(latency_ms)
            )
            baseline["latency_ewma_ms"] = ewma
            baseline["latency_samples"] = int(baseline.get("latency_samples") or 0) + 1
            factor = 1.5
            min_cap = max(10, int(0.5 * base_ms))
            max_cap = int(3.0 * base_ms)
            adaptive_threshold = max(min_cap, min(max_cap, int(factor * ewma)))
            provisional_pass = latency_ms <= max_allowed_ms
            if not provisional_pass:
                baseline["latency_threshold_ms"] = adaptive_threshold
            elif baseline["latency_samples"] >= 5:
                max_allowed_ms = adaptive_threshold
                baseline["latency_threshold_ms"] = max_allowed_ms

        timeliness_pass = bool(latency_ms is not None and latency_ms <= max_allowed_ms)
        timeliness_score = 1.0 if timeliness_pass else 0.0

        exp_paths = baseline.get("expected_paths") or []
        present = sum(1 for p in exp_paths if _has_path(data, p))
        expected_cnt = len(exp_paths)
        completeness_score = (present / expected_cnt) if expected_cnt else 0.0
        completeness_pass = completeness_score >= 0.6

        cv = data.get("contextValue", {}) or {}
        correctness_checks = []
        if baseline.get("expect_distance"):
            try:
                d = float(cv.get("distance"))
                correctness_checks.append(1.0 if 0 <= d < 10000 else 0.0)
            except Exception:
                correctness_checks.append(0.0)
        if baseline.get("expect_event"):
            correctness_checks.append(1.0 if isinstance(cv.get("event"), str) else 0.0)
        correctness_checks.append(1.0 if _has_path(data, "resource.device_id") else 0.0)
        correctness_score = (
            (sum(correctness_checks) / len(correctness_checks)) if correctness_checks else 0.0
        )
        correctness_pass = correctness_score >= 0.6

        refresh = data.get("refreshRate")
        base_refresh = baseline.get("resolution_baseline_ms")
        if (
            isinstance(base_refresh, (int, float))
            and isinstance(refresh, (int, float))
            and refresh > 0
        ):
            resolution_pass = refresh <= (1.5 * float(base_refresh))
            resolution_score = 1.0 if resolution_pass else 0.0
        elif isinstance(refresh, (int, float)) and refresh > 0:
            resolution_pass = refresh <= 10000
            resolution_score = 1.0 if resolution_pass else 0.0
        else:
            resolution_pass = False
            resolution_score = 0.5

        low_priority = {"heartbeat", "status", "ok"}
        event_val = (cv.get("event") or "").lower()
        if event_val and event_val not in low_priority:
            significance_score = 1.0
        elif event_val in low_priority:
            significance_score = 0.2
        else:
            significance_score = 0.5
        significance_pass = significance_score >= 0.6

        baseline["updated_at_ms"] = now_ms

        return {
            "timeliness": {
                "score": round(timeliness_score, 3),
                "latency_ms": int(latency_ms) if latency_ms is not None else None,
                "passed": timeliness_pass,
            },
            "completeness": {
                "score": round(completeness_score, 3),
                "present": present,
                "expected": expected_cnt,
                "passed": completeness_pass,
            },
            "correctness": {"score": round(correctness_score, 3), "passed": correctness_pass},
            "resolution": {"score": round(resolution_score, 3), "passed": resolution_pass},
            "significance": {"score": round(significance_score, 3), "passed": significance_pass},
        }


def evaluate(data: dict, runtime: RuntimeConfig) -> dict:
    """Evaluate a record using the configured SLA mode."""
    cfg = runtime.snapshot()
    if cfg.get("sla_mode") == "cached":
        return get_or_validate_sla(data, cfg)
    return compute_slas(data, cfg)
