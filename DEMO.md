# 30-second demonstration

```sh
pip install -r requirements.txt
streamlit run app.py          # open http://127.0.0.1:8150
```

- 0-10 s: "7 requests, 9 attempts, 100% request success, 2 failovers." These come from a real
  outage of the primary model endpoint.
- 10-20 s: open the failover table: two `connection_error` attempts, then the second runtime
  answering under the same request ID.
- 20-30 s: the cost tiles: billed cost is zero because the models are local; the estimate uses
  illustrative prices and unknown cost is counted separately. Toggle "Only requests that failed
  over".
