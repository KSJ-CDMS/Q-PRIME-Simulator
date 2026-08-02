"""Device catalog and payload generators for the IoT data simulator.

The first five entries reproduce the physical devices used for the
experiments in the paper (SDC lab deployment); the rest are extra device
types so users can explore the framework beyond the paper's testbed.

Every generator emits a context record in the envelope expected by the
external processing application:

    {
      "contextAttribute": "<stream type>",
      "contextValue":     {...sensor payload...},
      "entity":           {"gateway_id": ..., "location": ...},
      "resource":         {"device_id": ..., "device_name": ...},
      "refreshRate":      <ms>,
      "timestamp":        <unix seconds>,
      "privacy_filter":   false | true ("strict")
    }

QoC degradation knobs (per device, set from the simulator UI):

- ``extra_latency_ms``    age the timestamp -> degrades *timeliness*
- ``drop_field_pct``      randomly drop payload fields -> degrades *completeness*
- ``corrupt_pct``         corrupt values/types -> degrades *correctness*
- ``refresh_rate_ms``     larger refresh interval -> degrades *resolution*
- ``low_significance_pct``  emit heartbeat/status events -> degrades *significance*
- ``inject_pii``          attach synthetic identities (vision streams)
"""

import random
import time
import uuid
from typing import Any, Dict, List

FIRST_NAMES = [
    "Arthur", "Alice", "Priya", "Wei", "Sofia", "Liam", "Noah", "Maya",
    "Oliver", "Zara", "Ethan", "Isla", "Ravi", "Emma", "Lucas", "Anika",
]
LAST_NAMES = [
    "Bray", "Chen", "Patel", "Nguyen", "Garcia", "Smith", "Khan", "Rossi",
    "Kim", "Singh", "Brown", "Silva", "Ivanov", "Sato", "Ali", "Jones",
]


def _synthetic_person() -> Dict[str, Any]:
    """A synthetic identity (as attached to the Tello detections in the paper)."""
    return {
        "type": "person",
        "name": f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}",
        "age": random.randint(18, 75),
        "gender": random.choice(["Male", "Female"]),
        "ssn": f"{random.randint(100,899):03d}-{random.randint(10,99):02d}-{random.randint(1000,9999):04d}",
        "confidence": round(random.uniform(0.5, 0.99), 2),
        "x": random.randint(-50, 400),
        "y": random.randint(-50, 400),
    }


