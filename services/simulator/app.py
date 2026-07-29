"""Q-PRIME device simulator service.

A standalone web UI (default http://localhost:8090) that is always
connected to the Q-PRIME stack. It lets users:

- pick IoT devices (the paper's experimental devices + extra types),
- tune per-device rate, count and QoC degradation knobs,
- set the criteria weights directly OR through an AHP pairwise matrix,
- click **Simulate** and watch records flow through EdgeX into Q-PRIME,
  either **continuously** (the default - devices keep streaming until Stop
  is pressed, like real deployments) or for a fixed number of records,
- see per-record outcomes, including "sent to cloud (simulated)" when no
  real cloud credentials are configured.

Records are injected through EdgeX device-rest by default (the same path
physical devices use), falling back to direct ingestion into the core
service when EdgeX is not reachable.
"""

import json
import os
import re
import threading
import time
import urllib.parse
from collections import deque
from typing import Any, Dict, List, Optional

import requests
from flask import Flask, Response, jsonify, request, send_from_directory

import devices as devcat

CORE_URL = os.getenv("QPRIME_CORE_URL", "http://localhost:5005").rstrip("/")
EDGEX_DEVICE_REST_URL = os.getenv("EDGEX_DEVICE_REST_URL", "http://localhost:59986").rstrip("/")
EDGEX_METADATA_URL = os.getenv("EDGEX_METADATA_URL", "http://localhost:59881").rstrip("/")
EDGEX_PROFILE_NAME = os.getenv("EDGEX_PROFILE_NAME", "QPRIME-Gateway")
EDGEX_SERVICE_NAME = os.getenv("EDGEX_SERVICE_NAME", "device-rest")
DEFAULT_TARGET = os.getenv("SIM_DEFAULT_TARGET", "auto")  # auto | edgex | direct

app = Flask(__name__, static_folder="static")

_log: deque = deque(maxlen=500)
_log_lock = threading.Lock()
_run_lock = threading.Lock()
_run_state: Dict[str, Any] = {
    "running": False,
    "run_id": 0,
    "stop": False,
    "sent": 0,
    "total": None,  # None while streaming continuously
    "target": None,
    "continuous": True,
    "started_ms": None,
}
_registered_devices = set()


def log_event(kind: str, message: str, **extra):
    with _log_lock:
        _log.append({"ts_ms": int(time.time() * 1000), "kind": kind, "message": message, **extra})


def edgex_device_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.~-]+", "-", name).strip("-")


# ------------------------------------------------------------- connectivity
def core_health() -> Optional[dict]:
    try:
        r = requests.get(f"{CORE_URL}/api/health", timeout=2)
        return r.json() if r.ok else None
    except Exception:
        return None


def edgex_up() -> bool:
    try:
        r = requests.get(f"{EDGEX_METADATA_URL}/api/v3/ping", timeout=2)
        return r.ok
    except Exception:
        return False


def ensure_edgex_device(name: str) -> bool:
    """Register the device in EdgeX core-metadata if it is not there yet."""
    if name in _registered_devices:
        return True
    try:
        r = requests.get(
            f"{EDGEX_METADATA_URL}/api/v3/device/name/{urllib.parse.quote(name)}", timeout=3
        )
        if r.status_code == 200:
            _registered_devices.add(name)
            return True
        body = [
            {
                "apiVersion": "v3",
                "device": {
                    "name": name,
                    "description": "Q-PRIME simulated device",
                    "adminState": "UNLOCKED",
                    "operatingState": "UP",
                    "labels": ["qprime", "simulated"],
                    "serviceName": EDGEX_SERVICE_NAME,
                    "profileName": EDGEX_PROFILE_NAME,
                    "protocols": {"rest": {}},
                },
            }
        ]
        r = requests.post(f"{EDGEX_METADATA_URL}/api/v3/device", json=body, timeout=5)
        if r.status_code in (200, 201, 207):
            _registered_devices.add(name)
            log_event("edgex", f"Registered device '{name}' in EdgeX")
            return True
        log_event("error", f"EdgeX device registration failed for '{name}': {r.text[:200]}")
        return False
    except Exception as exc:
        log_event("error", f"EdgeX device registration error for '{name}': {exc}")
        return False


