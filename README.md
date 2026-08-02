# Q-PRIME Data Simulator

A standalone, Dockerized IoT data simulator. It generates realistic context
records and sends each record directly to one configurable external HTTP
endpoint.

This repository does **not** implement or manage EdgeX, Q-PRIME processing,
criteria weights, placement decisions, databases, cloud services, dashboards,
or NLP. Those responsibilities belong to the receiving application.

## Startup command

```bash
docker compose up --build -d
```

Open <http://localhost:8090>.

The destination can be entered in the UI for each run. To provide a default,
copy the example environment file and edit it before starting:

```bash
cp .env.example .env
docker compose up --build -d
```

For an external application running directly on the Docker host:

```ini
SIM_TARGET_URL=http://host.docker.internal:5005/api/all_streams
```

For a remote application, use its complete public or private HTTP endpoint:

```ini
SIM_TARGET_URL=https://edge.example.org/api/all_streams
```

Any HTTP `2xx` response counts as a successful delivery. Network failures and
non-`2xx` responses appear in the simulator's delivery log. Records are not
retried automatically, preventing unintended duplicate events.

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

It deliberately has no Q-PRIME weight or placement controls. The external
application evaluates each received record and decides how it should be
processed or stored.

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

## Configuration

| Variable | Default | Purpose |
|---|---:|---|
| `SIM_TARGET_URL` | empty | Complete default HTTP(S) destination URL |
| `SIM_REQUEST_TIMEOUT_SECONDS` | `10` | Timeout for each outbound POST |
| `SIM_PORT` | `8090` | Host port for the simulator UI |

The UI's destination field overrides `SIM_TARGET_URL` for that run.

## Simulator API

| Endpoint | Purpose |
|---|---|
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
    "target_url": "http://host.docker.internal:5005/api/all_streams",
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
SIM_TARGET_URL=http://localhost:5005/api/all_streams python3 app.py
```

The native server also listens on <http://localhost:8090> by default.
