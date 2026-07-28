import json


def _ingest_all(client, records, source="test"):
    for r in records:
        resp = client.post(
            "/api/all_streams", json=r, headers={"X-QPrime-Source": source}
        )
        assert resp.status_code == 201, resp.get_json()


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "ok"
    assert body["cloud_mode"] in ("real", "simulated")


def test_ingest_and_summary(client, sample_records):
    _ingest_all(client, sample_records)
    resp = client.get("/api/metrics/summary")
    body = resp.get_json()
    assert body["total"] == len(sample_records)
    placements = body["placements"]
    assert placements["edge"] + placements["cloud"] + placements["both"] == len(sample_records)
    assert body["pii_leaked_to_cloud"] == 0  # paper config leaks nothing
    devices = {d["device_name"] for d in body["devices"]}
    assert "LabTHPSensor" in devices


def test_ekuiper_envelope_shapes(client, sample_records):
    record = sample_records[1]
    # eKuiper sendSingle: {"json": {...}}
    resp = client.post("/api/all_streams", json={"json": record})
    assert resp.status_code == 201
    # eKuiper batched: [{"json": "<string>"}]
    resp = client.post("/api/all_streams", json=[{"json": json.dumps(record)}])
    assert resp.status_code == 201


def test_config_roundtrip(client):
    resp = client.get("/api/config")
    cfg = resp.get_json()
    assert cfg["weight_mode"] == "per_sensor"
    resp = client.put(
        "/api/config",
        json={"weight_mode": "global_direct",
              "global_criteria_weights": {"temporal": 0.2, "spatial": 0.3, "privacy": 0.5}},
    )
    assert resp.status_code == 200
    assert resp.get_json()["weight_mode"] == "global_direct"
    resp = client.put("/api/config", json={"weight_mode": "nonsense"})
    assert resp.status_code == 400


def test_ahp_endpoint(client):
    resp = client.post(
        "/api/config/ahp",
        json={"judgements": {"temporal_vs_spatial": 2, "temporal_vs_privacy": 3,
                             "spatial_vs_privacy": 2}},
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert abs(sum(body["weights"].values()) - 1.0) < 1e-3
    assert body["consistent"] is True
    assert body["applied"] is False


def test_replay_sensitivity(client, sample_records):
    _ingest_all(client, sample_records)
    resp = client.post(
        "/api/analysis/replay",
        json={"weights": {"temporal": 0.16, "spatial": 0.54, "privacy": 0.30}},
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["total"] == len(sample_records)
    # content-led weights push non-strict records to cloud
    assert body["placements"]["cloud"] > 0
    # strict Tello record stays at Edge
    tello_rows = [r for r in body["rows"] if "Tello" in (r["device_name"] or "")]
    assert all(r["replayed"] == "Edge" for r in tello_rows)


def test_export_csv(client, sample_records):
    _ingest_all(client, sample_records)
    resp = client.get("/api/export/decisions.csv")
    assert resp.status_code == 200
    text = resp.data.decode()
    assert text.startswith("ingested_at_ms,")
    assert len(text.strip().splitlines()) == len(sample_records) + 1


def test_reset(client, sample_records):
    _ingest_all(client, sample_records)
    resp = client.post("/api/admin/reset")
    assert resp.status_code == 200
    assert client.get("/api/metrics/summary").get_json()["total"] == 0
