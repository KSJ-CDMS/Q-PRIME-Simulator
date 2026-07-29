"""Q-PRIME AI / NLP application service.

Turns a natural-language question about the IoT deployment into SQL, asks
the Q-PRIME core for the rows, and summarises the answer.

The query spans the **whole edge-cloud continuum**: the core's
``GET /api/all_streams`` reads records placed at the edge *and* records the
placement decision sent to the cloud (real or simulated) behind one
``continuum`` view, and reports how many rows came from each tier. Edge-only
and cloud-only remain available as explicit filters.

Summaries are produced by the rule-based ``InfSummary`` - no LLM, no
network. ``LLMInference`` (Ollama) is optional and only used when
``USE_LLM_SUMMARY`` is enabled.

Run standalone:  python app.py            (listens on :5500)
In Docker:       see services/nlp/Dockerfile
"""

import os
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS

import AINatural
import InfSummary

load_dotenv()

app = Flask(__name__)
CORS(app)

API_URL = os.getenv("EDGE_SERVER_API", "http://qprime-core:5005/api/all_streams")
EPOCH_SCALE = os.getenv("EPOCH_SCALE", "s").lower().strip() or "s"
QUERY_TIMEOUT_S = int(os.getenv("QUERY_TIMEOUT_S", "60"))
USE_LLM_SUMMARY = os.getenv("USE_LLM_SUMMARY", "").strip().lower() in ("1", "true", "yes")

# What the core is asked for, per scope.
SCOPE_TO_IS_CLOUD = {"continuum": "continuum", "edge": "false", "cloud": "true"}


def now_ms() -> int:
    return int(time.time() * 1000)


def _empty(scope: str, query: str = "", message: Optional[str] = None, code: int = 400):
    body = {
        "sql-query": None,
        "nl-query": query,
        "sensor-data": {"success": False, "result": [], "results": []},
        "inferred-results": {"ok": False, "text": message or "", "meta": {"scope": scope}},
        "layer": scope,
        "scope": scope,
        "edge-count": 0,
        "cloud-count": 0,
        "status": {"code": code, "message": message},
    }
    return jsonify(body), code


def tier_note(edge_count: int, cloud_count: int) -> str:
    """'(12 records: 9 edge, 3 cloud)' - where the answer's data came from."""
    total = int(edge_count or 0) + int(cloud_count or 0)
    if total <= 0:
        return ""
    noun = "record" if total == 1 else "records"
    return f" ({total} {noun}: {edge_count} edge, {cloud_count} cloud)"


def summary_envelope(summary: Any, scope: str, edge_count: int = 0, cloud_count: int = 0) -> Dict[str, Any]:
    """Normalise a summary to ``{ok, text, meta}`` and record the tier split.

    The tier note goes on the headline sentence, which is what the chat UI
    renders: "Latest THP reading ... (12 records: 9 edge, 3 cloud)".
    """
    if isinstance(summary, dict):
        envelope = dict(summary)
        envelope.setdefault("ok", True)
        envelope.setdefault("meta", {})
    else:
        envelope = {"ok": True, "text": str(summary or ""), "meta": {}}

    note = tier_note(edge_count, cloud_count)
    text = envelope.get("text") or ""
    if note and text:
        lines = text.split("\n")
        # skip the summariser's "Summary" banner - the note belongs on the
        # first sentence, which is the line the chat UI renders
        index = 0
        while index < len(lines) and (
            not lines[index].strip() or lines[index].strip().lower() == "summary"
        ):
            index += 1
        if index < len(lines):
            lines[index] = lines[index].rstrip() + note
        else:
            lines.append(note.strip())
        envelope["text"] = "\n".join(lines)

    meta = dict(envelope.get("meta") or {})
    meta.update({"scope": scope, "edge_count": edge_count, "cloud_count": cloud_count})
    envelope["meta"] = meta
    return envelope


def fetch_rows(sql: str, scope: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], int, int]:
    """Ask the Q-PRIME core for the rows this SQL selects."""
    response = requests.get(
        API_URL,
        params={
            "query": sql,
            "isCloud": SCOPE_TO_IS_CLOUD.get(scope, "continuum"),
            "query_timestamp": now_ms(),
        },
        timeout=QUERY_TIMEOUT_S,
    )
    payload = response.json()
    rows = payload.get("results")
    if rows is None:
        rows = payload.get("result") or []
    # 'result' is the key the original deployment's UI reads
    payload["result"] = rows
    payload["results"] = rows
    payload["success"] = not payload.get("error")
    return (
        payload,
        rows,
        int(payload.get("edge_count") or 0),
        int(payload.get("cloud_count") or 0),
    )


