"""Edge store, cloud connector, and decision log.

Edge tier
    MongoDB (as in the paper's deployment). If MongoDB is unreachable the
    service degrades gracefully to an in-memory ring buffer so the stack
    still demos end-to-end.

Cloud tier
    If AWS credentials are configured (``AWS_ACCESS_KEY_ID`` +
    ``AWS_ACCESS_SECRET`` in the environment / ``.env``), records routed to
    the cloud are genuinely pushed to the configured Kinesis stream, exactly
    like the paper's deployment (Kinesis -> Firehose -> S3 -> Athena).
    Without credentials the cloud tier is *simulated*: the record is kept in
    a local "cloud (simulated)" collection and clearly labelled as such in
    the UI - no data leaves the machine.

Decision log
    Every processed record produces one decision document powering the
    dashboard's live metrics and the sensitivity replay analysis.

Continuum mirror
    Whatever tier a record lands in, it is also mirrored into the embedded
    DuckDB SQL surface (``continuum.py``) so the AI/NLP application service
    can query the whole edge-cloud continuum with one statement.
"""

import json
import os
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional

from qprime.continuum import mirror

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "qprime")
MONGO_STREAM_COLLECTION = os.getenv("MONGO_STREAM_COLLECTION", "edge_sensor_data")
MONGO_CLOUD_SIM_COLLECTION = os.getenv("MONGO_CLOUD_SIM_COLLECTION", "cloud_sim_sensor_data")
MONGO_DECISIONS_COLLECTION = os.getenv("MONGO_DECISIONS_COLLECTION", "qprime_decisions")

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
KINESIS_STREAM_NAME = os.getenv("KINESIS_STREAM_NAME", "edgex-devices")

MEMORY_CAP = int(os.getenv("QPRIME_MEMORY_CAP", "20000"))


def now_ms() -> int:
    return int(time.time() * 1000)


def flatten_payload(stream_type: str, data: dict) -> dict:
    """Flatten contextValue/entity/resource for storage (paper's projection)."""
    cv = data.get("contextValue", {}) or {}
    ent = data.get("entity", {}) or {}
    res = data.get("resource", {}) or {}
    flat = dict(data)
    for k, v in cv.items():
        flat[f"contextvalue_{k}"] = json.dumps(v) if isinstance(v, (dict, list)) else v
    for k, v in ent.items():
        flat[f"entity_{k}"] = json.dumps(v) if isinstance(v, (dict, list)) else v
    for k, v in res.items():
        flat[f"resource_{k}"] = json.dumps(v) if isinstance(v, (dict, list)) else v
    flat["stream_type"] = stream_type
    return flat


class CloudConnector:
    """Real AWS Kinesis push when credentials exist; simulated otherwise."""

    def __init__(self):
        self._client = None
        self._checked = False
        self._lock = threading.Lock()

    @property
    def real(self) -> bool:
        return self._get_client() is not None

    def _get_client(self):
        with self._lock:
            if not self._checked:
                self._checked = True
                key = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
                secret = (
                    os.getenv("AWS_ACCESS_SECRET", "").strip()
                    or os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
                )
                if key and secret:
                    try:
                        import boto3  # imported lazily: optional dependency path

                        self._client = boto3.client(
                            "kinesis",
                            region_name=AWS_REGION,
                            aws_access_key_id=key,
                            aws_secret_access_key=secret,
                        )
                    except Exception as exc:  # pragma: no cover
                        print(f"[cloud] boto3 unavailable / misconfigured: {exc}")
                        self._client = None
            return self._client

    def send(self, flat_record: dict):
        """Return ``(mode, ok, detail)`` where mode is 'real' or 'simulated'."""
        client = self._get_client()
        if client is None:
            return "simulated", True, "no cloud credentials configured - simulated"
        try:
            resp = client.put_record(
                StreamName=KINESIS_STREAM_NAME,
                Data=json.dumps(flat_record, default=str),
                PartitionKey="iot-device",
            )
            return "real", True, resp.get("SequenceNumber", "ok")
        except Exception as exc:
            return "real", False, str(exc)


