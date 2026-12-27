"""Read LLM call telemetry and summarise it. Standard library only.

    python dashboard.py --json                 # metrics for the shipped sample
    python dashboard.py --log "runs/*.jsonl"   # dependency-free HTML view

The Streamlit interface in app.py builds on the functions here. Sources are only
ever opened for reading.
"""
import argparse
import glob
import html
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).parent
SAMPLE = HERE / "sample_events.jsonl"
FIELDS = ("ts", "project", "request_id", "attempt_id", "team", "provider", "model", "status",
          "error_type", "latency_ms", "input_tokens", "output_tokens", "token_basis",
          "cost_usd", "cost_basis", "failover", "price_note")


def load_events(path):
    rows, invalid = [], 0
    if not Path(path).exists():
        return rows, invalid
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not isinstance(row.get("provider"), str):
                raise ValueError()
            rows.append(row)
        except (ValueError, TypeError, RecursionError):  # recursion: absurdly deep JSON
            invalid += 1
    return rows, invalid


def numeric(value):
    # The ceiling rejects inf and absurd values that would overflow sums; NaN fails both tests.
    return type(value) in (int, float) and 0 <= value <= 1e15


def normalize(row):
    """Map a raw event (including the first gateway MVP format) onto the schema."""
    out = {field: row.get(field) for field in FIELDS}
    out["provider"] = row.get("provider")
    ts = row.get("ts", row.get("timestamp"))
    try:
        if numeric(ts):
            moment = datetime.fromtimestamp(ts, timezone.utc)
        else:
            moment = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            moment = moment.replace(tzinfo=moment.tzinfo or timezone.utc)
        out["ts"] = moment.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        out["ts"] = None
    for field in ("project", "team", "model", "error_type"):
        value = row.get(field)
        out[field] = value if isinstance(value, str) else None
    out["error_type"] = out["error_type"] or (row.get("error") if isinstance(row.get("error"), str)
                                              else None)
    out["status"] = "ok" if row.get("status") == "ok" else "error"
    for field in ("latency_ms", "input_tokens", "output_tokens", "cost_usd"):
        out[field] = row.get(field) if numeric(row.get(field)) else None
    has_tokens = out["input_tokens"] is not None or out["output_tokens"] is not None
    if out["token_basis"] not in ("measured", "estimated", "unavailable"):
        measured = row.get("usage_measured") is True and has_tokens
        out["token_basis"] = "measured" if measured else "unavailable"
    if out["cost_basis"] not in ("reported", "configured_price", "unavailable"):
        out["cost_basis"] = "unavailable"  # origin of the number is unknown
    out["failover"] = row.get("failover") is True or (
        "failover" not in row and type(row.get("attempt")) is int and row["attempt"] > 1)
    return out


def resolve_sources(patterns):
    """Expand files and glob patterns into a de-duplicated list of existing files."""
    found = {}
    for pattern in patterns:
        pattern = os.path.expanduser(str(pattern).strip())
        if not pattern:
            continue
        matches = sorted(glob.glob(pattern, recursive=True)) or [pattern]
        for match in matches:
            if Path(match).is_file():
                found.setdefault(Path(match).resolve(), Path(match))
    return list(found.values())


def configured_patterns(cli_logs=None):
    """--log arguments win, then LLM_EVENTS_PATHS, then the shipped sample."""
    if cli_logs:
        return list(cli_logs)
    env = os.environ.get("LLM_EVENTS_PATHS", "")
    return [p for p in env.split(os.pathsep) if p.strip()] or [str(SAMPLE)]


def load_sources(paths):
    """Return (normalised rows, invalid line count, duplicates dropped)."""
    rows, invalid, duplicates, seen = [], 0, 0, set()
    for path in paths:
        raw, bad = load_events(path)
        invalid += bad
        for item in raw:
            row = normalize(item)
            if row["attempt_id"]:
                key = (row["project"], str(row["attempt_id"]))
                if key in seen:  # the same file copied to two places
                    duplicates += 1
                    continue
                seen.add(key)
            rows.append(row)
    rows.sort(key=lambda r: r["ts"] or "")
    return rows, invalid, duplicates


def percentile(ordered, fraction):
    """Nearest-rank percentile of an ascending list."""
    return ordered[math.ceil(fraction * len(ordered)) - 1] if ordered else None


def group_requests(rows):
    """Attempts that share a request_id form one logical request."""
    requests = defaultdict(list)
    for index, row in enumerate(rows):
        rid = row.get("request_id")
        requests[(row.get("project"), str(rid)) if rid else index].append(row)
    return list(requests.values())