def summarize(rows: List[Dict[str, Any]], question: str, sql: str) -> str:
    if USE_LLM_SUMMARY:
        try:
            import LLMInference

            summary = LLMInference.summarize_short_safe(
                rows, sql, question, timeout=10, fallback=""
            )
            if summary:
                return summary
        except Exception as exc:
            print(f"[nlp] LLM summary unavailable ({exc}); using the rule-based summariser")
    return InfSummary.summarize_for_api(rows, question, EPOCH_SCALE)


@app.route("/api/health")
def health():
    try:
        base = API_URL.rsplit("/api/", 1)[0]
        core_ok = requests.get(f"{base}/api/health", timeout=3).ok
    except Exception:
        core_ok = False
    return jsonify(
        {
            "status": "ok",
            "service": "qprime-nlp",
            "core_url": API_URL,
            "core_connected": core_ok,
            "default_scope": AINatural.CONTINUUM,
            "table": AINatural.get_table_fqn(),
            "llm_summary": USE_LLM_SUMMARY,
        }
    )


@app.route("/api/query", methods=["POST"])
def query():
    """
    Main query endpoint that handles both natural language and SQL queries.

    Request body:
    {
        "query":   "user query string",
        "type":    "natural" | "sql",
        "isCloud": true | false | "continuum"   (optional; default continuum)
    }
    """
    try:
        if not request.is_json:
            return _empty(AINatural.CONTINUUM, message="Request must be JSON")

        data = request.get_json() or {}
        user_query = data.get("query")
        query_type = data.get("type")
        scope = AINatural.normalize_scope(
            data.get("scope", data.get("isCloud", AINatural.CONTINUUM))
        )

        if not user_query:
            return _empty(scope, message="Query is required")

        # Vague / chit-chat: answer without touching the continuum at all.
        if not AINatural.is_actionable(user_query):
            print(f"[nlp] non-actionable or vague query: {user_query!r}")
            try:
                inferred = InfSummary.summarize_for_api([], user_query, EPOCH_SCALE)
            except Exception as exc:
                inferred = (
                    "Assistant: I can help you explore IoT data across the edge-cloud "
                    "continuum. Try: 'latest misty', 'door openings yesterday', "
                    f"'average temperature past 3 days'. ({exc})"
                )
            return (
                jsonify(
                    {
                        "sql-query": None,
                        "nl-query": user_query,
                        "sensor-data": {"success": True, "result": [], "results": []},
                        "inferred-results": summary_envelope(inferred, scope),
                        "layer": scope,
                        "scope": scope,
                        "edge-count": 0,
                        "cloud-count": 0,
                        "status": True,
                    }
                ),
                200,
            )

        print(f"\n[nlp] processing ({scope}): {user_query}")
        sql_query = AINatural.generate_sql(user_query, is_cloud=scope)
        print(f"[nlp] generated SQL: {sql_query}")

        edge_count = cloud_count = 0
        sensor_data: Dict[str, Any] = {"success": False, "result": [], "results": []}
        try:
            sensor_data, rows, edge_count, cloud_count = fetch_rows(sql_query, scope)
            if sensor_data.get("error"):
                inferred = summary_envelope(
                    {"ok": False, "text": f"Query error: {sensor_data['error']}"}, scope
                )
            else:
                print(f"[nlp] {len(rows)} row(s): {edge_count} edge, {cloud_count} cloud")
                inferred = summary_envelope(
                    summarize(rows, user_query, sql_query), scope, edge_count, cloud_count
                )
        except Exception as exc:
            inferred = summary_envelope({"ok": False, "text": f"Inference error: {exc}"}, scope)

        return (
            jsonify(
                {
                    "sql-query": sql_query,
                    "nl-query": user_query if query_type == "natural" else "",
                    "sensor-data": sensor_data,
                    "inferred-results": inferred,
                    "layer": scope,
                    "scope": scope,
                    "edge-count": edge_count,
                    "cloud-count": cloud_count,
                    "status": True,
                }
            ),
            200,
        )

    except Exception as exc:
        print(f"[nlp] error: {exc}")
        return _empty(AINatural.CONTINUUM, message=str(exc), code=500)


if __name__ == "__main__":
    port = int(os.getenv("NLP_PORT", "5500"))
    app.run(host="0.0.0.0", port=port)
