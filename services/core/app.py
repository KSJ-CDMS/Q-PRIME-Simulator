"""Q-PRIME core processing service.

Receives context records (from EdgeX via the eKuiper rule, from real
devices, or from the simulator), evaluates the five QoC factors, decides
Edge/Cloud placement using criteria weights + privacy, stores the record in
the decided tier, and logs a fully-explained decision document for the
dashboard.

``/api/all_streams`` carries both halves of that contract:

- ``POST`` ingests a context record (the pipeline above);
- ``GET``  answers SQL over the **whole edge-cloud continuum** - the query
  API the AI/NLP application service (``services/nlp``) talks to.

Run standalone:  python app.py            (listens on :5005)
In Docker:       see services/core/Dockerfile
"""

import csv
import io
import json
import os
import threading
import time

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request

from qprime import __version__
from qprime import ahp as ahp_mod
from qprime import athena as athena_mod
from qprime import decision as decision_mod
from qprime import metrics as metrics_mod
from qprime import sla as sla_mod
from qprime.config import runtime_config
from qprime.continuum import QueryError, mirror
from qprime.storage import flatten_payload, now_ms, stores

load_dotenv()

app = Flask(__name__)

START_MS = now_ms()

REBUILD_LIMIT = int(os.getenv("QPRIME_MIRROR_REBUILD_LIMIT", "50000"))


def _rebuild_mirror():
    try:
        stores.rebuild_mirror(limit=REBUILD_LIMIT)
    except Exception as exc:  # pragma: no cover - best effort at start-up
        print(f"[core] continuum mirror rebuild skipped: {exc}")


threading.Thread(target=_rebuild_mirror, daemon=True).start()


@app.after_request
def cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    return resp


# --------------------------------------------------------------------- meta
@app.route("/")
def index():
    return jsonify(
        {
            "service": "qprime-core",
            "version": __version__,
            "uptime_ms": now_ms() - START_MS,
            "storage_backend": stores.backend,
            "cloud_mode": "real" if stores.cloud.real else "simulated",
        }
    )


@app.route("/api/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "storage_backend": stores.backend,
            "cloud_mode": "real" if stores.cloud.real else "simulated",
            "counts": stores.counts(),
            "continuum_query": mirror.available,
            "athena_query": athena_mod.enabled(),
        }
    )


