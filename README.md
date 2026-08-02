# Q-PRIME Data Simulator

A standalone, Dockerized IoT data simulator. It generates realistic context
records and sends each record directly to one configurable external HTTP
endpoint.

This data simulator can be used to simulate iot sensor data for testing the [Q-PRIME](https://github.com/JahedulAnowar/Q-PRIME-2026) paper implementation.

## Quick Start

1. Start the external (Q-PRIME) application. If it is running on your Docker
   host, use `host.docker.internal` in the simulator URL.
2. Copy the example environment file and adjust the destination if needed:

   ```bash
   cp .env.example .env
   ```

3. Start the simulator:

   ```bash
   docker compose up --build -d
   ```

4. Open <http://localhost:8090>.
5. In the UI, set the destination URL(Q-PRIME app) and start a run.

If you change `.env`, recreate the simulator container so the updated values
are loaded:

```bash
docker compose up --build -d --force-recreate
```

If [Q-PRIME](https://github.com/JahedulAnowar/Q-PRIME-2026) running directly on the Docker host:

```ini
SIM_TARGET_URL=http://host.docker.internal:5005/api/ingest
```

For a remote application, use its complete public or private HTTP endpoint:

```ini
SIM_TARGET_URL=https://edge.example.org/api/ingest
```

Any HTTP `2xx` response counts as a successful delivery. Network failures and
non-`2xx` responses appear in the simulator's delivery log. Records are not
retried automatically, preventing unintended duplicate events.

## First Successful Run

Use this flow if you are setting everything up for the first time:

1. Confirm the external application responds to a manual request first.

   ```bash
   curl -X POST http://localhost:5005/api/ingest \
     -H 'Content-Type: application/json' \
     -d '{
       "contextAttribute": "door",
       "contextValue": {"event": "opened"},
       "resource": {"device_id": "door-1", "device_name": "Door 1"},
       "refreshRate": 1000,
       "timestamp": 1785312000000
     }'
   ```

1. Put the same destination into `.env` or the UI.
1. Start the simulator with Docker.
1. Open the UI and run one device with a small record count, such as `1`.
1. Confirm the UI shows `HTTP 200` and the receiving app receives the record.

## What the simulator controls

The browser UI provides:

- A catalog of testbed and example IoT devices
- Continuous streaming until stopped or a fixed record count
- Independent record intervals for each device
- Artificial timestamp latency
- Random missing fields
- Invalid values and types
- Reported refresh rate
- Low-significance heartbeat events
- Synthetic person identities for capable devices
- The `privacy_filter` value sent to the external application
- Delivered, failed, and attempted counters with a live log

## Generated record format

Each request body is one JSON context record:

```json
{
  "contextAttribute": "thp",
  "contextValue": {
    "temperature": 24.7,
    "humidity": 51.2,
    "pressure": 1011.4
  },
  "entity": {
    "gateway_id": "edge-node-5",
    "location": "sdc-lab"
  },
  "resource": {
    "device_id": "0x54ef4410012f25d2",
    "device_name": "LabTHPSensor"
  },
  "refreshRate": 1000,
  "timestamp": 1785632400,
  "privacy_filter": false,
  "sla": null,
  "_source": "qprime-data-simulator"
}
```

Device values are randomized for every record. Data-quality controls mutate
the generated payload before it is sent; the simulator does not calculate QoC
scores itself.

The simulator emits Unix timestamps in seconds. If the receiving application
expects milliseconds, convert them on ingest before storing or processing the
record.

## Configuration

| Variable | Default | Purpose |
| --- | ---: | --- |
| `SIM_TARGET_URL` | empty | Complete default HTTP(S) destination URL |
| `SIM_REQUEST_TIMEOUT_SECONDS` | `10` | Timeout for each outbound POST |
| `SIM_PORT` | `8090` | Host port for the simulator UI |

The UI's destination field overrides `SIM_TARGET_URL` for that run.

If the simulator is running in Docker and the destination service is on your
host machine, `localhost` will not work. Use `http://host.docker.internal:5005`
or your host's reachable IP address instead.

## Simulator API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Local container health; never contacts the destination |
| `GET /api/catalog` | List available simulated devices |
| `GET /api/status` | Current run, counters, destination, rate, and delivery log |
| `POST /api/preview` | Generate one record without sending it |
| `POST /api/simulate` | Start a continuous or fixed-count run |
| `POST /api/stop` | Stop the current run |

Example fixed-count run:

```bash
curl -X POST http://localhost:8090/api/simulate \
  -H 'Content-Type: application/json' \
  -d '{
    "target_url": "http://host.docker.internal:5005/api/ingest",
    "continuous": false,
    "devices": [
      {"id": "thp", "count": 10, "interval_ms": 500},
      {"id": "door1", "count": 10, "interval_ms": 500}
    ]
  }'
```

## Run without Docker

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
SIM_TARGET_URL=http://localhost:5005/api/ingest python3 app.py
```

The native server also listens on <http://localhost:8090> by default.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `Connection refused` from inside Docker | The URL points at `localhost`, which resolves to the simulator container itself | Use `host.docker.internal` or the external app's reachable IP/hostname |
| `HTTP 503` from the external app | The receiving application failed while storing or processing the record | Check the external app logs; this usually is not a simulator problem |
| `HTTP 400` or `HTTP 422` | The receiving app expects a different payload shape or field type | Compare the payload in `POST /api/preview` with the external app contract |
| Updated `.env` values do not apply | The running container still has the old environment | Recreate the container with `docker compose up --build -d --force-recreate` |

## Notes

- The simulator is intentionally narrow in scope. It only generates data and
  sends it to a configurable endpoint.
- Synthetic records may contain fake person or device data for testing only.
