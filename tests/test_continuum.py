"""The continuum query API: SQL over both storage tiers at once.

``GET /api/all_streams`` is what the AI/NLP application service talks to. It
must answer from the edge store *and* the (simulated) cloud tier behind one
table, and report how many records each tier contributed.
"""

import pytest


def _ingest(client, records):
    for record in records:
        assert client.post("/api/all_streams", json=record).status_code == 201


def _query(client, sql, **params):
    resp = client.get("/api/all_streams", query_string={"query": sql, **params})
    return resp, resp.get_json()


def _decisions(client):
    return {d["device_name"]: d["decision"] for d in client.get("/api/records").get_json()["records"]}


def test_continuum_spans_both_tiers(client, sample_records):
    """The paper's six records split across the tiers; one query sees them all."""
    _ingest(client, sample_records)
    decisions = list(_decisions(client).values())
    assert "Edge" in decisions and "Cloud" in decisions, "fixture must exercise both tiers"

    resp, body = _query(client, 'SELECT COUNT(*) AS n FROM "sdc-lab-database".sdc_lab_sensor_data;')
    assert resp.status_code == 200
    assert body["results"] == [{"n": len(sample_records)}]
    assert body["edge_count"] > 0
    assert body["cloud_count"] > 0
    assert body["edge_count"] + body["cloud_count"] == len(sample_records)


def test_continuum_rows_are_tagged_with_their_tier(client, sample_records):
    _ingest(client, sample_records)
    _, body = _query(client, "SELECT * FROM sensors;")
    tiers = {row["storage_location"] for row in body["results"]}
    assert tiers == {"edge", "cloud"}


def test_cloud_only_record_is_reachable(client, sample_records):
    """A record 'sent to cloud (simulated)' must still answer queries."""
    _ingest(client, sample_records)
    cloud_devices = [d for d, v in _decisions(client).items() if v == "Cloud"]
    assert cloud_devices

    device = cloud_devices[0]
    sql = f"SELECT resource.device_name FROM sensors WHERE resource.device_name = '{device}';"
    _, body = _query(client, sql)
    assert body["cloud_count"] >= 1
    assert body["results"], "record placed in the cloud tier was not reachable"
    # struct fields keep their leaf name, as the paper's Athena table did
    assert body["results"][0]["device_name"] == device


def test_scope_filters_narrow_to_one_tier(client, sample_records):
    _ingest(client, sample_records)
    sql = "SELECT COUNT(*) AS n FROM sensors;"

    _, continuum = _query(client, sql)
    _, edge = _query(client, sql, isCloud="false")
    _, cloud = _query(client, sql, isCloud="true")
    _, hybrid = _query(client, sql, isCloud="hybrid")

    assert continuum["scope"] == "continuum"
    assert hybrid["scope"] == "continuum"
    assert edge["scope"] == "edge" and cloud["scope"] == "cloud"
    assert edge["results"][0]["n"] + cloud["results"][0]["n"] == continuum["results"][0]["n"]
    assert cloud["edge_count"] == 0 and edge["cloud_count"] == 0


def test_missing_iscloud_defaults_to_the_whole_continuum(client, sample_records):
    _ingest(client, sample_records)
    _, body = _query(client, "SELECT COUNT(*) AS n FROM sensors;")
    assert body["scope"] == "continuum"
    assert body["results"][0]["n"] == len(sample_records)


def test_presto_sql_is_translated(client, sample_records):
    """The generated SQL is Presto/Athena dialect with struct-style columns."""
    _ingest(client, sample_records)
    sql = (
        'SELECT from_unixtime("timestamp") AS ts, resource.device_name, contextvalue.event\n'
        "FROM \"sdc-lab-database\".sdc_lab_sensor_data\n"
        "WHERE from_unixtime(\"timestamp\") >= NOW() - INTERVAL '24' HOUR\n"
        '  AND from_unixtime("timestamp") < NOW()\n'
        'ORDER BY "timestamp" DESC;'
    )
    resp, body = _query(client, sql)
    assert resp.status_code == 200, body
    assert body["results"]
    assert {"ts", "device_name", "event", "storage_location"} <= set(body["results"][0])


def test_aggregate_reports_the_tier_split_of_the_records_it_counted(client, sample_records):
    _ingest(client, sample_records)
    _, body = _query(
        client,
        "SELECT COUNT(*) AS door_events FROM sensors "
        "WHERE resource.device_name IN ('LabDoorSensor_1', 'LabDoorSensor_2');",
    )
    counted = body["results"][0]["door_events"]
    assert counted > 0
    assert body["edge_count"] + body["cloud_count"] == counted


def test_response_envelope(client, sample_records):
    _ingest(client, sample_records)
    resp = client.get(
        "/api/all_streams",
        query_string={"query": "SELECT * FROM sensors;", "query_timestamp": 1234567890},
    )
    body = resp.get_json()
    assert set(body) >= {
        "query", "query_timestamp", "results", "edge_count", "cloud_count", "response_timestamp"
    }
    assert body["query_timestamp"] == 1234567890
    assert body["response_timestamp"] > 0


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE edge_store;",
        "DELETE FROM sensors;",
        "UPDATE sensors SET timestamp = 0;",
        "INSERT INTO sensors VALUES (1);",
    ],
)
def test_write_statements_are_refused(client, sql):
    resp, body = _query(client, sql)
    assert resp.status_code == 400
    assert body["error"]
    assert body["results"] == []


def test_missing_query_is_rejected(client):
    resp = client.get("/api/all_streams")
    assert resp.status_code == 400
    assert "query" in resp.get_json()["error"]


def test_broken_sql_reports_an_error_without_crashing(client, sample_records):
    _ingest(client, sample_records)
    resp, body = _query(client, "SELECT no_such_column FROM sensors;")
    assert resp.status_code == 400
    assert body["error"]


def test_millisecond_timestamps_are_normalised(client, sample_records):
    """Records carry seconds or milliseconds; from_unixtime must work either way."""
    record = dict(sample_records[0])
    record["timestamp"] = int(sample_records[0]["timestamp"])  # fixture is in ms
    _ingest(client, [record])

    _, body = _query(
        client,
        'SELECT "timestamp" AS ts FROM sensors LIMIT 1;',
    )
    ts = body["results"][0]["ts"]
    assert 1_000_000_000 < ts < 100_000_000_000, f"timestamp not normalised to seconds: {ts}"


def test_reset_clears_the_continuum(client, sample_records):
    _ingest(client, sample_records)
    client.post("/api/admin/reset")
    _, body = _query(client, "SELECT COUNT(*) AS n FROM sensors;")
    assert body["results"][0]["n"] == 0
    assert body["edge_count"] == 0 and body["cloud_count"] == 0
