"""Queryable SQL mirror of the whole edge-cloud continuum.

The paper's deployment exposed a *single* SQL surface over both tiers: the
AI/NLP application service (``services/nlp``) turns a natural-language
question into Presto/Athena SQL and asks the Q-PRIME core for the rows -
without having to know whether the placement decision kept a record at the
edge or shipped it to the cloud.

This module maintains that surface. Every ingested record is mirrored into
an embedded DuckDB database:

- ``edge_store``   - records the decision placed at the **Edge**,
- ``cloud_store``  - records the decision sent to the **Cloud** (really,
  when AWS credentials are configured, or "simulated" otherwise),
- ``continuum``    - a view over both, tagged with ``storage_location``.

Incoming SQL is Presto/Athena dialect: it is transpiled to DuckDB with
sqlglot, its table reference is mapped onto the requested scope, and
struct-style column references (``resource.device_name``,
``contextvalue.event``) are folded onto the flat columns produced by
``storage.flatten_payload``.

MongoDB remains the system of record - the mirror is rebuilt from it on
start-up so query history survives a restart.
"""

import json
import os
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

EDGE_TABLE = "edge_store"
CLOUD_TABLE = "cloud_store"
EDGE_VIEW = "edge_records"
CLOUD_VIEW = "cloud_records"
CONTINUUM_VIEW = "continuum"

DUCKDB_PATH = os.getenv("QPRIME_DUCKDB_PATH", ":memory:")
QUERY_ROW_LIMIT = int(os.getenv("QPRIME_QUERY_ROW_LIMIT", "5000"))
REBUILD_LIMIT = int(os.getenv("QPRIME_MIRROR_REBUILD_LIMIT", "50000"))

# Column references the NL->SQL generator emits as if the record were a
# nested struct; they map onto the flattened columns.
STRUCT_PREFIXES = ("contextvalue", "resource", "entity")

# Bare column names of the paper's Athena table, kept as view aliases so the
# SQL recorded in the original deployment keeps working unchanged.
FLAT_ALIASES = {
    "device_name": "resource_device_name",
    "device_id": "resource_device_id",
    "ip_address": "resource_ip_address",
    "sensor_id": "resource_sensor_id",
    "gateway_id": "entity_gateway_id",
    "location": "entity_location",
    "event": "contextvalue_event",
    "person": "contextvalue_person",
    "temperature": "contextvalue_temperature",
    "humidity": "contextvalue_humidity",
    "pressure": "contextvalue_pressure",
    "distance": "contextvalue_distance",
    "yaw": "contextvalue_yaw",
    "pitch": "contextvalue_pitch",
}

BASE_COLUMNS: List[Tuple[str, str]] = [
    ("timestamp", "BIGINT"),
    ("ingested_at_ms", "BIGINT"),
    ("contextattribute", "VARCHAR"),
    ("stream_type", "VARCHAR"),
    ("contextvalue", "VARCHAR"),
    ("entity", "VARCHAR"),
    ("resource", "VARCHAR"),
    ("refreshrate", "BIGINT"),
    ("privacy_filter", "VARCHAR"),
    ("source", "VARCHAR"),
    ("cloud_simulated", "BOOLEAN"),
]

# Record keys that never make useful query columns.
SKIP_KEYS = {"sla", "_id"}
RENAMED_KEYS = {"_source": "source", "_cloud_simulated": "cloud_simulated"}


class QueryError(ValueError):
    """Raised for SQL the mirror refuses to run."""


