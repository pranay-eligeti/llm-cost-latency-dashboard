# LLM cost and latency dashboard

Reads attempt-level telemetry from the gateway and reports counts, success, p50/p95 latency, known token counts and known USD costs. Unknown costs are explicitly separated rather than pretending missing data is free.

```mermaid
flowchart LR
 Providers --> Gateway --> JSONL --> Aggregator --> Dashboard
```

## Run

The standalone repository includes three captured events from the gateway's local fixture demo (not actual inference). For fresh data, run the gateway demo in the separate `llm-smart-fallback-gateway` repository and use `--log PATH_TO_GATEWAY/runs/events.jsonl`. From this folder:

```sh
python -m unittest -v
python dashboard.py --json
python dashboard.py
```

Open http://127.0.0.1:8090. Use `--log PATH` for another telemetry file. Fixture demo costs $0 in external inference fees; local electricity not measured. Real cost depends on actual configured prices and logged usage.

## Interview

Show the provider failure, secondary success, latency and unpriced attempt count. A partial/malformed JSONL record is counted, not silently included. The dashboard refreshes every ten seconds, reports per attempt rather than per logical request, and is designed for local single-file demos rather than a production telemetry database. Test with `python -m unittest -v`.
