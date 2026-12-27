"""Run the Streamlit script headlessly against fixture rows and the shipped sample."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import dashboard
from test_telemetry import FAILOVER

APP = str(Path(__file__).with_name("app.py"))


def metrics_of(at):
    return {item.label: item.value for item in at.metric}


class AppTests(unittest.TestCase):
    def run_app(self, path):
        patch = mock.patch.dict(os.environ, {"LLM_EVENTS_PATHS": str(path)})
        patch.start()
        self.addCleanup(patch.stop)
        at = AppTest.from_file(APP, default_timeout=60).run()
        self.assertFalse(at.exception, [e.message for e in at.exception])
        return at

    def fixture_file(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "events.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in FAILOVER), encoding="utf-8")
        return path

    def test_tiles_and_filters(self):
        at = self.run_app(self.fixture_file())
        values = metrics_of(at)
        self.assertEqual((values["Requests"], values["Attempts"], values["Failover requests"]),
                         ("2", "3", "1"))
        self.assertEqual(values["Billed cost (provider reported)"], "$0.250000")
        self.assertEqual(values["Estimated cost (configured prices)"], "$0.500000")
        self.assertEqual(len(at.echarts_chart), 3)
        at.multiselect(key="provider").select("two").run()
        self.assertEqual(metrics_of(at)["Attempts"], "1")
        at.multiselect(key="provider").unselect("two").run()
        at.toggle(key="failover_only").set_value(True).run()
        self.assertEqual(metrics_of(at)["Requests"], "1")
        at.segmented_control(key="dimension").set_value("model").run()
        self.assertFalse(at.exception)

    def test_missing_source_shows_guidance(self):
        at = self.run_app("does-not-exist.jsonl")
        self.assertIn("No telemetry files", at.info[0].value)

    def test_shipped_sample_matches_the_library(self):
        rows, invalid, _ = dashboard.load_sources([dashboard.SAMPLE])
        self.assertEqual(invalid, 0)
        at = self.run_app(dashboard.SAMPLE)
        self.assertEqual(metrics_of(at)["Attempts"], f"{len(rows):,}")


if __name__ == "__main__":
    unittest.main()
