# Q-PRIME IoT Assistant — web app (`:3000`, `/assistant/`)

Next.js UI for the Q-PRIME AI/NLP application service: a sensor dashboard and
a chat page that answers questions about the IoT deployment in plain English.

Adapted for Q-PRIME from the IoT-Edge capstone project (LIEF, Western Sydney
University).

## What changed for Q-PRIME

- **No AWS.** The `/api/dashboard/*` routes used to call Athena directly. They
  now send the same Presto SQL to the Q-PRIME core's continuum query API
  (`lib/continuum.js`), so the charts work with zero cloud credentials.
- **Continuum-first data source.** The Edge/Cloud toggle became
  *Continuum (edge + cloud)* — the default — with *Edge only* and *Cloud only*
  as filters (`lib/sql.js`, `components/DataSourceSelector.jsx`).
- **One table.** Every query targets `qprime.continuum`; the tier filter
  travels alongside the SQL as `scope`.
- **Served under `/assistant`.** `next.config.mjs` sets `basePath` so the app
  works behind the Q-PRIME gateway on <http://localhost:8080/assistant/>.
  Port 3000 still works directly (`/` redirects to `/assistant`).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LLM_API` | `http://qprime-nlp:5500` | The AI/NLP service answering chat queries |
| `QPRIME_CORE_URL` | `http://qprime-core:5005` | Core continuum query API (dashboard charts) |
| `NEXT_PUBLIC_BASE_PATH` | `/assistant` | Base path; build-time, baked into the bundle |
| `NEXT_PUBLIC_SQL_TABLE_NAME` | `qprime.continuum` | Optional table override |

## Development

```bash
npm install                     # node 20+
npm run dev                     # http://localhost:3000 (no base path)
NEXT_PUBLIC_BASE_PATH=/assistant npm run build && npm start
```

The stack builds it for you: `docker compose up -d --build`.
