"""Streamlit interface over LLM call telemetry.

    streamlit run app.py
    streamlit run app.py -- --log ../*/runs/llm_events.jsonl

Which files are read is set by whoever starts the server (--log or
LLM_EVENTS_PATHS); the browser can only choose among those files.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

import dashboard

st.set_page_config(page_title="LLM cost and latency", layout="wide")


@st.cache_data(max_entries=8, show_spinner=False)
def load(signature):
    """signature = ((path, mtime_ns, size), ...) so edits invalidate the cache."""
    return dashboard.load_sources([Path(path) for path, _, _ in signature])


def cli_logs():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--log", action="append")
    return parser.parse_known_args(sys.argv[1:])[0].log


def label(path):
    parts = path.resolve().parts
    return "/".join(parts[-3:])


def fmt(value, pattern="{:,.0f}", missing="n/a"):
    return missing if value is None else pattern.format(value)


def bar_chart(frame, series, alt, stack=False):
    """Grouped or stacked bars: one category per provider, one series per column."""
    st.echarts_chart(
        {"tooltip": {"trigger": "axis"}, "legend": {"top": 0},
         "grid": {"left": 8, "right": 8, "bottom": 8, "containLabel": True},
         "dataset": {"source": frame},
         "xAxis": {"type": "category"}, "yAxis": {"type": "value"},
         "series": [{"type": "bar", "name": name, **({"stack": "total"} if stack else {})}
                    for name in series]},
        alt=alt)


st.title("LLM cost and latency")
st.caption("One row of telemetry per provider attempt. Retries and failovers share a request ID.")

files = dashboard.resolve_sources(dashboard.configured_patterns(cli_logs()))
with st.sidebar:
    st.header("Filters")
    by_label = {label(path): path for path in files}
    chosen = st.multiselect("Telemetry files", list(by_label), default=list(by_label),
                            key="files")
    st.button("Reload files", on_click=load.clear)

if not files:
    st.info("No telemetry files found. Run the gateway demo, or start with "
            "`streamlit run app.py -- --log PATH`.")
    st.stop()

signature = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size)
                  for p in (by_label[name] for name in chosen))
rows, invalid, duplicates = load(signature)

with st.sidebar:
    filters = {}
    for field, title in (("project", "Project"), ("team", "Team"), ("provider", "Provider"),
                         ("model", "Model"), ("status", "Status")):
        options = sorted({str(r[field] or "unknown") for r in rows})
        filters[field] = st.multiselect(title, options, key=field, placeholder="All")
    days = sorted({r["ts"][:10] for r in rows if r["ts"]})
    if len(days) > 1:
        first, last = (datetime.fromisoformat(d).date() for d in (days[0], days[-1]))
        period = st.date_input("UTC date range", (first, last), min_value=first, max_value=last,
                               key="period")
    else:
        period = None
    failover_only = st.toggle("Only requests that failed over", key="failover_only")

if period and len(period) == 2:
    start, end = (d.isoformat() for d in period)
    rows = [r for r in rows if r["ts"] and start <= r["ts"][:10] <= end]
if failover_only:
    rows = [r for group in dashboard.group_requests(rows)
            if any(a["failover"] for a in group) for r in group]
for field, selected in filters.items():
    if selected:
        rows = [r for r in rows if str(r[field] or "unknown") in selected]

if invalid or duplicates:
    st.warning(f"Skipped {invalid} malformed line(s) and {duplicates} duplicate attempt(s).")
if not rows:
    st.info("No attempts match the current selection.")
    st.stop()

m = dashboard.metrics(rows)

st.subheader("Reliability")
with st.container(horizontal=True):
    st.metric("Requests", f"{m['requests']:,}", border=True)
    st.metric("Request success", fmt(m["request_success_rate"], "{:.1%}"), border=True,
              help="Share of request IDs with at least one successful attempt.")
    st.metric("Attempts", f"{m['attempts']:,}", border=True)
    st.metric("Provider errors", f"{m['errors']:,}", border=True)
    st.metric("Failover requests", f"{m['failover_requests']:,}", border=True,
              help="Requests with an attempt on a provider other than the route's first choice.")

st.subheader("Latency and tokens")
with st.container(horizontal=True):
    st.metric("Average latency", fmt(m["ok_avg_ms"], "{:,.0f} ms"), border=True)
    st.metric("P50 latency", fmt(m["ok_p50_ms"], "{:,.0f} ms"), border=True)
    st.metric("P95 latency", fmt(m["ok_p95_ms"], "{:,.0f} ms"), border=True)
    st.metric("Input tokens", f"{m['input_tokens']:,}", border=True)
    st.metric("Output tokens", f"{m['output_tokens']:,}", border=True)
basis = m["token_basis"]
st.caption("Latency covers successful attempts only; percentiles use the nearest rank. Token basis "
           f"per attempt: {basis.get('measured', 0)} measured, {basis.get('estimated', 0)} "
           f"estimated, {basis.get('unavailable', 0)} unavailable.")

st.subheader("Cost")
with st.container(horizontal=True):
    st.metric("Billed cost (provider reported)", f"${m['reported_cost_usd']:.6f}", border=True)
    st.metric("Estimated cost (configured prices)", f"${m['configured_price_cost_usd']:.6f}",
              border=True)
    st.metric("Attempts without cost data", f"{m['unknown_cost_attempts']:,}", border=True,
              help="Unavailable is not the same as free.")
st.caption("Estimated cost is token counts multiplied by the prices in the producer's "
           "configuration. It is not a bill.")
if any(r["price_note"] == "illustrative" for r in rows):
    st.info("Some prices are illustrative: local models have no bill, so these amounts only show "
            "how a budget would behave.")

providers = dashboard.breakdown(rows, "provider")
frame = lambda columns: pd.DataFrame(
    [{"provider": name, **{title: value[key] for title, key in columns}}
     for name, value in providers.items()])
left, middle, right = st.columns(3)
with left:
    st.markdown("**Attempts by provider**")
    attempts = frame([("Succeeded", "ok"), ("Failed", "errors")])
    bar_chart(attempts, ["Succeeded", "Failed"], "Successful and failed attempts per provider",
              stack=True)
with middle:
    st.markdown("**Latency of successful attempts (ms)**")
    bar_chart(frame([("P50", "ok_p50_ms"), ("P95", "ok_p95_ms")]), ["P50", "P95"],
              "Median and 95th percentile latency per provider")
with right:
    st.markdown("**Tokens by provider**")
    bar_chart(frame([("Input", "input_tokens"), ("Output", "output_tokens")]),
              ["Input", "Output"], "Input and output tokens per provider", stack=True)

st.subheader("Comparison")
dimension = st.segmented_control("Compare by", ["provider", "model", "project", "team"],
                                 default="provider", required=True, key="dimension")
comparison = pd.DataFrame(
    [{dimension: name, "requests": v["requests"], "attempts": v["attempts"],
      "success rate": v["attempt_success_rate"], "avg ms": v["ok_avg_ms"],
      "p50 ms": v["ok_p50_ms"], "p95 ms": v["ok_p95_ms"], "input tokens": v["input_tokens"],
      "output tokens": v["output_tokens"], "billed USD": v["reported_cost_usd"],
      "estimated USD": v["configured_price_cost_usd"], "no cost": v["unknown_cost_attempts"]}
     for name, v in dashboard.breakdown(rows, dimension).items()])
st.dataframe(comparison, hide_index=True, alt="Metrics compared by the selected dimension",
             column_config={
                 "success rate": st.column_config.NumberColumn(format="percent"),
                 "billed USD": st.column_config.NumberColumn(format="%.6f"),
                 "estimated USD": st.column_config.NumberColumn(format="%.6f")})

columns = ["ts", "request_id", "provider", "status", "error_type", "latency_ms", "failover"]
left, right = st.columns([1, 2])
with left:
    st.subheader("Provider errors")
    errors = dashboard.error_counts(rows)
    if errors:
        st.dataframe(pd.DataFrame(errors), hide_index=True,
                     alt="Failed attempts by provider and error type")
    else:
        st.caption("No failed attempts in this selection.")
with right:
    st.subheader("Failover events")
    events = [r for group in dashboard.group_requests(rows)
              if any(a["failover"] for a in group) for r in group]
    if events:
        st.dataframe(pd.DataFrame(events)[columns], hide_index=True,
                     alt="Every attempt of each request that failed over, in time order")
    else:
        st.caption("No failovers in this selection.")

st.subheader("All attempts")
table = pd.DataFrame(rows)[list(dashboard.FIELDS)]
st.dataframe(table, hide_index=True, alt="Filtered telemetry rows, one per provider attempt")
st.download_button("Download CSV", table.to_csv(index=False), "llm_attempts.csv", "text/csv")
