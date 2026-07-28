"""One-shot provisioner for the Q-PRIME stack.

Waits for EdgeX and eKuiper to come up, then:

1. uploads the QPRIME-Gateway device profile to core-metadata;
2. registers the experimental devices (Misty II, ZED 2i, Tello, Aqara
   door sensors, Aqara THP) against device-rest so they are visible and
   manageable in the EdgeX UI (http://localhost:4000);
3. creates the eKuiper stream + rule that forwards every context record
   from the EdgeX message bus to the Q-PRIME core service.

The provisioner is idempotent: re-running it (every `docker compose up`)
is safe.
"""

import os
import sys
import time
import urllib.parse

import requests
import yaml

METADATA_URL = os.getenv("EDGEX_METADATA_URL", "http://edgex-core-metadata:59881").rstrip("/")
KUIPER_URL = os.getenv("EKUIPER_URL", "http://edgex-kuiper:59720").rstrip("/")
CORE_INGEST_URL = os.getenv(
    "QPRIME_INGEST_URL", "http://qprime-core:5005/api/all_streams"
)
PROFILE_PATH = os.getenv("PROFILE_PATH", "/profiles/qprime-gateway.yaml")
DEVICE_SERVICE = os.getenv("EDGEX_SERVICE_NAME", "device-rest")
TIMEOUT_S = int(os.getenv("PROVISION_TIMEOUT_S", "300"))

DEVICES = [
    ("Misty-Robot-1", "Misty II robot - face recognition stream (misty_vision)"),
    ("ZED2i", "Stereolabs ZED 2i - person detection stream (zed_vision)"),
    ("Tello-Drone-1", "DJI Tello drone - aerial vision stream (tello_vision)"),
    ("LabDoorSensor_1", "Aqara door sensor 1 - contact stream (door)"),
    ("LabDoorSensor_2", "Aqara door sensor 2 - contact stream (door)"),
    ("LabTHPSensor", "Aqara sensor - temperature/humidity/pressure stream (thp)"),
]


def wait_for(url: str, name: str) -> None:
    deadline = time.time() + TIMEOUT_S
    while time.time() < deadline:
        try:
            r = requests.get(url, timeout=3)
            if r.ok:
                print(f"[provision] {name} is up")
                return
        except Exception:
            pass
        time.sleep(2)
    print(f"[provision] ERROR: {name} did not come up within {TIMEOUT_S}s")
    sys.exit(1)


def upload_profile() -> None:
    with open(PROFILE_PATH, "r") as fh:
        profile = yaml.safe_load(fh)
    name = profile["name"]
    r = requests.get(
        f"{METADATA_URL}/api/v3/deviceprofile/name/{urllib.parse.quote(name)}", timeout=5
    )
    if r.status_code == 200:
        print(f"[provision] profile '{name}' already exists")
        return
    body = [{"apiVersion": "v3", "profile": profile}]
    r = requests.post(f"{METADATA_URL}/api/v3/deviceprofile", json=body, timeout=10)
    if r.status_code in (200, 201, 207):
        print(f"[provision] profile '{name}' created")
    else:
        print(f"[provision] WARNING: profile create returned {r.status_code}: {r.text[:300]}")


def register_devices() -> None:
    for name, description in DEVICES:
        r = requests.get(
            f"{METADATA_URL}/api/v3/device/name/{urllib.parse.quote(name)}", timeout=5
        )
        if r.status_code == 200:
            print(f"[provision] device '{name}' already exists")
            continue
        body = [
            {
                "apiVersion": "v3",
                "device": {
                    "name": name,
                    "description": description,
                    "adminState": "UNLOCKED",
                    "operatingState": "UP",
                    "labels": ["qprime", "experiment"],
                    "serviceName": DEVICE_SERVICE,
                    "profileName": "QPRIME-Gateway",
                    "protocols": {"rest": {}},
                },
            }
        ]
        r = requests.post(f"{METADATA_URL}/api/v3/device", json=body, timeout=10)
        if r.status_code in (200, 201, 207):
            print(f"[provision] device '{name}' registered")
        else:
            print(f"[provision] WARNING: device '{name}' returned {r.status_code}: {r.text[:300]}")


def setup_ekuiper() -> None:
    # Stream over the EdgeX message bus (default conf key -> rules-events topic
    # populated by app-rules-engine).
    streams = requests.get(f"{KUIPER_URL}/streams", timeout=5).json()
    if "qprime" not in streams:
        r = requests.post(
            f"{KUIPER_URL}/streams",
            json={"sql": 'CREATE STREAM qprime () WITH (FORMAT="JSON", TYPE="edgex", SHARED="true")'},
            timeout=10,
        )
        print(f"[provision] eKuiper stream: {r.status_code} {r.text[:200]}")
    else:
        print("[provision] eKuiper stream 'qprime' already exists")

    rules = [r_.get("id") for r_ in requests.get(f"{KUIPER_URL}/rules", timeout=5).json()]
    if "qprime_forward" not in rules:
        rule = {
            "id": "qprime_forward",
            "sql": "SELECT json FROM qprime WHERE json IS NOT NULL",
            "actions": [
                {
                    "rest": {
                        "url": CORE_INGEST_URL,
                        "method": "post",
                        "bodyType": "json",
                        "sendSingle": True,
                        "headers": {"X-QPrime-Source": "edgex"},
                    }
                }
            ],
            "options": {"sendError": False},
        }
        r = requests.post(f"{KUIPER_URL}/rules", json=rule, timeout=10)
        print(f"[provision] eKuiper rule: {r.status_code} {r.text[:200]}")
    else:
        print("[provision] eKuiper rule 'qprime_forward' already exists")


def main() -> None:
    wait_for(f"{METADATA_URL}/api/v3/ping", "EdgeX core-metadata")
    upload_profile()
    register_devices()
    wait_for(f"{KUIPER_URL}/ping", "eKuiper")
    setup_ekuiper()
    print("[provision] done - Q-PRIME pipeline is wired to EdgeX")


if __name__ == "__main__":
    main()
