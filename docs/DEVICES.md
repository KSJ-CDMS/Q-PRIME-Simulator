# Connecting real devices

Q-PRIME onboards real devices through **EdgeX Foundry**, as in the paper's
testbed. Two entry points are available out of the box.

## The context record

Whatever the transport, a device sends one JSON *context record* per reading:

```json
{
  "contextAttribute": "misty_vision",
  "contextValue": { "event": "familiar_face_detected", "person": "Alice", "distance": 56 },
  "entity":   { "gateway_id": "edge-node-4", "location": "sdc-lab" },
  "resource": { "device_id": "misty_03953", "device_name": "Misty Robot 1" },
  "refreshRate": 1000,
  "timestamp": 1785000000,
  "privacy_filter": false
}
```

- `contextAttribute` selects the stream configuration (latency threshold,
  privacy weight, criteria weights). Built-in streams: `misty_vision`,
  `zed_vision`, `tello_vision`, `door`, `thp`, `soil`, `heart`, `smoke`,
  `camera_vision`. New stream names work immediately and use the defaults;
  add per-stream entries via `PUT /api/config` (or edit
  `services/core/config/qoc_thresholds.json`).
- `timestamp` may be UNIX seconds or milliseconds.
- `privacy_filter: "strict"` (or `true`) pins the record to the Edge tier.
- Completeness is scored against `services/core/schema/<stream>-schema.json`;
  drop a schema file there to define expected fields for a new stream.

## Option A — REST (device-rest)

1. Register the device once (the provisioner already registered the six
   experimental devices):

   ```bash
   curl -X POST http://localhost:59881/api/v3/device -H "Content-Type: application/json" -d '[{
     "apiVersion": "v3",
     "device": {
       "name": "MyNewSensor", "adminState": "UNLOCKED", "operatingState": "UP",
       "serviceName": "device-rest", "profileName": "QPRIME-Gateway",
       "protocols": {"rest": {}}, "labels": ["qprime"]
     }}]'
   ```

2. Push readings:

   ```bash
   curl -X POST http://localhost:59986/api/v3/resource/MyNewSensor/json \
        -H "Content-Type: application/json" -d @record.json
   ```

The record travels core-data → message bus → eKuiper → Q-PRIME core, and shows
up in the dashboard within seconds.

## Option B — MQTT

Publish the same JSON to any topic on the bundled broker (`localhost:1883`):

```bash
mosquitto_pub -h localhost -t qprime/misty -f record.json
```

The MQTT bridge auto-registers unknown devices in EdgeX (using
`resource.device_name`) and forwards the record through device-rest. The
bridge also accepts EdgeX-native event envelopes (`{"event": {"readings":
[...]}}`) and posts those directly to core-data — the original bridge
behaviour from the testbed.

## Device scripts from the testbed

The original device-side publishers used in the experiments (Misty II, ZED 2i
object detection, Tello object tracking, Aqara via zigbee2mqtt) are described
in the paper; their payload formats are preserved verbatim in
`tests/data/sample_records.json` and generated faithfully by the simulator's
device catalog (`services/simulator/devices.py`).