class Stores:
    """Unified access to the edge store, simulated cloud store and log."""

    def __init__(self):
        self._mongo = None
        self._mongo_tried = False
        self._lock = threading.Lock()
        self.cloud = CloudConnector()
        # memory fallbacks
        self._mem_edge = deque(maxlen=MEMORY_CAP)
        self._mem_cloud_sim = deque(maxlen=MEMORY_CAP)
        self._mem_decisions = deque(maxlen=MEMORY_CAP)

    # ------------------------------------------------------------- backends
    def _db(self):
        with self._lock:
            if not self._mongo_tried:
                self._mongo_tried = True
                try:
                    from pymongo import MongoClient

                    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2500)
                    client.admin.command("ping")
                    self._mongo = client[MONGO_DB_NAME]
                    print(f"[storage] MongoDB connected: {MONGO_URI}")
                except Exception as exc:
                    print(f"[storage] MongoDB unavailable ({exc}); using in-memory store")
                    self._mongo = None
            return self._mongo

    @property
    def backend(self) -> str:
        return "mongodb" if self._db() is not None else "memory"

    # --------------------------------------------------------------- writes
    def edge_insert(self, flat_record: dict) -> bool:
        doc = dict(flat_record)
        mirror.insert(doc, "edge")
        db = self._db()
        if db is not None:
            try:
                db[MONGO_STREAM_COLLECTION].insert_one(dict(doc))
                return True
            except Exception as exc:
                print(f"[storage] edge insert failed: {exc}")
        self._mem_edge.append(doc)
        return True

    def cloud_insert(self, flat_record: dict, simulated: bool = True) -> bool:
        """Cloud-tier write.

        A *simulated* cloud record is kept locally in its own collection (it
        never leaves the machine); a *real* one has already been pushed to
        Kinesis by the cloud connector. Either way it joins the continuum
        mirror, so the AI/NLP service can reach it.
        """
        doc = dict(flat_record)
        doc["_cloud_simulated"] = simulated
        mirror.insert(doc, "cloud")
        if not simulated:
            return True
        db = self._db()
        if db is not None:
            try:
                db[MONGO_CLOUD_SIM_COLLECTION].insert_one(dict(doc))
                return True
            except Exception as exc:
                print(f"[storage] cloud-sim insert failed: {exc}")
        self._mem_cloud_sim.append(doc)
        return True

    # kept for callers of the original API
    def cloud_sim_insert(self, flat_record: dict) -> bool:
        return self.cloud_insert(flat_record, simulated=True)

    def log_decision(self, doc: dict) -> None:
        db = self._db()
        if db is not None:
            try:
                db[MONGO_DECISIONS_COLLECTION].insert_one(dict(doc))
                return
            except Exception as exc:
                print(f"[storage] decision log failed: {exc}")
        self._mem_decisions.append(dict(doc))

    # ---------------------------------------------------------------- reads
    def decisions(
        self,
        limit: int = 1000,
        device: Optional[str] = None,
        since_ms: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        db = self._db()
        if db is not None:
            query: Dict[str, Any] = {}
            if device:
                query["device_name"] = device
            if since_ms:
                query["ingested_at_ms"] = {"$gte": int(since_ms)}
            cur = (
                db[MONGO_DECISIONS_COLLECTION]
                .find(query, {"_id": 0})
                .sort("ingested_at_ms", -1)
                .limit(int(limit))
            )
            return list(cur)[::-1]
        out = [
            d
            for d in self._mem_decisions
            if (not device or d.get("device_name") == device)
            and (not since_ms or d.get("ingested_at_ms", 0) >= since_ms)
        ]
        return out[-int(limit):]

    def counts(self) -> Dict[str, int]:
        db = self._db()
        if db is not None:
            try:
                return {
                    "edge_records": db[MONGO_STREAM_COLLECTION].count_documents({}),
                    "cloud_sim_records": db[MONGO_CLOUD_SIM_COLLECTION].count_documents({}),
                    "decisions": db[MONGO_DECISIONS_COLLECTION].count_documents({}),
                }
            except Exception:
                pass
        return {
            "edge_records": len(self._mem_edge),
            "cloud_sim_records": len(self._mem_cloud_sim),
            "decisions": len(self._mem_decisions),
        }

    # -------------------------------------------------------------- mirror
    def rebuild_mirror(self, limit: int = 50000) -> int:
        """Repopulate the continuum SQL mirror from the durable store.

        Called at start-up so a restart does not lose the query history the
        AI/NLP service can reach.
        """
        db = self._db()
        if db is None:
            return mirror.rebuild(list(self._mem_edge), list(self._mem_cloud_sim))
        try:
            edge = list(
                db[MONGO_STREAM_COLLECTION].find({}, {"_id": 0})
                .sort("timestamp", -1).limit(int(limit))
            )
            cloud = list(
                db[MONGO_CLOUD_SIM_COLLECTION].find({}, {"_id": 0})
                .sort("timestamp", -1).limit(int(limit))
            )
        except Exception as exc:
            print(f"[storage] mirror rebuild failed: {exc}")
            return 0
        return mirror.rebuild(reversed(edge), reversed(cloud))

    # ---------------------------------------------------------------- admin
    def reset(self) -> None:
        db = self._db()
        if db is not None:
            try:
                db[MONGO_STREAM_COLLECTION].delete_many({})
                db[MONGO_CLOUD_SIM_COLLECTION].delete_many({})
                db[MONGO_DECISIONS_COLLECTION].delete_many({})
            except Exception as exc:
                print(f"[storage] reset failed: {exc}")
        self._mem_edge.clear()
        self._mem_cloud_sim.clear()
        self._mem_decisions.clear()
        mirror.reset()


stores = Stores()
