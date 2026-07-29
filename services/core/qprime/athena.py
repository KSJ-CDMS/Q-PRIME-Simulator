"""Optional real-cloud query path (AWS Athena).

Out of the box the cloud tier is simulated and the whole continuum lives in
the local DuckDB mirror. When the stack is configured against a real cloud -
the paper's Kinesis -> Firehose -> S3 -> Athena deployment - cloud-routed
records are no longer on this machine, so continuum queries also go out to
Athena and the rows are merged in.

Activated only when ``ATHENA_DB``, ``ATHENA_TABLE`` and AWS credentials are
all present; otherwise every call is a no-op.
"""

import os
import threading
import time
from typing import Any, Dict, List, Optional

ATHENA_DB = os.getenv("ATHENA_DB", "").strip()
ATHENA_TABLE = os.getenv("ATHENA_TABLE", "").strip()
ATHENA_REGION = os.getenv("AWS_REGION", "us-east-1")
ATHENA_OUTPUT = os.getenv("ATHENA_QUERY_RESULTS_BUCKET", "").strip()
ATHENA_TIMEOUT_S = int(os.getenv("ATHENA_QUERY_TIMEOUT_S", "30"))

_client = None
_checked = False
_lock = threading.Lock()


def _get_client():
    global _client, _checked
    with _lock:
        if _checked:
            return _client
        _checked = True
        key = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
        secret = (
            os.getenv("AWS_ACCESS_SECRET", "").strip()
            or os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
        )
        if not (ATHENA_DB and ATHENA_TABLE and ATHENA_OUTPUT and key and secret):
            return None
        try:
            import boto3  # imported lazily: optional dependency path

            _client = boto3.client(
                "athena",
                region_name=ATHENA_REGION,
                aws_access_key_id=key,
                aws_secret_access_key=secret,
            )
            print(f"[athena] real cloud query path enabled: {ATHENA_DB}.{ATHENA_TABLE}")
        except Exception as exc:  # pragma: no cover - optional dependency path
            print(f"[athena] boto3 unavailable / misconfigured: {exc}")
            _client = None
        return _client


def enabled() -> bool:
    return _get_client() is not None


def query(sql: str) -> List[Dict[str, Any]]:
    """Run the original Presto SQL on Athena; return rows (empty on failure)."""
    client = _get_client()
    if client is None:
        return []
    try:
        started = client.start_query_execution(
            QueryString=sql.strip().rstrip(";"),
            QueryExecutionContext={"Database": ATHENA_DB},
            ResultConfiguration={"OutputLocation": ATHENA_OUTPUT},
        )
        execution_id = started["QueryExecutionId"]
        deadline = time.time() + ATHENA_TIMEOUT_S
        while time.time() < deadline:
            status = client.get_query_execution(QueryExecutionId=execution_id)
            state = status["QueryExecution"]["Status"]["State"]
            if state == "SUCCEEDED":
                break
            if state in ("FAILED", "CANCELLED"):
                reason = status["QueryExecution"]["Status"].get("StateChangeReason", state)
                print(f"[athena] query {state}: {reason}")
                return []
            time.sleep(0.5)
        else:
            print("[athena] query timed out")
            return []

        results = client.get_query_results(QueryExecutionId=execution_id)
        meta = results["ResultSet"]["ResultSetMetadata"]["ColumnInfo"]
        columns = [c["Label"] for c in meta]
        rows: List[Dict[str, Any]] = []
        for row in results["ResultSet"]["Rows"][1:]:  # first row repeats the header
            data = row.get("Data", [])
            record: Dict[str, Any] = {
                column: (data[i].get("VarCharValue") if i < len(data) else None)
                for i, column in enumerate(columns)
            }
            record["storage_location"] = "cloud"
            rows.append(record)
        return rows
    except Exception as exc:
        print(f"[athena] query failed: {exc}")
        return []