# ------------------------------------------------------------------ posting
def post_via_edgex(record: dict, dev_label: str) -> Dict[str, Any]:
    name = edgex_device_name(record["resource"]["device_name"])
    if not ensure_edgex_device(name):
        raise RuntimeError("EdgeX device registration failed")
    url = f"{EDGEX_DEVICE_REST_URL}/api/v3/resource/{urllib.parse.quote(name)}/json"
    r = requests.post(url, json=record, timeout=5)
    if r.status_code not in (200, 201, 202):
        raise RuntimeError(f"device-rest HTTP {r.status_code}: {r.text[:200]}")
    return {"path": "edgex"}


def post_direct(record: dict, dev_label: str) -> Dict[str, Any]:
    r = requests.post(
        f"{CORE_URL}/api/all_streams",
        json=record,
        headers={"X-QPrime-Source": "simulator-direct"},
        timeout=10,
    )
    if r.status_code != 201:
        raise RuntimeError(f"core HTTP {r.status_code}: {r.text[:200]}")
    body = r.json()
    return {"path": "direct", **body}


# --------------------------------------------------------------- sim engine
def _spec_count(spec: Dict[str, Any], continuous: bool) -> Optional[int]:
    """How many records this device sends; ``None`` means "until Stop"."""
    if continuous or spec.get("continuous"):
        return None
    raw = spec.get("count", 20)
    if raw is None:
        return None
    return max(1, int(raw))


def _device_worker(run_id: int, spec: Dict[str, Any], target: str, continuous: bool):
    dev = devcat.CATALOG_BY_ID.get(spec["id"])
    if not dev:
        log_event("error", f"Unknown device id: {spec['id']}")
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
    i = 0
    while count is None or i < count:
        if _run_state["stop"] or _run_state["run_id"] != run_id:
            break
        i += 1
        progress = f"record {i}" if count is None else f"record {i}/{count}"
        record = devcat.make_record(spec["id"], knobs)
        record["_source"] = f"simulator-{target}"
        try:
            if target == "edgex":
                result = post_via_edgex(record, label)
                log_event(
                    "sent",
                    f"{dev['icon']} {label}: {progress} → EdgeX device-rest",
                    device=label,
                    path="edgex",
                )
            else:
                result = post_direct(record, label)
                decision = result.get("decision")
                cloud_mode = result.get("cloud_mode")
                if decision in ("Cloud", "Both") and cloud_mode == "simulated":
                    where = "☁️ sent to cloud (simulated)"
                elif decision in ("Cloud", "Both"):
                    where = "☁️ sent to cloud (real AWS)"
                else:
                    where = "🏠 stored at edge"
                log_event(
                    "decision",
                    f"{dev['icon']} {label}: {progress} → {decision} — {where}",
                    device=label,
                    decision=decision,
                    cloud_mode=cloud_mode,
                    score_edge=result.get("score_edge"),
                    score_cloud=result.get("score_cloud"),
                    pii=result.get("pii_detected"),
                    path="direct",
                )
            with _run_lock:
                _run_state["sent"] += 1
        except Exception as exc:
            log_event("error", f"{label}: send failed: {exc}", device=label)
        # sleep in slices so Stop takes effect promptly even at slow rates
        remaining = interval_ms / 1000.0
        while remaining > 0:
            if _run_state["stop"] or _run_state["run_id"] != run_id:
                return
            slice_s = min(0.1, remaining)
            time.sleep(slice_s)
            remaining -= slice_s


def _run_simulation(run_id: int, specs: List[Dict[str, Any]], target: str, continuous: bool):
    threads = []
    for spec in specs:
        t = threading.Thread(
            target=_device_worker, args=(run_id, spec, target, continuous), daemon=True
        )
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
    with _run_lock:
        if _run_state["run_id"] == run_id:
            _run_state["running"] = False
    log_event("info", f"Simulation run finished ({_run_state['sent']} records sent)")


# ---------------------------------------------------------------------- api
@app.route("/api/catalog")
def api_catalog():
    return jsonify({"devices": devcat.catalog_public()})


