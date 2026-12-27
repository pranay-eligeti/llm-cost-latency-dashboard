# LLM cost and latency dashboard

Shows what LLM calls are doing: request volume, which backend served them, input and output
tokens, cost, average / P50 / P95 latency, provider errors, failovers and success rate. It reads
the JSON Lines telemetry written by the
[LLM gateway](https://github.com/pranay-eligeti/llm-smart-fallback-gateway), or by any program
that writes the same schema.

```mermaid
flowchart LR
  G[Gateway] --> F1[(llm_events.jsonl)]
  O[Other LLM apps] --> F2[(llm_events.jsonl)]
  F1 -- read only --> L[dashboard.py: normalise, de-duplicate, aggregate]
  F2 -- read only --> L
  L --> S[app.py: Streamlit UI]
  L --> C[dashboard.py: JSON report / plain HTML]
```

## Setup and run

Python 3.11.

```sh
pip install -r requirements.txt
streamlit run app.py                      # http://127.0.0.1:8150, shipped sample
streamlit run app.py -- --log "../*/runs/llm_events.jsonl"
```

Sources can also come from `LLM_EVENTS_PATHS` (see `.env.example`). Which files are read is
decided by whoever starts the server; the browser can only choose among them. Files are only
opened for reading. The server binds to localhost.

Without any dependency:

```sh
python dashboard.py --json                # metrics as JSON
python dashboard.py                       # minimal HTML view on http://127.0.0.1:8151
```

## Event schema

One JSON object per line:

`ts, project, request_id, attempt_id, team, provider, model, status (ok|error), error_type,
latency_ms, input_tokens, output_tokens, token_basis (measured|estimated|unavailable), cost_usd,
cost_basis (reported|configured_price|unavailable), failover`

An optional `price_note: "illustrative"` marks prices that do not correspond to any bill. No
prompt or response text is part of the schema. Malformed lines are counted and skipped, rows with
a repeated `attempt_id` are dropped, and values of the wrong type are treated as unknown.

## How cost is labelled

| Tile | Meaning |
|---|---|
| Billed cost (provider reported) | `cost_basis = reported`: the provider returned a cost |
| Estimated cost (configured prices) | `cost_basis = configured_price`: token counts x configured price. Not a bill |
| Attempts without cost data | `unavailable`: unknown, deliberately not counted as zero |

Local models have no bill. The gateway prices them with illustrative figures so budgets can be
exercised, and the dashboard says so on screen.

## Measured results

`sample_events.jsonl` is the unmodified telemetry of the gateway's real two-backend outage demo
(Ollama `qwen3:4b` and transformers `SmolLM2-360M-Instruct` on one laptop).

| Metric | Value |
|---|---|
| Requests / attempts | 7 / 9 |
| Request success | 100% (7 of 7) |
| Provider errors | 2 (`connection_error` during the staged outage) |
| Requests that failed over | 2 |
| Latency of successful attempts, avg / P50 / P95 | 6,371 / 5,234 / 10,969 ms |
| Input / output tokens (measured) | 224 / 152 |
| Estimated cost at illustrative prices | $0.000042 |
| Billed cost | $0 (both backends are local) |

With nine attempts these percentiles show that the pipeline works; they are not a performance
characterisation. Reproduce with `python dashboard.py --json` (`results/sample_metrics.json`)
and `python smoke.py`, which runs the Streamlit script headlessly (`results/app_smoke.json`).

## Tests

```sh
python -m unittest -v
```

13 tests: aggregation, normalisation of bad or older records, source handling, HTML escaping and
headless runs of the Streamlit app including filters. They use fixture rows and need no model.

## Design choices and trade-offs

- **Files, not a database.** JSON Lines keeps producers decoupled and the demo inspectable. Every
  rerun re-aggregates in memory, which suits thousands of rows, not millions.
- **Logic outside the UI.** `dashboard.py` has no third-party imports, so metrics are unit
  tested directly and are also available as JSON.
- **Attempt-level records.** Retries and failovers stay visible; requests are rebuilt by
  grouping on `request_id`.

## Limitations

- A request counts as successful if any attempt with its ID succeeded. A producer that reuses one
  ID for several distinct calls (a multi-step workflow) will have them merged.
- Latency is per provider attempt, not end to end, and excludes retry back-off.
- No alerting, retention, authentication or live streaming; refresh by rerunning or "Reload
  files". Not hardened for exposure beyond localhost.
- Figures are only as accurate as what producers log. Tokens marked `unavailable` are missing from
  totals.
