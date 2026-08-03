"""Standalone IoT data simulator.

The service generates device-specific context records and posts each record as
JSON to one external HTTP endpoint.
"""

import os
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests
from flask import Flask, jsonify, request, send_from_directory

import devices as devcat


# Pre-wired to the Q-PRIME core service that ships alongside this simulator in
# docker-compose.yml, so a fresh clone needs no configuration. Point it
# somewhere else with SIM_TARGET_URL, or per run from the UI.
DEFAULT_TARGET_URL = os.getenv(
    "SIM_TARGET_URL", "http://qprime-core:5005/api/all_streams"
).strip()
DASHBOARD_URL = os.getenv("SIM_DASHBOARD_URL", "").strip()
REQUEST_TIMEOUT_SECONDS = max(
    0.1, float(os.getenv("SIM_REQUEST_TIMEOUT_SECONDS", "10"))
)

app = Flask(__name__, static_folder="static")

_log: deque = deque(maxlen=500)
_log_lock = threading.Lock()
_log_sequence = 0
_run_lock = threading.Lock()
_run_state: Dict[str, Any] = {
    "running": False,
    "run_id": 0,
    "stop": False,
    "sent": 0,
    "failed": 0,
    "total": None,
    "target_url": None,
    "continuous": True,
    "started_ms": None,
}


class DeliveryError(RuntimeError):
    """Raised when the external endpoint rejects a generated record."""


def log_event(kind: str, message: str, **extra: Any) -> None:
    global _log_sequence
    with _log_lock:
        _log_sequence += 1
        _log.append(
            {
                "id": _log_sequence,
                "ts_ms": int(time.time() * 1000),
                "kind": kind,
                "message": message,
                **extra,
            }
        )


def validate_target_url(value: Any) -> str:
    """Return a normalized absolute HTTP(S) URL or raise ``ValueError``."""
    target_url = str(value or "").strip()
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("target_url must be a complete http:// or https:// URL")
    return target_url


