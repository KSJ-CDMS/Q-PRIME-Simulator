"""Aggregations over the decision log that back the dashboard API."""

import statistics
from collections import defaultdict
from typing import Any, Dict, List, Optional

from . import ahp
from .config import RuntimeConfig

QOC_FACTORS = ("timeliness", "completeness", "correctness", "resolution", "significance")


def summary(decisions: List[Dict[str, Any]], backend: str, cloud_real: bool) -> Dict[str, Any]:
    per_device: Dict[str, Dict[str, Any]] = {}
    placements = defaultdict(int)
    pii_total = 0
    pii_leaked = 0
    proc_times = []
    latencies = []

    for d in decisions:
        dev = d.get("device_name") or d.get("sensor_key") or "unknown"
        entry = per_device.setdefault(
            dev,
            {
                "device_name": dev,
                "sensor_key": d.get("sensor_key"),
                "count": 0,
                "edge": 0,
                "cloud": 0,
                "both": 0,
                "pii": 0,
                "pii_leaked": 0,
                "avg_score_edge": [],
                "avg_score_cloud": [],
                "qoc": {f: [] for f in QOC_FACTORS},
                "last_decision": None,
                "privacy_weight": d.get("privacy_weight"),
            },
        )
        entry["count"] += 1
        decision = (d.get("decision") or "").lower()
        placements[decision] += 1
        if decision == "edge":
            entry["edge"] += 1
        elif decision == "cloud":
            entry["cloud"] += 1
        elif decision == "both":
            entry["both"] += 1
        if d.get("pii_detected"):
            pii_total += 1
            entry["pii"] += 1
            if decision in ("cloud", "both"):
                pii_leaked += 1
                entry["pii_leaked"] += 1
        if isinstance(d.get("score_edge"), (int, float)):
            entry["avg_score_edge"].append(d["score_edge"])
        if isinstance(d.get("score_cloud"), (int, float)):
            entry["avg_score_cloud"].append(d["score_cloud"])
        qoc = d.get("qoc_metrics") or {}
        for f in QOC_FACTORS:
            v = qoc.get(f)
            if isinstance(v, (int, float)):
                entry["qoc"][f].append(v)
        if isinstance(d.get("processing_ms"), (int, float)):
            proc_times.append(d["processing_ms"])
        if isinstance(d.get("latency_ms"), (int, float)):
            latencies.append(d["latency_ms"])
        entry["last_decision"] = d.get("decision")
        entry["privacy_weight"] = d.get("privacy_weight", entry["privacy_weight"])

    devices = []
    for dev, e in sorted(per_device.items()):
        devices.append(
            {
                "device_name": e["device_name"],
                "sensor_key": e["sensor_key"],
                "count": e["count"],
                "edge": e["edge"],
                "cloud": e["cloud"],
                "both": e["both"],
                "pii": e["pii"],
                "pii_leaked": e["pii_leaked"],
                "privacy_weight": e["privacy_weight"],
                "last_decision": e["last_decision"],
                "avg_score_edge": round(statistics.mean(e["avg_score_edge"]), 4)
                if e["avg_score_edge"]
                else None,
                "avg_score_cloud": round(statistics.mean(e["avg_score_cloud"]), 4)
                if e["avg_score_cloud"]
                else None,
                "avg_qoc": {
                    f: (round(statistics.mean(vals), 4) if vals else None)
                    for f, vals in e["qoc"].items()
                },
            }
        )

    def pct(values, p):
        if not values:
            return None
        values = sorted(values)
        idx = min(len(values) - 1, max(0, int(round(p / 100 * (len(values) - 1)))))
        return round(values[idx], 3)

    return {
        "total": len(decisions),
        "placements": {
            "edge": placements.get("edge", 0),
            "cloud": placements.get("cloud", 0),
            "both": placements.get("both", 0),
        },
        "pii_records": pii_total,
        "pii_leaked_to_cloud": pii_leaked,
        "devices": devices,
        "processing_ms": {
            "mean": round(statistics.mean(proc_times), 3) if proc_times else None,
            "p50": pct(proc_times, 50),
            "p95": pct(proc_times, 95),
        },
        "ingest_latency_ms": {
            "mean": round(statistics.mean(latencies), 3) if latencies else None,
            "p50": pct(latencies, 50),
            "p95": pct(latencies, 95),
        },
        "storage_backend": backend,
        "cloud_mode": "real" if cloud_real else "simulated",
    }


