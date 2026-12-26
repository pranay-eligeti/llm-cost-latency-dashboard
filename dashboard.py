"""Summarize actual gateway telemetry without third-party dependencies."""
import argparse
import html
import json
import math
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def load_events(path):
    rows, invalid = [], 0
    if not Path(path).exists():
        return rows, invalid
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not isinstance(row.get("provider"),str):
                raise ValueError()
            rows.append(row)
        except (ValueError, TypeError):
            invalid += 1
    return rows, invalid


def metrics(rows):
    def numeric(v):
        return type(v) in (int,float) and math.isfinite(v) and v>=0
    lat = sorted(r["latency_ms"] for r in rows if numeric(r.get("latency_ms")))
    known = [r["cost_usd"] for r in rows if numeric(r.get("cost_usd"))]
    tokens = sum(r[k] for r in rows for k in ("input_tokens","output_tokens") if numeric(r.get(k)))
    return {"attempts":len(rows),"ok":sum(r.get("status")=="ok" for r in rows),
            "p50_ms":lat[math.ceil(.5*len(lat))-1] if lat else None,
            "p95_ms":lat[math.ceil(.95*len(lat))-1] if lat else None,
            "known_cost_usd":sum(known),"unknown_cost_attempts":len(rows)-len(known),
            "known_tokens":tokens}


def report(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["provider"]].append(row)
    return {"total":metrics(rows),"providers":{p:metrics(items) for p,items in sorted(groups.items())}}


def render(rows, invalid):
    data = report(rows)
    total = data["total"]
    f = lambda n: "—" if n is None else f"{n:,.2f}"
    items = [("Attempts",total["attempts"]),("Succeeded",total["ok"]),
             ("P95 latency (ms)",f(total["p95_ms"])),("Reported cost",f'${total["known_cost_usd"]:.6f}'),
             ("Known tokens",total["known_tokens"]),("Unpriced attempts",total["unknown_cost_attempts"])]
    cards = "".join(f'<div class="metric"><small>{k}</small><strong>{v}</strong></div>' for k,v in items)
    max_attempts = max((v["attempts"] for v in data["providers"].values()),default=1)
    table = ""
    for p,v in data["providers"].items():
        table += f'<tr><td>{html.escape(p)}</td><td><div class="bar" style="width:{100*v["attempts"]/max_attempts:.1f}%"></div>{v["attempts"]}</td><td>{v["ok"]}</td><td>{f(v["p95_ms"])}</td><td>${v["known_cost_usd"]:.6f}</td><td>{v["unknown_cost_attempts"]}</td></tr>'
    if not table:
        table = '<tr><td colspan="6">No events yet. Run the gateway demo first.</td></tr>'
    return f"""<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="10"><title>LLM telemetry</title>
<style>body{{font:15px system-ui;margin:0;background:#10161f;color:#ecf1f5}}main{{max-width:1000px;margin:auto;padding:48px 24px}}h1{{font-size:32px;margin:0}}p,small{{color:#99aabf}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px;margin:28px 0}}.metric{{background:#1a2331;padding:18px;border:1px solid #29374a;border-radius:12px}}strong{{display:block;font-size:26px;margin-top:10px}}table{{width:100%;border-collapse:collapse;text-align:left;background:#1a2331}}td,th{{padding:16px;border-bottom:1px solid #29374a}}.bar{{height:6px;background:#38d6ae;border-radius:4px;margin-bottom:5px}}.scroll{{overflow:auto}}</style>
<main><h1>LLM call observability</h1><p>Attempt-level telemetry · auto-refreshes every 10 seconds</p><div class="grid">{cards}</div>
<h2>Provider performance</h2><div class="scroll"><table><thead><tr><th>Provider</th><th>Attempts</th><th>Succeeded</th><th>P95 ms</th><th>Known USD</th><th>Unpriced</th></tr></thead><tbody>{table}</tbody></table></div><p>Malformed rows: {invalid}. Reported cost excludes attempts without measured pricing; fixture traffic is not real inference.</p></main></html>"""


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--log",default=str(Path(__file__).parent/"sample_events.jsonl"))
    parser.add_argument("--port",type=int,default=8090)
    parser.add_argument("--json",action="store_true")
    args=parser.parse_args()
    if args.json:
        rows,invalid=load_events(args.log)
        print(json.dumps({**report(rows),"invalid":invalid},indent=2))
    else:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                rows,invalid=load_events(args.log)
                data=render(rows,invalid).encode()
                self.send_response(200)
                self.send_header("Content-Type","text/html; charset=utf-8")
                self.send_header("Content-Length",str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        HTTPServer(("127.0.0.1",args.port),Handler).serve_forever()
