"""The simulator's run modes.

By default devices stream continuously - like a real deployment - until the
user presses Stop. A bounded run with a fixed record count is still
available and still terminates on its own.
"""

import time


def _status(simulator):
    return simulator.get("/api/status").get_json()


def _wait_for(predicate, timeout=6.0, interval=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_continuous_is_the_default(simulator):
    resp = simulator.post(
        "/api/simulate",
        json={"devices": [{"id": "thp", "interval_ms": 50}], "target": "direct"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["continuous"] is True
    assert body["total"] is None

    status = _status(simulator)
    assert status["running"] is True
    assert status["total"] is None, "a continuous run has no fixed total"


def test_continuous_run_keeps_streaming_until_stopped(simulator):
    simulator.post(
        "/api/simulate",
        json={
            "devices": [
                {"id": "thp", "interval_ms": 50},
                {"id": "door1", "interval_ms": 50},
            ],
            "continuous": True,
            "target": "direct",
        },
    )

    # well past any fixed default (20 records/device) - it must not stop there
    assert _wait_for(lambda: _status(simulator)["sent"] > 60), _status(simulator)
    first = _status(simulator)["sent"]
    assert _wait_for(lambda: _status(simulator)["sent"] > first + 10)
    assert _status(simulator)["running"] is True

    simulator.post("/api/stop")
    assert _wait_for(lambda: _status(simulator)["running"] is False)

    settled = _status(simulator)["sent"]
    time.sleep(0.6)
    assert _status(simulator)["sent"] == settled, "workers kept sending after Stop"


def test_stop_reports_what_was_sent(simulator):
    simulator.post(
        "/api/simulate",
        json={"devices": [{"id": "thp", "interval_ms": 50}], "target": "direct"},
    )
    assert _wait_for(lambda: _status(simulator)["sent"] > 3)
    body = simulator.post("/api/stop").get_json()
    assert body["status"] == "stopped"
    assert body["sent"] > 3


def test_fixed_count_still_works(simulator):
    resp = simulator.post(
        "/api/simulate",
        json={
            "devices": [{"id": "thp", "count": 5, "interval_ms": 20}],
            "continuous": False,
            "target": "direct",
        },
    )
    assert resp.get_json()["total"] == 5

    assert _wait_for(lambda: _status(simulator)["running"] is False)
    status = _status(simulator)
    assert status["sent"] == 5
    assert status["total"] == 5
    assert status["continuous"] is False


def test_legacy_payload_with_counts_stays_bounded(simulator):
    """The original API - device counts, no mode flag - is unchanged."""
    resp = simulator.post(
        "/api/simulate",
        json={
            "devices": [
                {"id": "thp", "count": 3, "interval_ms": 20},
                {"id": "door1", "count": 2, "interval_ms": 20},
            ],
            "target": "direct",
        },
    )
    assert resp.get_json()["total"] == 5
    assert _wait_for(lambda: _status(simulator)["running"] is False)
    assert _status(simulator)["sent"] == 5


def test_null_count_means_continuous(simulator):
    resp = simulator.post(
        "/api/simulate",
        json={"devices": [{"id": "thp", "count": None, "interval_ms": 50}], "target": "direct"},
    )
    assert resp.get_json()["total"] is None
    assert _status(simulator)["continuous"] is True


def test_status_reports_a_running_rate(simulator):
    simulator.post(
        "/api/simulate",
        json={"devices": [{"id": "thp", "interval_ms": 50}], "target": "direct"},
    )
    assert _wait_for(lambda: _status(simulator)["rate_per_s"] > 0, timeout=4)
    status = _status(simulator)
    assert status["elapsed_s"] > 0
    simulator.post("/api/stop")


def test_records_reach_the_pipeline(simulator):
    simulator.post(
        "/api/simulate",
        json={"devices": [{"id": "thp", "count": 3, "interval_ms": 20}], "continuous": False},
    )
    assert _wait_for(lambda: _status(simulator)["running"] is False)
    assert len(simulator.sent) >= 3
    assert simulator.sent[0]["contextAttribute"] == "thp"


def test_a_second_run_is_refused_while_one_is_active(simulator):
    simulator.post(
        "/api/simulate",
        json={"devices": [{"id": "thp", "interval_ms": 50}], "target": "direct"},
    )
    assert _wait_for(lambda: _status(simulator)["running"] is True)
    resp = simulator.post("/api/simulate", json={"devices": [{"id": "door1"}]})
    assert resp.status_code == 409
