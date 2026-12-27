"""Headless smoke run of app.py on the shipped sample; writes results/app_smoke.json.

    python smoke.py
"""
import json
import os
from pathlib import Path

from streamlit.testing.v1 import AppTest

HERE = Path(__file__).parent
os.environ.pop("LLM_EVENTS_PATHS", None)


def main():
    at = AppTest.from_file(str(HERE / "app.py"), default_timeout=60).run()
    result = {
        "command": "python smoke.py", "source": "sample_events.jsonl",
        "exceptions": [e.message for e in at.exception],
        "tiles": {m.label: m.value for m in at.metric},
        "charts": len(at.echarts_chart), "tables": len(at.dataframe),
    }
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "app_smoke.json").write_text(json.dumps(result, indent=2) + "\n",
                                                     encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=2))
    if result["exceptions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