def timeseries(decisions: List[Dict[str, Any]], bucket_ms: int = 5000) -> Dict[str, Any]:
    """Bucketed time series: per-bucket placement counts + mean QoC factors."""
    buckets: Dict[int, Dict[str, Any]] = {}
    for d in decisions:
        ts = d.get("ingested_at_ms")
        if not isinstance(ts, (int, float)):
            continue
        b = int(ts // bucket_ms * bucket_ms)
        e = buckets.setdefault(
            b,
            {"t": b, "edge": 0, "cloud": 0, "both": 0, "qoc": {f: [] for f in QOC_FACTORS}},
        )
        dec = (d.get("decision") or "").lower()
        if dec in ("edge", "cloud", "both"):
            e[dec] += 1
        qoc = d.get("qoc_metrics") or {}
        for f in QOC_FACTORS:
            v = qoc.get(f)
            if isinstance(v, (int, float)):
                e["qoc"][f].append(v)

    out = []
    for b in sorted(buckets):
        e = buckets[b]
        out.append(
            {
                "t": e["t"],
                "edge": e["edge"],
                "cloud": e["cloud"],
                "both": e["both"],
                "qoc": {
                    f: (round(statistics.mean(vals), 4) if vals else None)
                    for f, vals in e["qoc"].items()
                },
            }
        )
    return {"bucket_ms": bucket_ms, "series": out}


def replay(
    decisions: List[Dict[str, Any]],
    weights: Optional[Dict[str, float]] = None,
    matrix: Optional[List[List[float]]] = None,
    privacy_floor: float = 0.0,
    strict_privacy_all_pii: bool = False,
) -> Dict[str, Any]:
    """Re-place already-processed records under alternative criteria weights.

    This is the dashboard's *sensitivity explorer*: it recomputes
    ``S_edge`` / ``S_cloud`` from each logged record's stored QoC metrics
    and privacy weight - without re-ingesting anything - and reports how
    placements and privacy leakage would change.
    """
    cr = None
    if matrix is not None:
        ahp.validate_matrix(matrix)
        W, _lm, _ci, cr = ahp.ahp_weights_and_consistency(matrix)
    elif weights is not None:
        raw = [
            float(weights.get("temporal", 1.0)),
            float(weights.get("spatial", 1.0)),
            float(weights.get("privacy", 1.0)),
        ]
        total = sum(raw) if sum(raw) != 0 else 1.0
        W = [w / total for w in raw]
    else:
        raise ValueError("provide either weights or matrix")

    if privacy_floor and W[2] < privacy_floor:
        W = list(W)
        W[2] = privacy_floor
        s = sum(W)
        W = [w / s for w in W]

    w_t, w_s, w_p = W
    placements = defaultdict(int)
    per_device: Dict[str, Dict[str, int]] = {}
    pii_leaked = 0
    pii_total = 0
    changed = 0
    rows = []

    for d in decisions:
        qoc = d.get("qoc_metrics") or {}
        pw = d.get("privacy_weight")
        strict = bool(d.get("strict_override"))
        pii = bool(d.get("pii_detected"))
        if pii:
            pii_total += 1

        if strict or (strict_privacy_all_pii and pii):
            new_dec = "Edge"
            s_edge = s_cloud = None
        else:
            temporal = [(qoc.get("timeliness") or 0.0), (qoc.get("resolution") or 0.0)]
            spatial = [
                (qoc.get("completeness") or 0.0),
                (qoc.get("correctness") or 0.0),
                (qoc.get("significance") or 0.0),
            ]
            qt = sum(temporal) / len(temporal)
            qs = sum(spatial) / len(spatial)
            s_edge = w_t * qt + w_p * float(pw or 0.0)
            s_cloud = w_s * qs
            if s_edge > s_cloud:
                new_dec = "Edge"
            elif s_cloud > s_edge:
                new_dec = "Cloud"
            else:
                new_dec = "Both"

        placements[new_dec.lower()] += 1
        dev = d.get("device_name") or d.get("sensor_key") or "unknown"
        pd = per_device.setdefault(dev, {"edge": 0, "cloud": 0, "both": 0, "changed": 0})
        pd[new_dec.lower()] += 1
        if new_dec != d.get("decision"):
            changed += 1
            pd["changed"] += 1
        if pii and new_dec in ("Cloud", "Both"):
            pii_leaked += 1
        rows.append(
            {
                "device_name": dev,
                "original": d.get("decision"),
                "replayed": new_dec,
                "score_edge": round(s_edge, 4) if isinstance(s_edge, float) else None,
                "score_cloud": round(s_cloud, 4) if isinstance(s_cloud, float) else None,
            }
        )

    return {
        "weights": {"temporal": round(w_t, 4), "spatial": round(w_s, 4), "privacy": round(w_p, 4)},
        "consistency_ratio": round(cr, 4) if cr is not None else None,
        "total": len(decisions),
        "placements": {
            "edge": placements.get("edge", 0),
            "cloud": placements.get("cloud", 0),
            "both": placements.get("both", 0),
        },
        "changed_vs_original": changed,
        "pii_records": pii_total,
        "pii_leaked_to_cloud": pii_leaked,
        "per_device": per_device,
        "rows": rows[-500:],
    }