# ------------------------------------------------------------------- ingest
def _unwrap(payload):
    """Accept the same envelope shapes as the paper's deployment.

    - raw context JSON object
    - {"json": "<stringified record>"}          (eKuiper REST sink, sendSingle)
    - [{"json": "<stringified record>"}]        (eKuiper REST sink, batched)
    - "<stringified record>"
    """
    if isinstance(payload, list) and payload:
        payload = payload[0].get("json", payload[0]) if isinstance(payload[0], dict) else payload[0]
    elif isinstance(payload, dict) and "json" in payload:
        payload = payload["json"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    return payload


@app.route("/api/all_streams", methods=["GET", "POST", "OPTIONS"])
def all_streams():
    """Ingest a context record (POST) or query the continuum (GET)."""
    if request.method == "OPTIONS":
        return ("", 204)
    if request.method == "GET":
        return stream_query()
    return stream_ingest()


def stream_ingest():
    t0 = time.perf_counter()
    try:
        data = _unwrap(request.get_json(force=True, silent=False))
        if not isinstance(data, dict):
            return jsonify({"error": "payload must be a JSON object"}), 400
        stream_type = data.get("contextAttribute")
        if not stream_type:
            return jsonify({"error": "missing contextAttribute"}), 400

        # 1) QoC / SLA evaluation
        try:
            data["sla"] = sla_mod.evaluate(data, runtime_config)
        except Exception as exc:
            print(f"[ingest] SLA evaluation failed: {exc}")
            data["sla"] = None

        # 2) Placement decision
        result = decision_mod.decide(data, runtime_config)
        decision = result["decision"]

        # 3) Store in the decided tier(s)
        flat = flatten_payload(stream_type, data)
        cloud_mode = None
        cloud_ok = None
        if decision in ("Edge", "Both"):
            stores.edge_insert(flat)
        if decision in ("Cloud", "Both"):
            cloud_mode, cloud_ok, _detail = stores.cloud.send(flat)
            stores.cloud_insert(flat, simulated=(cloud_mode == "simulated"))

        # 4) Log the decision for the dashboard
        processing_ms = (time.perf_counter() - t0) * 1000.0
        sla = data.get("sla") or {}
        latency_ms = None
        if isinstance(sla.get("timeliness"), dict):
            latency_ms = sla["timeliness"].get("latency_ms")
        doc = {
            "ingested_at_ms": now_ms(),
            "stream_type": stream_type,
            "device_name": (data.get("resource") or {}).get("device_name")
            or (data.get("resource") or {}).get("device_id")
            or stream_type,
            "source": data.get("_source") or request.headers.get("X-QPrime-Source") or "unknown",
            "latency_ms": latency_ms,
            "processing_ms": round(processing_ms, 3),
            "cloud_mode": cloud_mode,
            "cloud_ok": cloud_ok,
            **result,
        }
        stores.log_decision(doc)

        return (
            jsonify(
                {
                    "message": f"{str(stream_type).upper()} data processed",
                    "decision": decision,
                    "cloud_mode": cloud_mode,
                    "score_edge": result.get("score_edge"),
                    "score_cloud": result.get("score_cloud"),
                    "pii_detected": result.get("pii_detected"),
                }
            ),
            201,
        )
    except Exception as exc:
        print(f"[ingest] error: {exc}")
        return jsonify({"error": "ingest failed", "details": str(exc)}), 500


# -------------------------------------------------------------------- query
# The AI/NLP service targets one tier only when the user explicitly asks for
# it; everything else - including no preference at all - spans the continuum.
SCOPE_ALIASES = {
    "true": "cloud", "1": "cloud", "cloud": "cloud", "yes": "cloud",
    "false": "edge", "0": "edge", "edge": "edge", "no": "edge",
}


def query_scope(raw) -> str:
    return SCOPE_ALIASES.get(str(raw).strip().lower(), "continuum")


def stream_query():
    """SQL over the edge-cloud continuum.

    Params: ``query`` (Presto/Athena SQL), ``isCloud``
    (``true`` | ``false`` | ``hybrid`` | ``continuum``, default continuum),
    ``query_timestamp`` (ms, echoed back).
    """
    sql = (request.args.get("query") or "").strip()
    scope = query_scope(request.args.get("isCloud"))
    try:
        query_timestamp = int(request.args.get("query_timestamp") or now_ms())
    except (TypeError, ValueError):
        query_timestamp = now_ms()

    envelope = {
        "query": sql,
        "query_timestamp": query_timestamp,
        "results": [],
        "edge_count": 0,
        "cloud_count": 0,
        "scope": scope,
    }
    if not sql:
        envelope["error"] = "missing 'query' parameter"
        envelope["response_timestamp"] = now_ms()
        return jsonify(envelope), 400

    try:
        result = mirror.query(sql, scope)
    except QueryError as exc:
        envelope["error"] = str(exc)
        envelope["response_timestamp"] = now_ms()
        return jsonify(envelope), 400
    except Exception as exc:
        print(f"[query] error: {exc}")
        envelope["error"] = f"query failed: {exc}"
        envelope["response_timestamp"] = now_ms()
        return jsonify(envelope), 500

    results = result["results"]
    cloud_count = result["cloud_count"]
    # A real cloud tier keeps its records off this machine - reach for them.
    if scope in ("continuum", "cloud") and athena_mod.enabled():
        remote = athena_mod.query(sql)
        results = results + remote
        cloud_count += len(remote)

    envelope.update(
        {
            "results": results,
            "edge_count": result["edge_count"],
            "cloud_count": cloud_count,
            "count": len(results),
            "executed_sql": result["executed_sql"],
            "response_timestamp": now_ms(),
        }
    )
    return jsonify(envelope)


# ------------------------------------------------------------------- config
@app.route("/api/config", methods=["GET", "PUT", "OPTIONS"])
def config_endpoint():
    if request.method == "OPTIONS":
        return ("", 204)
    if request.method == "GET":
        return jsonify(runtime_config.snapshot())
    try:
        patch = request.get_json(force=True) or {}
        updated = runtime_config.update(patch)
        return jsonify(updated)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/config/ahp", methods=["POST", "OPTIONS"])
def config_ahp():
    """Evaluate a pairwise matrix; optionally apply it as the active weights.

    Body: {"matrix": [[...3x3...]]} or
          {"judgements": {"temporal_vs_spatial": x, "temporal_vs_privacy": y,
                          "spatial_vs_privacy": z}},
          plus optional {"apply": true}.
    """
    if request.method == "OPTIONS":
        return ("", 204)
    try:
        body = request.get_json(force=True) or {}
        if "matrix" in body:
            A = body["matrix"]
        else:
            j = body.get("judgements") or {}
            A = ahp_mod.matrix_from_judgements(
                float(j.get("temporal_vs_spatial", 1.0)),
                float(j.get("temporal_vs_privacy", 1.0)),
                float(j.get("spatial_vs_privacy", 1.0)),
            )
        ahp_mod.validate_matrix(A)
        W, lambda_max, CI, CR = ahp_mod.ahp_weights_and_consistency(A)
        result = {
            "matrix": A,
            "weights": {"temporal": round(W[0], 4), "spatial": round(W[1], 4), "privacy": round(W[2], 4)},
            "lambda_max": round(lambda_max, 4),
            "consistency_index": round(CI, 4),
            "consistency_ratio": round(CR, 4),
            "consistent": CR < 0.10,
            "applied": False,
        }
        if body.get("apply"):
            runtime_config.update({"ahp_matrix": A, "weight_mode": "global_ahp"})
            result["applied"] = True
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


# ------------------------------------------------------------------ metrics
@app.route("/api/records")
def records():
    limit = int(request.args.get("limit", 200))
    device = request.args.get("device")
    since = request.args.get("since_ms")
    docs = stores.decisions(limit=limit, device=device, since_ms=int(since) if since else None)
    return jsonify({"count": len(docs), "records": docs})


@app.route("/api/metrics/summary")
def metrics_summary():
    docs = stores.decisions(limit=int(request.args.get("limit", 5000)))
    return jsonify(metrics_mod.summary(docs, stores.backend, stores.cloud.real))


@app.route("/api/metrics/timeseries")
def metrics_timeseries():
    docs = stores.decisions(limit=int(request.args.get("limit", 5000)))
    bucket = int(request.args.get("bucket_ms", 5000))
    return jsonify(metrics_mod.timeseries(docs, bucket_ms=bucket))


@app.route("/api/analysis/replay", methods=["POST", "OPTIONS"])
def analysis_replay():
    if request.method == "OPTIONS":
        return ("", 204)
    try:
        body = request.get_json(force=True) or {}
        docs = stores.decisions(limit=int(body.get("limit", 5000)))
        result = metrics_mod.replay(
            docs,
            weights=body.get("weights"),
            matrix=body.get("matrix"),
            privacy_floor=float(body.get("privacy_floor", 0.0) or 0.0),
            strict_privacy_all_pii=bool(body.get("strict_privacy_all_pii", False)),
        )
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/export/decisions.csv")
def export_csv():
    docs = stores.decisions(limit=int(request.args.get("limit", 20000)))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ingested_at_ms", "device_name", "stream_type", "source", "decision", "reason",
            "score_edge", "score_cloud", "weight_temporal", "weight_spatial", "weight_privacy",
            "weight_source", "consistency_ratio", "privacy_weight", "privacy_level",
            "strict_override", "pii_detected", "timeliness", "completeness", "correctness",
            "resolution", "significance", "latency_ms", "processing_ms", "cloud_mode",
        ]
    )
    for d in docs:
        w = d.get("weights") or {}
        q = d.get("qoc_metrics") or {}
        writer.writerow(
            [
                d.get("ingested_at_ms"), d.get("device_name"), d.get("stream_type"),
                d.get("source"), d.get("decision"), d.get("reason"),
                d.get("score_edge"), d.get("score_cloud"),
                w.get("temporal"), w.get("spatial"), w.get("privacy"),
                d.get("weight_source"), d.get("consistency_ratio"),
                d.get("privacy_weight"), d.get("privacy_level"),
                d.get("strict_override"), d.get("pii_detected"),
                q.get("timeliness"), q.get("completeness"), q.get("correctness"),
                q.get("resolution"), q.get("significance"),
                d.get("latency_ms"), d.get("processing_ms"), d.get("cloud_mode"),
            ]
        )
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=qprime_decisions.csv"},
    )


# -------------------------------------------------------------------- admin
@app.route("/api/admin/reset", methods=["POST", "OPTIONS"])
def admin_reset():
    if request.method == "OPTIONS":
        return ("", 204)
    stores.reset()
    sla_mod.reset_baselines()
    return jsonify({"status": "reset"})


@app.route("/api/admin/reload-config", methods=["POST", "OPTIONS"])
def admin_reload_config():
    if request.method == "OPTIONS":
        return ("", 204)
    runtime_config.reload()
    return jsonify(runtime_config.snapshot())


if __name__ == "__main__":
    port = int(os.getenv("QPRIME_CORE_PORT", "5005"))
    app.run(host="0.0.0.0", port=port, threaded=True)
