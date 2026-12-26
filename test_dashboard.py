import tempfile
import unittest
from pathlib import Path
from dashboard import load_events, report, render

class DashboardTests(unittest.TestCase):
    def test_attempts_unknown_cost_and_latency(self):
        rows=[{"provider":"a","status":"ok","latency_ms":10,"cost_usd":.01,"input_tokens":12,"output_tokens":6},
              {"provider":"a","status":"error","latency_ms":30},
              {"provider":"b","status":"ok","latency_ms":20,"cost_usd":0}]
        total=report(rows)["total"]
        self.assertEqual(total["attempts"],3)
        self.assertEqual(total["p95_ms"],30)
        self.assertEqual(total["unknown_cost_attempts"],1)
        self.assertEqual(total["known_tokens"],18)
        self.assertEqual(total["known_cost_usd"],.01)

    def test_corrupt_rows(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"events"
            p.write_text('{"provider":"a"}\ntruncated\n')
            self.assertEqual(load_events(p),([{"provider":"a"}],1))

    def test_escape(self):
        self.assertIn("&lt;x&gt;",render([{"provider":"<x>"}],0))

if __name__=="__main__":
    unittest.main()