@app.route("/api/status")
def api_status():
    core = core_health()
    with _log_lock:
        recent = list(_log)[-100:]
    started_ms = _run_state.get("started_ms")
    elapsed_s = ((int(time.time() * 1000) - started_ms) / 1000.0) if started_ms else 0.0
    return jsonify(
        {
            "running": _run_state["running"],
            "sent": _run_state["sent"],
            "total": _run_state["total"],  # None in continuous mode
            "continuous": _run_state["continuous"],
            "elapsed_s": round(elapsed_s, 1),
            "rate_per_s": round(_run_state["sent"] / elapsed_s, 2) if elapsed_s > 0.5 else 0.0,
            "target": _run_state["target"],
            "core_connected": core is not None,
            "core": core,
            "edgex_connected": edgex_up(),
            "log": recent,
        }
    )


@app.route("/api/preview", methods=["POST"])
def api_preview():
    body = request.get_json(force=True) or {}
    dev_id = body.get("id")
    if dev_id not in devcat.CATALOG_BY_ID:
        return jsonify({"error": "unknown device id"}), 400
    record = devcat.make_record(dev_id, body.get("knobs") or {})
    return jsonify(record)


@app.route("/api/simulate", methods=["POST"])
def api_simulate():
    body = request.get_json(force=True) or {}
    specs = body.get("devices") or []
    if not specs:
        return jsonify({"error": "select at least one device"}), 400

    target = body.get("target") or DEFAULT_TARGET
    if target == "auto":
        target = "edgex" if edgex_up() else "direct"
    if target == "edgex" and not edgex_up():
        log_event("warn", "EdgeX not reachable - falling back to direct ingestion")
        target = "direct"
    if target == "direct" and core_health() is None:
        return jsonify({"error": "Q-PRIME core is not reachable"}), 503

    # Continuous is the default: devices keep streaming until Stop is
    # pressed. A caller that gives every device an explicit record count
    # (the original API) still gets a bounded run.
    continuous = body.get("continuous")
    if continuous is None and "count" in body:
        continuous = body["count"] is None
    if continuous is None:
        continuous = any(s.get("count") is None for s in specs)
    continuous = bool(continuous)

    counts = [_spec_count(s, continuous) for s in specs]
    total = None if any(c is None for c in counts) else sum(counts)

    with _run_lock:
        if _run_state["running"]:
            return jsonify({"error": "a simulation is already running"}), 409
        _run_state["running"] = True
        _run_state["stop"] = False
        _run_state["run_id"] += 1
        _run_state["sent"] = 0
        _run_state["total"] = total
        _run_state["continuous"] = total is None
        _run_state["started_ms"] = int(time.time() * 1000)
        _run_state["target"] = target
        run_id = _run_state["run_id"]

    how_many = "streaming until stopped" if total is None else f"{total} records"
    log_event("info", f"Simulation started: {len(specs)} device(s), {how_many}, path={target}")
    threading.Thread(
        target=_run_simulation, args=(run_id, specs, target, continuous), daemon=True
    ).start()
    return jsonify(
        {
            "status": "started",
            "target": target,
            "total": total,
            "continuous": total is None,
        }
    )


@app.route("/api/stop", methods=["POST"])
def api_stop():
    with _run_lock:
        _run_state["stop"] = True
        _run_state["running"] = False
        sent = _run_state["sent"]
    log_event("info", f"Simulation stopped by user after {sent} record(s)")
    return jsonify({"status": "stopped", "sent": sent})


# --------------------------------------------------- proxy to Q-PRIME core
@app.route("/core/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE"])
def core_proxy(subpath):
    url = f"{CORE_URL}/{subpath}"
    try:
        resp = requests.request(
            request.method,
            url,
            params=request.args,
            json=request.get_json(silent=True),
            timeout=30,
        )
        return Response(
            resp.content,
            status=resp.status_code,
            content_type=resp.headers.get("Content-Type", "application/json"),
        )
    except Exception as exc:
        return jsonify({"error": f"core unreachable: {exc}"}), 502


# ----------------------------------------------------------------- static ui
@app.route("/")
def ui_index():
    return send_from_directory("static", "index.html")


@app.route("/<path:filename>")
def ui_static(filename):
    return send_from_directory("static", filename)


if __name__ == "__main__":
    port = int(os.getenv("SIM_PORT", "8090"))
    app.run(host="0.0.0.0", port=port, threaded=True)
