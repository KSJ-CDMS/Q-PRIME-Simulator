"""MQTT -> EdgeX REST bridge (for real devices publishing over MQTT).

Real devices in the paper's testbed (e.g. the Aqara Zigbee sensors via
zigbee2mqtt, the Misty II MQTT publisher) publish either:

- a full Q-PRIME context record (has `contextAttribute`), which is pushed
  into EdgeX device-rest under the QPRIME-Gateway profile; or
- an EdgeX-native event envelope (has `event.readings`), which is posted
  straight to core-data - the original bridge behaviour.

Configure with environment variables:

    MQTT_BROKER / MQTT_PORT / MQTT_TOPICS   (default: broker 'mosquitto', '#')
    EDGEX_DEVICE_REST_URL                   (default: http://edgex-device-rest:59986)
    EDGEX_CORE_DATA_URL                     (default: http://edgex-core-data:59880)
"""

import json
import os
import re
import time
import urllib.parse
import uuid

import paho.mqtt.client as mqtt
import requests

MQTT_BROKER = os.getenv("MQTT_BROKER", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPICS = os.getenv("MQTT_TOPICS", "#")
DEVICE_REST = os.getenv("EDGEX_DEVICE_REST_URL", "http://edgex-device-rest:59986").rstrip("/")
CORE_DATA = os.getenv("EDGEX_CORE_DATA_URL", "http://edgex-core-data:59880").rstrip("/")
METADATA = os.getenv("EDGEX_METADATA_URL", "http://edgex-core-metadata:59881").rstrip("/")
PROFILE_NAME = os.getenv("EDGEX_PROFILE_NAME", "QPRIME-Gateway")

_known_devices = set()


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.~-]+", "-", name).strip("-") or "mqtt-device"


def _ensure_device(name: str) -> None:
    if name in _known_devices:
        return
    try:
        r = requests.get(f"{METADATA}/api/v3/device/name/{urllib.parse.quote(name)}", timeout=3)
        if r.status_code != 200:
            body = [
                {
                    "apiVersion": "v3",
                    "device": {
                        "name": name,
                        "description": "MQTT-bridged Q-PRIME device",
                        "adminState": "UNLOCKED",
                        "operatingState": "UP",
                        "labels": ["qprime", "mqtt"],
                        "serviceName": "device-rest",
                        "profileName": PROFILE_NAME,
                        "protocols": {"rest": {}},
                    },
                }
            ]
            requests.post(f"{METADATA}/api/v3/device", json=body, timeout=5)
        _known_devices.add(name)
    except Exception as exc:
        print(f"[bridge] device registration failed for {name}: {exc}")


def _post_context_record(data: dict) -> None:
    name = _safe_name(
        (data.get("resource") or {}).get("device_name")
        or (data.get("resource") or {}).get("device_id")
        or data.get("contextAttribute")
        or "mqtt-device"
    )
    _ensure_device(name)
    url = f"{DEVICE_REST}/api/v3/resource/{urllib.parse.quote(name)}/json"
    r = requests.post(url, json=data, timeout=5)
    if r.status_code in (200, 201, 202):
        print(f"[bridge] context record -> device-rest as '{name}'")
    else:
        print(f"[bridge] device-rest rejected record ({r.status_code}): {r.text[:200]}")


def _post_edgex_event(data: dict) -> None:
    event_data = data.get("event", {})
    device_name = event_data.get("deviceName")
    profile_name = event_data.get("profileName")
    origin = event_data.get("origin", int(time.time() * 1000))
    if not device_name or not profile_name:
        print("[bridge] missing deviceName/profileName in EdgeX envelope; skipped")
        return
    event_id = str(uuid.uuid4())
    for reading in event_data.get("readings", []):
        resource_name = reading.get("resourceName")
        value = reading.get("value")
        if not resource_name or value is None:
            continue
        url = f"{CORE_DATA}/api/v3/event/device/{profile_name}/{device_name}/{resource_name}"
        payload = {
            "apiVersion": "v3",
            "event": {
                "apiVersion": "v3",
                "id": event_id,
                "deviceName": device_name,
                "profileName": profile_name,
                "sourceName": resource_name,
                "origin": origin,
                "readings": [
                    {
                        "id": str(uuid.uuid4()),
                        "origin": origin,
                        "deviceName": device_name,
                        "resourceName": resource_name,
                        "profileName": profile_name,
                        "valueType": reading.get("valueType", "String"),
                        "value": str(value),
                    }
                ],
            },
        }
        r = requests.post(url, json=payload, timeout=5)
        if r.status_code in (200, 201, 202):
            print(f"[bridge] EdgeX event -> core-data: {device_name}/{resource_name}")
        else:
            print(f"[bridge] core-data rejected event ({r.status_code}): {r.text[:200]}")


def on_message(client, userdata, message):
    try:
        payload = message.payload.decode("utf-8")
        data = json.loads(payload)
    except Exception:
        print(f"[bridge] non-JSON payload on '{message.topic}'; skipped")
        return
    try:
        if isinstance(data, dict) and "contextAttribute" in data:
            _post_context_record(data)
        elif isinstance(data, dict) and "event" in data:
            _post_edgex_event(data)
        else:
            print(f"[bridge] unrecognised payload shape on '{message.topic}'; skipped")
    except Exception as exc:
        print(f"[bridge] error: {exc}")


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_message = on_message
    while True:
        try:
            client.connect(MQTT_BROKER, MQTT_PORT, 60)
            break
        except Exception as exc:
            print(f"[bridge] waiting for MQTT broker {MQTT_BROKER}:{MQTT_PORT} ({exc})")
            time.sleep(3)
    client.subscribe(MQTT_TOPICS)
    print(f"[bridge] listening on '{MQTT_TOPICS}' @ {MQTT_BROKER}:{MQTT_PORT}")
    client.loop_forever()


if __name__ == "__main__":
    main()
