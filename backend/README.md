# AlphaReplay backend

The FastAPI service is the only application entry point. It provides replay,
simulated trading, strategy backtests, blind decision training, review, and data
inventory/refresh APIs.

Run from this directory with:

```bash
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Interactive API documentation is available at `/api/docs`.