# --------------------------------------------------------------- generators
def gen_misty(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    inject_pii = knobs.get("inject_pii", True)
    events = ["familiar_face_detected", "person_detected", "object_detected"]
    event = random.choice(events)
    cv: Dict[str, Any] = {
        "distance": random.randint(20, 300),
        "event": event,
        "pitch": random.randint(-20, 20),
        "yaw": random.randint(-45, 45),
    }
    if inject_pii and event in ("familiar_face_detected", "person_detected"):
        cv["person"] = random.choice(FIRST_NAMES)
    return cv


def gen_zed(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    count = random.randint(1, 4)
    detections: List[Dict[str, Any]] = []
    for _ in range(count):
        x, y, z = (round(random.uniform(-2, 2), 4) for _ in range(3))
        detections.append(
            {
                "id": random.randint(1, 40),
                "label": "PERSON",
                "position_m": {"x": x, "y": y, "z": z},
                "distance_m": round((x * x + y * y + z * z) ** 0.5, 4),
                "confidence": round(random.uniform(40, 99), 2),
                "tracking_state": random.choice(["OK", "OK", "OFF"]),
            }
        )
    return {"event": "persons_detected", "count": count, "detections": detections}


def gen_tello(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    inject_pii = knobs.get("inject_pii", True)
    n = random.randint(1, 3)
    cv: Dict[str, Any] = {
        "box_id": uuid.uuid4().hex,
        "id": str(uuid.uuid4()),
        "roi_id": f"roiID_{random.randint(0, 3)}",
        "type": 1,
        "bboxs": [
            {"x": random.randint(0, 5000), "y": random.randint(0, 5000)},
            {"x": random.randint(5000, 9999), "y": random.randint(5000, 9999)},
        ],
        "human_count": n,
        "is_pushed": True,
    }
    if inject_pii:
        cv["detections"] = [_synthetic_person() for _ in range(n)]
    return cv


def gen_door(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    contact = random.random() < 0.5
    return {
        "battery": random.randint(80, 100),
        "contact": contact,
        "device_temperature": random.randint(20, 30),
        "linkquality": random.randint(180, 255),
        "power_outage_count": random.randint(0, 20),
        "state": "OFF",
        "voltage": random.randint(2900, 3400),
        "event": "closed" if contact else "opened",
    }


def gen_thp(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "battery": random.randint(80, 100),
        "device_temperature": random.randint(20, 30),
        "humidity": round(random.uniform(30, 70), 2),
        "linkquality": random.randint(180, 255),
        "power_outage_count": random.randint(0, 20),
        "pressure": round(random.uniform(990, 1030), 1),
        "temperature": round(random.uniform(18, 32), 2),
        "voltage": random.randint(2900, 3400),
    }


def gen_soil(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    moisture = round(random.uniform(5, 60), 1)
    return {
        "moisture_pct": moisture,
        "temperature": round(random.uniform(10, 35), 1),
        "event": "dry_alert" if moisture < 15 else "reading",
        "battery": random.randint(60, 100),
    }


def gen_heart(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    bpm = random.randint(52, 150)
    cv = {
        "bpm": bpm,
        "spo2": round(random.uniform(93, 100), 1),
        "event": "tachycardia_alert" if bpm > 120 else "reading",
    }
    if knobs.get("inject_pii", True):
        cv["person"] = random.choice(FIRST_NAMES)
    return cv


def gen_smoke(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    ppm = round(random.uniform(0, 120), 1)
    return {
        "smoke_ppm": ppm,
        "event": "smoke_alarm" if ppm > 80 else "reading",
        "battery": random.randint(60, 100),
        "linkquality": random.randint(180, 255),
    }


def gen_camera(dev: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    n = random.randint(0, 5)
    cv: Dict[str, Any] = {
        "event": "persons_detected" if n else "frame",
        "count": n,
        "fps": random.choice([15, 24, 30]),
    }
    if n and knobs.get("inject_pii", True):
        cv["detections"] = [
            {"label": "person", "name": f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"}
            for _ in range(n)
        ]
    return cv


# ------------------------------------------------------------------ catalog
CATALOG: List[Dict[str, Any]] = [
    {
        "id": "misty",
        "label": "Misty II Robot (vision)",
        "stream": "misty_vision",
        "device_name": "Misty Robot 1",
        "device_id": "misty_03953",
        "gateway": "edge-node-4",
        "icon": "🤖",
        "experiment": True,
        "pii_capable": True,
        "default_privacy_filter": False,
        "description": "Face-recognition events with person identity (PII).",
        "generator": gen_misty,
    },
    {
        "id": "zed",
        "label": "ZED 2i Depth Camera",
        "stream": "zed_vision",
        "device_name": "ZED2i",
        "device_id": "zed2i-001",
        "gateway": "edge-node-6",
        "icon": "📷",
        "experiment": True,
        "pii_capable": True,
        "default_privacy_filter": False,
        "description": "3D person detections with positions and confidence.",
        "generator": gen_zed,
    },
    {
        "id": "tello",
        "label": "DJI Tello Drone (vision)",
        "stream": "tello_vision",
        "device_name": "Tello Drone 1",
        "device_id": "92f4d0e3-6940-49d4-9d2f-4f049aba10ed",
        "gateway": "edge-node-3",
        "icon": "🚁",
        "experiment": True,
        "pii_capable": True,
        "default_privacy_filter": True,
        "description": "Aerial person detections with synthetic identities (name/age/SSN). Ships with the strict privacy filter ON, as in the paper.",
        "generator": gen_tello,
    },
    {
        "id": "door1",
        "label": "Aqara Door Sensor 1",
        "stream": "door",
        "device_name": "LabDoorSensor_1",
        "device_id": "0x54ef44100140b96b",
        "gateway": "edge-node-5",
        "icon": "🚪",
        "experiment": True,
        "pii_capable": False,
        "default_privacy_filter": False,
        "description": "Zigbee open/close contact events.",
        "generator": gen_door,
    },
    {
        "id": "door2",
        "label": "Aqara Door Sensor 2",
        "stream": "door",
        "device_name": "LabDoorSensor_2",
        "device_id": "0x54ef44100140b5ed",
        "gateway": "edge-node-5",
        "icon": "🚪",
        "experiment": True,
        "pii_capable": False,
        "default_privacy_filter": False,
        "description": "Zigbee open/close contact events.",
        "generator": gen_door,
    },
    {
        "id": "thp",
        "label": "Aqara THP Sensor",
        "stream": "thp",
        "device_name": "LabTHPSensor",
        "device_id": "0x54ef4410012f25d2",
        "gateway": "edge-node-5",
        "icon": "🌡️",
        "experiment": True,
        "pii_capable": False,
        "default_privacy_filter": False,
        "description": "Temperature / humidity / pressure telemetry.",
        "generator": gen_thp,
    },
    {
        "id": "soil",
        "label": "Soil Moisture Sensor",
        "stream": "soil",
        "device_name": "SoilMoisture_1",
        "device_id": "soil-0001",
        "gateway": "edge-node-7",
        "icon": "🌱",
        "experiment": False,
        "pii_capable": False,
        "default_privacy_filter": False,
        "description": "Extra device: soil moisture + temperature.",
        "generator": gen_soil,
    },
    {
        "id": "heart",
        "label": "Heart Rate Monitor",
        "stream": "heart",
        "device_name": "HeartMonitor_1",
        "device_id": "heart-0001",
        "gateway": "edge-node-8",
        "icon": "❤️",
        "experiment": False,
        "pii_capable": True,
        "default_privacy_filter": False,
        "description": "Extra device: wearable BPM/SpO2 (health data, high privacy weight).",
        "generator": gen_heart,
    },
    {
        "id": "smoke",
        "label": "Smoke Detector",
        "stream": "smoke",
        "device_name": "SmokeDetector_1",
        "device_id": "smoke-0001",
        "gateway": "edge-node-8",
        "icon": "🔥",
        "experiment": False,
        "pii_capable": False,
        "default_privacy_filter": False,
        "description": "Extra device: smoke ppm with alarm events.",
        "generator": gen_smoke,
    },
    {
        "id": "camera",
        "label": "Generic RGB Camera",
        "stream": "camera_vision",
        "device_name": "RGBCamera_1",
        "device_id": "cam-0001",
        "gateway": "edge-node-9",
        "icon": "🎥",
        "experiment": False,
        "pii_capable": True,
        "default_privacy_filter": False,
        "description": "Extra device: person detections with optional identities.",
        "generator": gen_camera,
    },
]

CATALOG_BY_ID = {d["id"]: d for d in CATALOG}


def catalog_public() -> List[Dict[str, Any]]:
    """Catalog without the generator callables (JSON-safe)."""
    return [{k: v for k, v in d.items() if k != "generator"} for d in CATALOG]


# ------------------------------------------------------------------ records
def _apply_degradation(record: Dict[str, Any], knobs: Dict[str, Any]) -> Dict[str, Any]:
    # Timeliness: age the timestamp
    extra_ms = int(knobs.get("extra_latency_ms", 0) or 0)
    if extra_ms > 0:
        record["timestamp"] = int(time.time()) - max(0, extra_ms // 1000) - (
            1 if extra_ms % 1000 else 0
        )

    # Completeness: drop random contextValue fields
    drop_pct = float(knobs.get("drop_field_pct", 0) or 0)
    if drop_pct > 0:
        cv = record.get("contextValue", {})
        for key in list(cv.keys()):
            if random.random() * 100 < drop_pct:
                cv.pop(key, None)

    # Correctness: corrupt values
    corrupt_pct = float(knobs.get("corrupt_pct", 0) or 0)
    if corrupt_pct > 0 and random.random() * 100 < corrupt_pct:
        cv = record.get("contextValue", {})
        if "distance" in cv:
            cv["distance"] = -999999
        if "event" in cv:
            cv["event"] = 12345  # wrong type
        record.get("resource", {}).pop("device_id", None)

    # Significance: replace event with a low-priority heartbeat
    low_sig_pct = float(knobs.get("low_significance_pct", 0) or 0)
    if low_sig_pct > 0 and random.random() * 100 < low_sig_pct:
        cv = record.setdefault("contextValue", {})
        cv["event"] = random.choice(["heartbeat", "status", "ok"])

    return record


def make_record(device_id: str, knobs: Dict[str, Any]) -> Dict[str, Any]:
    """Build one context record for a catalog device with the given knobs."""
    dev = CATALOG_BY_ID[device_id]
    cv = dev["generator"](dev, knobs)
    privacy_filter = knobs.get("privacy_filter")
    if privacy_filter is None:
        privacy_filter = dev["default_privacy_filter"]
    record = {
        "contextAttribute": dev["stream"],
        "contextValue": cv,
        "entity": {"gateway_id": dev["gateway"], "location": "sdc-lab"},
        "resource": {
            "device_id": dev["device_id"],
            "device_name": knobs.get("device_name") or dev["device_name"],
        },
        "refreshRate": int(knobs.get("refresh_rate_ms", 1000) or 1000),
        "timestamp": int(time.time()),
        "privacy_filter": privacy_filter,
        "sla": None,
    }
    return _apply_degradation(record, knobs)
