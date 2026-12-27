# Local verification

Windows 11, Python 3.11.18, Streamlit 1.69.0.

- `python -m unittest`: 14 tests passed.
- `python smoke.py`: app script ran without exceptions on the shipped sample
  (`results/app_smoke.json`).
- `streamlit run app.py --server.port 8150`: `/_stcore/health` and `/` returned HTTP 200.
- Not verified: visual appearance in a browser, and the CI workflow (it has not run on GitHub).
