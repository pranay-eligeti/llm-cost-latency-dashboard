"""Aggregation, normalisation and source handling. All rows here are test fixtures."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import dashboard


def row(**kwargs):
    base = {"ts": "2026-01-01T00:00:00+00:00", "project": "p", "request_id": "r1",
            "attempt_id": "a1", "team": "t", "provider": "one", "model": "m", "status": "ok",
            "error_type": None, "latency_ms": 100.0, "input_tokens": 10, "output_tokens": 5,
            "token_basis": "measured", "cost_usd": 0.5, "cost_basis": "configured_price",
            "failover": False}
    return {**base, **kwargs}


FAILOVER = [
    row(attempt_id="a1", status="error", error_type="connection_error", latency_ms=2000,
        input_tokens=None, output_tokens=None, token_basis="unavailable", cost_usd=None,
        cost_basis="unavailable"),
    row(attempt_id="a2", provider="two", failover=True, latency_ms=300, cost_usd=0.25,
        cost_basis="reported"),
    row(attempt_id="a3", request_id="r2", latency_ms=100),
]


class MetricTests(unittest.TestCase):
    def test_requests_failovers_and_cost_bases(self):
        m = dashboard.metrics(FAILOVER)
        self.assertEqual((m["requests"], m["successful_requests"], m["attempts"], m["errors"]),
                         (2, 2, 3, 1))
        self.assertEqual((m["failover_requests"], m["failover_recovered"]), (1, 1))
        self.assertEqual((m["reported_cost_usd"], m["configured_price_cost_usd"]), (0.25, 0.5))
        self.assertEqual(m["unknown_cost_attempts"], 1)
        self.assertEqual((m["ok_avg_ms"], m["ok_p50_ms"], m["ok_p95_ms"]), (200, 100, 300))
        self.assertEqual(m["token_basis"], {"unavailable": 1, "measured": 2})

    def test_empty(self):
        m = dashboard.metrics([])
        self.assertIsNone(m["request_success_rate"])
        self.assertIsNone(m["p95_ms"])
        self.assertIn("No events", dashboard.render([], 0))

    def test_breakdown_and_errors(self):
        report = dashboard.report(FAILOVER)
        self.assertEqual(report["providers"]["one"]["attempts"], 2)
        self.assertEqual(report["errors"],
                         [{"provider": "one", "error_type": "connection_error", "attempts": 1}])


class NormalizeTests(unittest.TestCase):
    def test_first_mvp_format(self):
        legacy = {"request_id": "r", "timestamp": 1798282786.3, "provider": "x", "attempt": 2,
                  "status": "error", "error": "URLError", "latency_ms": 5}
        out = dashboard.normalize(legacy)
        self.assertTrue(out["ts"].startswith("2026-12-"))
        self.assertEqual((out["error_type"], out["failover"], out["cost_basis"]),
                         ("URLError", True, "unavailable"))

    def test_untrustworthy_values_become_unknown(self):
        out = dashboard.normalize({"provider": "x", "latency_ms": -1, "cost_usd": "free",
                                   "input_tokens": float("nan"), "ts": "yesterday", "team": 7})
        for field in ("latency_ms", "cost_usd", "input_tokens", "ts", "team"):
            self.assertIsNone(out[field], field)
        self.assertEqual(out["status"], "error")

    def test_hostile_lines_do_not_crash_the_report(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "events.jsonl"
            path.write_text("[" * 100_000 + "\n" + '{"provider":"x","latency_ms":1' + "0" * 400
                            + ',"input_tokens":1e308}\n', encoding="utf-8")
            rows, invalid, _ = dashboard.load_sources([path])
        self.assertEqual((len(rows), invalid), (1, 1))
        self.assertEqual((rows[0]["latency_ms"], rows[0]["input_tokens"]), (None, None))
        json.dumps(dashboard.report(rows), allow_nan=False)


class SourceTests(unittest.TestCase):
    def test_globs_duplicates_and_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a", "b"):
                folder = Path(d) / name / "runs"
                folder.mkdir(parents=True)
                (folder / "llm_events.jsonl").write_text(
                    json.dumps(row()) + "\n{broken\n\n", encoding="utf-8")
            paths = dashboard.resolve_sources([f"{d}/*/runs/llm_events.jsonl", f"{d}/missing"])
            before = [p.stat().st_mtime_ns for p in paths]
            rows, invalid, duplicates = dashboard.load_sources(paths)
            self.assertEqual((len(paths), len(rows), invalid, duplicates), (2, 1, 2, 1))
            self.assertEqual([p.stat().st_mtime_ns for p in paths], before)

    def test_source_precedence(self):
        with mock.patch.dict(os.environ, {"LLM_EVENTS_PATHS": os.pathsep.join(["x", "y"])}):
            self.assertEqual(dashboard.configured_patterns(), ["x", "y"])
            self.assertEqual(dashboard.configured_patterns(["z"]), ["z"])
        with mock.patch.dict(os.environ, {"LLM_EVENTS_PATHS": ""}):
            self.assertEqual(dashboard.configured_patterns(), [str(dashboard.SAMPLE)])


if __name__ == "__main__":
    unittest.main()