def post_record(record: dict, target_url: str) -> int:
    """POST one record and return its successful HTTP status code."""
    response = requests.post(
        target_url,
        json=record,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if not 200 <= response.status_code < 300:
        detail = " ".join(response.text[:200].split())
        suffix = f": {detail}" if detail else ""
        raise DeliveryError(f"HTTP {response.status_code}{suffix}")
    return response.status_code


def _spec_count(spec: Dict[str, Any], continuous: bool) -> Optional[int]:
    """Return a fixed record count, or ``None`` to stream until stopped."""
    if continuous or spec.get("continuous"):
        return None
    raw = spec.get("count", 20)
    if raw is None:
        return None
    return max(1, int(raw))


def _should_stop(run_id: int) -> bool:
    with _run_lock:
        return bool(_run_state["stop"] or _run_state["run_id"] != run_id)


def _record_result(run_id: int, success: bool) -> bool:
    with _run_lock:
        if _run_state["run_id"] != run_id:
            return False
        key = "sent" if success else "failed"
        _run_state[key] += 1
        return True


def _device_worker(
    run_id: int,
    spec: Dict[str, Any],
    target_url: str,
    continuous: bool,
) -> None:
    dev = devcat.CATALOG_BY_ID.get(spec.get("id"))
    if not dev:
        if _record_result(run_id, False):
            log_event("error", f"Unknown device id: {spec.get('id')}")
        return

    count = _spec_count(spec, continuous)
    interval_ms = max(50, int(spec.get("interval_ms", 1000)))
    knobs = {
        "inject_pii": bool(spec.get("inject_pii", dev["pii_capable"])),
        "privacy_filter": spec.get("privacy_filter"),
        "extra_latency_ms": spec.get("extra_latency_ms", 0),
        "drop_field_pct": spec.get("drop_field_pct", 0),
        "corrupt_pct": spec.get("corrupt_pct", 0),
        "refresh_rate_ms": spec.get("refresh_rate_ms", 1000),
        "low_significance_pct": spec.get("low_significance_pct", 0),
        "device_name": spec.get("device_name"),
    }
    label = dev["label"]
    index = 0

    while count is None or index < count:
        if _should_stop(run_id):
            break

        index += 1
        progress = f"record {index}" if count is None else f"record {index}/{count}"
        record = devcat.make_record(spec["id"], knobs)
        record["_source"] = "qprime-data-simulator"

        try:
            status_code = post_record(record, target_url)
            if _record_result(run_id, True):
                log_event(
                    "sent",
                    f"{dev['icon']} {label}: {progress} delivered (HTTP {status_code})",
                    device=label,
                    status_code=status_code,
                )
        except Exception as exc:
            if _record_result(run_id, False):
                detail = " ".join(str(exc).split())[:240]
                log_event(
                    "error",
                    f"{dev['icon']} {label}: {progress} failed — {detail}",
                    device=label,
                )

        remaining = interval_ms / 1000.0
        while remaining > 0:
            if _should_stop(run_id):
                return
            slice_seconds = min(0.1, remaining)
            time.sleep(slice_seconds)
            remaining -= slice_seconds


def _run_simulation(
    run_id: int,
    specs: List[Dict[str, Any]],
    target_url: str,
    continuous: bool,
) -> None:
    workers = []
    for spec in specs:
        worker = threading.Thread(
            target=_device_worker,
            args=(run_id, spec, target_url, continuous),
            daemon=True,
        )
        worker.start()
        workers.append(worker)

    for worker in workers:
        worker.join()

    with _run_lock:
        if _run_state["run_id"] != run_id:
            return
        _run_state["running"] = False
        sent = _run_state["sent"]
        failed = _run_state["failed"]
    log_event("info", f"Simulation finished: {sent} delivered, {failed} failed")


@app.route("/api/health")
def api_health():
    with _run_lock:
        running = _run_state["running"]
    return jsonify(
        {
            "status": "ok",
            "service": "qprime-data-simulator",
            "running": running,
            "target_configured": bool(DEFAULT_TARGET_URL),
        }
    )


@app.route("/api/catalog")
def api_catalog():
    return jsonify({"devices": devcat.catalog_public()})


@app.route("/api/status")
def api_status():
    with _run_lock:
        state = dict(_run_state)
    with _log_lock:
        recent = list(_log)[-100:]

    started_ms = state.get("started_ms")
    elapsed_seconds = (
        (int(time.time() * 1000) - started_ms) / 1000.0 if started_ms else 0.0
    )
    attempted = state["sent"] + state["failed"]
    return jsonify(
        {
            "running": state["running"],
            "stopping": bool(state["running"] and state["stop"]),
            "sent": state["sent"],
            "failed": state["failed"],
            "attempted": attempted,
            "total": state["total"],
            "continuous": state["continuous"],
            "elapsed_s": round(elapsed_seconds, 1),
            "rate_per_s": (
                round(attempted / elapsed_seconds, 2)
                if elapsed_seconds > 0.5
                else 0.0
            ),
            "target_url": state["target_url"],
            "default_target_url": DEFAULT_TARGET_URL,
            "dashboard_url": DASHBOARD_URL,
            "log": recent,
        }
    )


@app.route("/api/preview", methods=["POST"])
def api_preview():
    body = request.get_json(force=True) or {}
    device_id = body.get("id")
    if device_id not in devcat.CATALOG_BY_ID:
        return jsonify({"error": "unknown device id"}), 400
    record = devcat.make_record(device_id, body.get("knobs") or {})
    return jsonify(record)


@app.route("/api/simulate", methods=["POST"])
def api_simulate():
    body = request.get_json(force=True) or {}
    specs = body.get("devices") or []
    if not specs:
        return jsonify({"error": "select at least one device"}), 400

    try:
        target_url = validate_target_url(body.get("target_url") or DEFAULT_TARGET_URL)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    unknown_ids = [spec.get("id") for spec in specs if spec.get("id") not in devcat.CATALOG_BY_ID]
    if unknown_ids:
        return jsonify({"error": f"unknown device id(s): {', '.join(map(str, unknown_ids))}"}), 400

    continuous = body.get("continuous")
    if continuous is None and "count" in body:
        continuous = body["count"] is None
    if continuous is None:
        continuous = any(spec.get("count") is None for spec in specs)
    continuous = bool(continuous)

    try:
        counts = [_spec_count(spec, continuous) for spec in specs]
    except (TypeError, ValueError):
        return jsonify({"error": "device counts must be positive integers"}), 400
    total = None if any(count is None for count in counts) else sum(counts)

    with _run_lock:
        if _run_state["running"]:
            return jsonify({"error": "a simulation is already running"}), 409
        _run_state.update(
            {
                "running": True,
                "stop": False,
                "run_id": _run_state["run_id"] + 1,
                "sent": 0,
                "failed": 0,
                "total": total,
                "continuous": total is None,
                "started_ms": int(time.time() * 1000),
                "target_url": target_url,
            }
        )
        run_id = _run_state["run_id"]

    with _log_lock:
        _log.clear()

    volume = "streaming until stopped" if total is None else f"{total} records"
    log_event(
        "info",
        f"Simulation started: {len(specs)} device(s), {volume}, destination={target_url}",
    )
    threading.Thread(
        target=_run_simulation,
        args=(run_id, specs, target_url, continuous),
        daemon=True,
    ).start()
    return jsonify(
        {
            "status": "started",
            "target_url": target_url,
            "total": total,
            "continuous": total is None,
        }
    )


@app.route("/api/stop", methods=["POST"])
def api_stop():
    with _run_lock:
        _run_state["stop"] = True
        sent = _run_state["sent"]
        failed = _run_state["failed"]
        running = _run_state["running"]
    if running:
        log_event("info", f"Stop requested after {sent} delivered, {failed} failed")
    return jsonify(
        {
            "status": "stopping" if running else "stopped",
            "sent": sent,
            "failed": failed,
        }
    )


@app.route("/")
def ui_index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/<path:filename>")
def ui_static(filename):
    return send_from_directory(app.static_folder, filename)


if __name__ == "__main__":
    port = int(os.getenv("SIM_PORT", "8090"))
    app.run(host="0.0.0.0", port=port, threaded=True)