def metrics(rows):
    lat = sorted(r["latency_ms"] for r in rows if numeric(r.get("latency_ms")))
    ok_lat = sorted(r["latency_ms"] for r in rows
                    if numeric(r.get("latency_ms")) and r.get("status") == "ok")
    priced = [r for r in rows if numeric(r.get("cost_usd"))]
    total = lambda field: sum(r[field] for r in rows if numeric(r.get(field)))
    cost = lambda basis: sum(r["cost_usd"] for r in priced if r.get("cost_basis") == basis)
    requests = group_requests(rows)
    ok = sum(r.get("status") == "ok" for r in rows)
    good = sum(any(r.get("status") == "ok" for r in group) for group in requests)
    moved = [g for g in requests if any(r.get("failover") for r in g)]
    return {
        "requests": len(requests), "successful_requests": good,
        "request_success_rate": good / len(requests) if requests else None,
        "attempts": len(rows), "ok": ok, "errors": len(rows) - ok,
        "attempt_success_rate": ok / len(rows) if rows else None,
        "failover_requests": len(moved),
        "failover_recovered": sum(any(r.get("failover") and r.get("status") == "ok" for r in g)
                                  for g in moved),
        "avg_ms": sum(lat) / len(lat) if lat else None,
        "p50_ms": percentile(lat, .5), "p95_ms": percentile(lat, .95),
        "ok_avg_ms": sum(ok_lat) / len(ok_lat) if ok_lat else None,
        "ok_p50_ms": percentile(ok_lat, .5), "ok_p95_ms": percentile(ok_lat, .95),
        "input_tokens": total("input_tokens"), "output_tokens": total("output_tokens"),
        "known_tokens": total("input_tokens") + total("output_tokens"),
        "token_basis": dict(Counter(r.get("token_basis") or "unavailable" for r in rows)),
        "reported_cost_usd": cost("reported"),
        "configured_price_cost_usd": cost("configured_price"),
        "known_cost_usd": sum(r["cost_usd"] for r in priced),
        "unknown_cost_attempts": len(rows) - len(priced),
    }


def breakdown(rows, field):
    groups = defaultdict(list)
    for row in rows:
        groups[str(row.get(field) or "unknown")].append(row)
    return {name: metrics(items) for name, items in sorted(groups.items())}


def error_counts(rows):
    counts = Counter((r["provider"], r.get("error_type") or r.get("error") or "unknown")
                     for r in rows if r.get("status") != "ok")
    return [{"provider": p, "error_type": e, "attempts": n} for (p, e), n in counts.most_common()]


def report(rows):
    return {"total": metrics(rows), "providers": breakdown(rows, "provider"),
            "models": breakdown(rows, "model"), "projects": breakdown(rows, "project"),
            "errors": error_counts(rows)}


def render(rows, invalid):
    data = report(rows)
    total = data["total"]
    f = lambda n: "n/a" if n is None else f"{n:,.0f}"
    pct = lambda n: "n/a" if n is None else f"{n:.0%}"
    items = [("Requests", total["requests"]), ("Request success", pct(total["request_success_rate"])),
             ("Attempts", total["attempts"]), ("Failover requests", total["failover_requests"]),
             ("P95 latency (ms)", f(total["p95_ms"])), ("Known tokens", total["known_tokens"]),
             ("Billed (reported) USD", f'{total["reported_cost_usd"]:.6f}'),
             ("Estimated at configured prices USD", f'{total["configured_price_cost_usd"]:.6f}'),
             ("Attempts without cost", total["unknown_cost_attempts"])]
    cards = "".join(f'<div class="metric"><small>{k}</small><strong>{v}</strong></div>'
                    for k, v in items)
    most = max((v["attempts"] for v in data["providers"].values()), default=1)
    table = ""
    for name, v in data["providers"].items():
        table += (f'<tr><td>{html.escape(name)}</td><td><div class="bar" style="width:'
                  f'{100 * v["attempts"] / most:.1f}%"></div>{v["attempts"]}</td><td>{v["ok"]}</td>'
                  f'<td>{f(v["p95_ms"])}</td><td>{v["known_cost_usd"]:.6f}</td>'
                  f'<td>{v["unknown_cost_attempts"]}</td></tr>')
    if not table:
        table = '<tr><td colspan="6">No events yet. Run the gateway demo first.</td></tr>'
    return f"""<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="10"><title>LLM telemetry</title>
<style>body{{font:15px system-ui;margin:0;background:#10161f;color:#ecf1f5}}main{{max-width:1000px;margin:auto;padding:48px 24px}}h1{{font-size:32px;margin:0}}p,small{{color:#99aabf}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px;margin:28px 0}}.metric{{background:#1a2331;padding:18px;border:1px solid #29374a;border-radius:12px}}strong{{display:block;font-size:26px;margin-top:10px}}table{{width:100%;border-collapse:collapse;text-align:left;background:#1a2331}}td,th{{padding:16px;border-bottom:1px solid #29374a}}.bar{{height:6px;background:#38d6ae;border-radius:4px;margin-bottom:5px}}.scroll{{overflow:auto}}</style>
<main><h1>LLM call observability</h1><p>Attempt-level telemetry, auto-refreshes every 10 seconds</p><div class="grid">{cards}</div>
<h2>Provider performance</h2><div class="scroll"><table><thead><tr><th>Provider</th><th>Attempts</th><th>Succeeded</th><th>P95 ms</th><th>Known USD</th><th>No cost</th></tr></thead><tbody>{table}</tbody></table></div><p>Malformed rows: {invalid}. Estimated cost is tokens multiplied by configured prices; it is not a bill. Attempts without cost data are not counted as free.</p></main></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", action="append",
                        help="file or glob; repeatable (default: LLM_EVENTS_PATHS or the sample)")
    parser.add_argument("--port", type=int, default=8151)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    patterns = configured_patterns(args.log)

    def current():
        return load_sources(resolve_sources(patterns))

    if args.json:
        rows, invalid, duplicates = current()
        print(json.dumps({**report(rows), "invalid": invalid, "duplicates": duplicates}, indent=2))
        return

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            rows, invalid, _ = current()
            data = render(rows, invalid).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    print(f"http://127.0.0.1:{args.port}", flush=True)
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
