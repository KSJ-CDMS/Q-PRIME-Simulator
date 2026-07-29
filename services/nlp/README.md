# Q-PRIME AI / NLP application service (`:5500`)

Turns a natural-language question about the deployment into SQL, asks the
Q-PRIME core for the rows, and summarises the answer.

Adapted for Q-PRIME from the IoT-Edge capstone project (LIEF, Western Sydney
University), whose AI/NLP service this is.

## What changed for Q-PRIME

The original service targeted **one tier at a time**: either the AWS Athena
table (cloud) or a local edge table, chosen by the user. Q-PRIME removes that
fork - the generated SQL targets the **continuum**, a single logical table the
core builds over both storage tiers:

- `AINatural.generate_sql()` always emits SQL against `qprime.continuum`;
- the requested scope (`continuum` by default, `edge` / `cloud` as filters)
  travels to the core as the `isCloud` query parameter;
- the answer states where the data came from, e.g.
  *"The door was opened 24 times today (24 records: 18 edge, 6 cloud)."*

Summaries are produced by the rule-based `InfSummary` - no LLM, no network,
nothing to download. `LLMInference` (Ollama) is optional; set
`USE_LLM_SUMMARY=1` and run the stack with `--profile llm`.

## API

```
POST /api/query
{
  "query":  "how many door events today",
  "type":   "natural" | "sql",
  "scope":  "continuum" | "edge" | "cloud"     (optional, default continuum)
}
```

Response: `sql-query`, `nl-query`, `sensor-data` (the core's rows),
`inferred-results` (`{ok, text, meta}`), `layer`/`scope`, `edge-count`,
`cloud-count`.

`GET /api/health` reports whether the core is reachable and which table is
being queried.

## Files

| File | Purpose |
|---|---|
| `app.py` | Flask service: query endpoint, continuum fetch, tier reporting |
| `AINatural.py` | NL → Presto/Athena SQL (rule + fuzzy templates, device/event mapping, time parsing) |
| `InfSummary.py` | Rule-based summariser that turns rows into an answer |
| `LLMInference.py` | Optional Ollama summariser |
| `cloud-db-schema.json` | Column reference for the paper's flat sensor table |

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `EDGE_SERVER_API` | `http://qprime-core:5005/api/all_streams` | The continuum query API |
| `CONTINUUM_DB` / `CONTINUUM_TABLE` | `qprime` / `continuum` | Table the generated SQL targets |
| `EPOCH_SCALE` | `s` | Timestamp unit (the core normalises records to seconds) |
| `LOCAL_TZ_NAME` | `Australia/Sydney` | Timezone for phrases like "today" |
| `USE_LLM_SUMMARY` | *(off)* | Use Ollama instead of the rule-based summariser |
| `OLLAMA_HOST` / `MODEL` | `http://ollama:11434` / `qwen2.5:7b-instruct-q4_K_M` | Optional LLM |

## Running without Docker

```bash
pip install -r requirements.txt
EDGE_SERVER_API=http://localhost:5005/api/all_streams python app.py   # :5500
```