def to_epoch_seconds(value: Any) -> Optional[int]:
    """Records carry seconds or milliseconds - normalise to seconds."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    if num > 1e17:  # nanoseconds
        num /= 1e9
    elif num > 1e14:  # microseconds
        num /= 1e6
    elif num > 1e11:  # milliseconds
        num /= 1e3
    return int(num)


def _column_name(key: str) -> str:
    return RENAMED_KEYS.get(key, key).lower()


def _duck_type(value: Any) -> str:
    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, (int, float)):
        return "DOUBLE"
    return "VARCHAR"


def _coerce(value: Any, duck_type: str) -> Tuple[Any, bool]:
    """Return ``(coerced, ok)``; ``ok=False`` asks the caller to widen."""
    if value is None:
        return None, True
    if duck_type == "VARCHAR":
        if isinstance(value, str):
            return value, True
        if isinstance(value, (dict, list)):
            return json.dumps(value, default=str), True
        return str(value), True
    if duck_type == "BOOLEAN":
        return (value, True) if isinstance(value, bool) else (None, False)
    if isinstance(value, (dict, list, bool)):
        return None, False
    try:
        return (int(value), True) if duck_type == "BIGINT" else (float(value), True)
    except (TypeError, ValueError):
        return None, False


def _json_safe(value: Any) -> Any:
    """Make a DuckDB result value JSON-serialisable."""
    import datetime as _dt
    import decimal as _dec
    import uuid as _uuid

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, _dec.Decimal):
        return float(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, _dt.timedelta):
        return value.total_seconds()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    if isinstance(value, _uuid.UUID):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


class ContinuumMirror:
    """DuckDB mirror of both storage tiers behind one SQL view."""

    def __init__(self):
        self._con = None
        self._lock = threading.RLock()
        self._columns: Dict[str, str] = {}
        self._available: Optional[bool] = None
        self.rebuilt = False

    # ----------------------------------------------------------- lifecycle
    def _connect(self):
        if self._con is not None or self._available is False:
            return self._con
        try:
            import duckdb
        except Exception as exc:  # pragma: no cover - optional dependency path
            print(f"[continuum] DuckDB unavailable ({exc}); SQL querying disabled")
            self._available = False
            return None
        self._con = duckdb.connect(DUCKDB_PATH)
        self._available = True
        self._columns = dict(BASE_COLUMNS)
        cols = ", ".join(f'"{c}" {t}' for c, t in BASE_COLUMNS)
        for table in (EDGE_TABLE, CLOUD_TABLE):
            self._con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({cols})")
        existing = {
            r[0].lower(): r[1]
            for r in self._con.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                f"WHERE table_name = '{EDGE_TABLE}'"
            ).fetchall()
        }
        self._columns.update(existing)
        self._rebuild_views()
        return self._con

    @property
    def available(self) -> bool:
        with self._lock:
            return self._connect() is not None

    def _rebuild_views(self) -> None:
        cols = list(self._columns)
        for view, table, tier in (
            (EDGE_VIEW, EDGE_TABLE, "edge"),
            (CLOUD_VIEW, CLOUD_TABLE, "cloud"),
        ):
            parts = [f'"{c}"' for c in cols]
            parts.append(f"'{tier}' AS storage_location")
            for alias, source in FLAT_ALIASES.items():
                if source in self._columns and alias not in self._columns:
                    parts.append(f'"{source}" AS "{alias}"')
            self._con.execute(
                f"CREATE OR REPLACE VIEW {view} AS SELECT {', '.join(parts)} FROM {table}"
            )
        self._con.execute(
            f"CREATE OR REPLACE VIEW {CONTINUUM_VIEW} AS "
            f"SELECT * FROM {EDGE_VIEW} UNION ALL SELECT * FROM {CLOUD_VIEW}"
        )

    def _add_column(self, name: str, duck_type: str) -> None:
        for table in (EDGE_TABLE, CLOUD_TABLE):
            self._con.execute(f'ALTER TABLE {table} ADD COLUMN "{name}" {duck_type}')
        self._columns[name] = duck_type
        self._rebuild_views()

    def _widen_column(self, name: str) -> None:
        """Values of mixed types (the simulator's correctness knob emits
        them on purpose) collapse the column to text rather than be lost."""
        for table in (EDGE_TABLE, CLOUD_TABLE):
            self._con.execute(f'ALTER TABLE {table} ALTER COLUMN "{name}" TYPE VARCHAR')
        self._columns[name] = "VARCHAR"
        self._rebuild_views()

    # -------------------------------------------------------------- writes
    def _mirror_row(self, flat: Dict[str, Any], tier: str) -> Dict[str, Any]:
        row: Dict[str, Any] = {}
        for key, value in flat.items():
            if key in SKIP_KEYS:
                continue
            if key.startswith("_") and key not in RENAMED_KEYS:
                continue
            column = _column_name(key)
            if column in row:
                continue
            row[column] = value
        row["timestamp"] = to_epoch_seconds(flat.get("timestamp"))
        row["ingested_at_ms"] = int(time.time() * 1000)
        row["cloud_simulated"] = bool(flat.get("_cloud_simulated")) if tier == "cloud" else False
        if row.get("privacy_filter") is not None:
            row["privacy_filter"] = str(row["privacy_filter"])
        return row

    def insert(self, flat: Dict[str, Any], tier: str) -> bool:
        """Mirror one flattened record into the given tier ('edge'/'cloud')."""
        table = EDGE_TABLE if tier == "edge" else CLOUD_TABLE
        with self._lock:
            con = self._connect()
            if con is None:
                return False
            try:
                row = self._mirror_row(flat, tier)
                for column, value in row.items():
                    if column not in self._columns and value is not None:
                        self._add_column(column, _duck_type(value))
                columns, values = [], []
                for column, value in row.items():
                    duck_type = self._columns.get(column)
                    if duck_type is None:
                        continue
                    coerced, ok = _coerce(value, duck_type)
                    if not ok:
                        self._widen_column(column)
                        coerced, _ = _coerce(value, "VARCHAR")
                    columns.append(column)
                    values.append(coerced)
                placeholders = ", ".join("?" for _ in columns)
                quoted = ", ".join(f'"{c}"' for c in columns)
                con.execute(
                    f"INSERT INTO {table} ({quoted}) VALUES ({placeholders})", values
                )
                return True
            except Exception as exc:
                print(f"[continuum] mirror insert failed: {exc}")
                return False

    def reset(self) -> None:
        with self._lock:
            con = self._connect()
            if con is None:
                return
            for table in (EDGE_TABLE, CLOUD_TABLE):
                con.execute(f"DELETE FROM {table}")
            self.rebuilt = False

    def counts(self) -> Dict[str, int]:
        with self._lock:
            con = self._connect()
            if con is None:
                return {"edge": 0, "cloud": 0}
            return {
                "edge": con.execute(f"SELECT COUNT(*) FROM {EDGE_TABLE}").fetchone()[0],
                "cloud": con.execute(f"SELECT COUNT(*) FROM {CLOUD_TABLE}").fetchone()[0],
            }

    # ------------------------------------------------------------- rebuild
    def rebuild(self, edge_records: Iterable[dict], cloud_records: Iterable[dict]) -> int:
        """Repopulate the mirror from the durable store (called at start-up).

        A store with nothing to restore leaves the mirror untouched, so a
        rebuild racing with live ingestion can never drop a fresh record.
        """
        edge = list(edge_records)
        cloud = list(cloud_records)
        if not edge and not cloud:
            self.rebuilt = True
            return 0
        with self._lock:
            if self._connect() is None:
                return 0
            self.reset()
            total = 0
            for tier, records in (("edge", edge), ("cloud", cloud)):
                for record in records:
                    if self.insert(record, tier):
                        total += 1
            self.rebuilt = True
        print(f"[continuum] rebuilt the SQL mirror from stored history: {total} record(s)")
        return total

    # --------------------------------------------------------------- reads
    def query(self, sql: str, scope: str = "continuum") -> Dict[str, Any]:
        """Run Presto/Athena SQL against the requested slice of the continuum."""
        view = {"edge": EDGE_VIEW, "cloud": CLOUD_VIEW}.get(scope, CONTINUUM_VIEW)
        with self._lock:
            con = self._connect()
            if con is None:
                raise QueryError("SQL querying is unavailable (DuckDB not installed)")
            duck_sql, tree = transpile(sql, view)
            try:
                cursor = con.execute(duck_sql)
                columns = [d[0] for d in cursor.description or []]
                rows = [
                    {c: _json_safe(v) for c, v in zip(columns, values)}
                    for values in cursor.fetchall()
                ]
            except Exception as exc:
                raise QueryError(f"query failed: {exc}") from exc

            counts = {"edge": 0, "cloud": 0}
            if "storage_location" in columns:
                for row in rows:
                    tier = row.get("storage_location")
                    if tier in counts:
                        counts[tier] += 1
            else:
                counts.update(self._attribute(tree, con))
        return {
            "results": rows,
            "edge_count": counts["edge"],
            "cloud_count": counts["cloud"],
            "executed_sql": duck_sql,
            "scope": scope,
        }

    def _attribute(self, tree, con) -> Dict[str, int]:
        """How many records of each tier the query's filter matched.

        Used for aggregates (``SELECT COUNT(*) ...``), where the result rows
        themselves cannot carry a ``storage_location``.
        """
        import sqlglot.expressions as exp

        counts = {"edge": 0, "cloud": 0}
        if not isinstance(tree, exp.Select) or tree.args.get("joins"):
            return counts
        from_clause = _select_arg(tree, "from")
        if from_clause is None:
            return counts
        where = tree.args.get("where")
        sql = (
            "SELECT storage_location, COUNT(*) AS n "
            f"{from_clause.sql(dialect='duckdb')}"
            f"{' ' + where.sql(dialect='duckdb') if where else ''}"
            " GROUP BY 1"
        )
        try:
            for tier, n in con.execute(sql).fetchall():
                if tier in counts:
                    counts[tier] = int(n)
        except Exception as exc:
            print(f"[continuum] tier attribution failed: {exc}")
        return counts


# ------------------------------------------------------------- SQL rewriting
def _select_arg(tree, name: str):
    """sqlglot renamed a few SELECT arguments between majors (``from`` ->
    ``from_``); accept either spelling."""
    return tree.args.get(name) or tree.args.get(f"{name}_")


def transpile(sql: str, view: str) -> Tuple[str, Any]:
    """Presto/Athena SQL -> DuckDB SQL bound to ``view``.

    Returns the DuckDB statement and the rewritten sqlglot tree.
    """
    import sqlglot
    import sqlglot.expressions as exp

    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise QueryError("query is empty")
    if not text.lower().startswith(("select", "with")):
        raise QueryError("only SELECT / WITH queries are allowed")
    try:
        tree = sqlglot.parse_one(text, read="trino")
    except Exception as exc:
        raise QueryError(f"could not parse SQL: {exc}") from exc

    forbidden = (
        exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create,
        exp.Alter, exp.Command, exp.Merge,
    )
    if isinstance(tree, forbidden) or any(tree.find_all(*forbidden)):
        raise QueryError("only read-only queries are allowed")

    _alias_struct_projections(tree, exp)

    # struct-style references -> flattened columns
    for column in tree.find_all(exp.Column):
        table = column.table
        if table and table.lower() in STRUCT_PREFIXES:
            column.set(
                "this", exp.to_identifier(f"{table.lower()}_{column.name.lower()}")
            )
            column.args.pop("table", None)
            column.args.pop("db", None)
            column.args.pop("catalog", None)

    # every table reference resolves to the requested slice of the continuum
    for table in tree.find_all(exp.Table):
        table.args.pop("catalog", None)
        table.args.pop("db", None)
        table.set("this", exp.to_identifier(view))

    _tag_storage_location(tree, exp)

    if isinstance(tree, exp.Select) and not tree.args.get("limit"):
        tree = tree.limit(QUERY_ROW_LIMIT)

    return tree.sql(dialect="duckdb"), tree


def _alias_struct_projections(tree, exp) -> None:
    """``SELECT resource.device_name`` must still come back labelled
    ``device_name``, the way Athena labelled a struct field - the summariser
    recognises the record's own field names, not the storage columns."""
    for select in tree.find_all(exp.Select):
        projections = select.expressions
        if not projections:
            continue
        aliased = []
        for projection in projections:
            if (
                isinstance(projection, exp.Column)
                and projection.table
                and projection.table.lower() in STRUCT_PREFIXES
            ):
                aliased.append(exp.alias_(projection, projection.name.lower()))
            else:
                aliased.append(projection)
        select.set("expressions", aliased)


def _tag_storage_location(tree, exp) -> None:
    """Add ``storage_location`` to plain projections so callers can see which
    tier each row came from. Aggregates keep their shape (the tier split is
    then derived from the query's filter instead)."""
    if not isinstance(tree, exp.Select):
        return
    if tree.args.get("group") or tree.args.get("distinct"):
        return
    projections = tree.expressions
    if not projections:
        return
    for projection in projections:
        if isinstance(projection, exp.Star) or projection.find(exp.Star):
            return  # SELECT * already exposes the column
        if projection.find(exp.AggFunc):
            return
        if isinstance(projection, exp.Column) and projection.name.lower() == "storage_location":
            return
        if projection.alias_or_name.lower() == "storage_location":
            return
    tree.select(exp.column("storage_location"), append=True, copy=False)


mirror = ContinuumMirror()
