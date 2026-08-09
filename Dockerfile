FROM node:22-alpine AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/backend \
    STRATEGY_REPLAY_UI_HOST=0.0.0.0 \
    STRATEGY_REPLAY_UI_PORT=8501 \
    STRATEGY_REPLAY_FRONTEND_DIST=/app/frontend/dist \
    STRATEGY_REPLAY_REPORTS_ROOT=/app/data/research/strategies

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY backend/ /app/backend/
COPY --from=frontend-builder /build/frontend/dist/ /app/frontend/dist/
RUN mkdir -p /app/data/runtime

EXPOSE 8501
VOLUME ["/app/data"]

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/api/health', timeout=3)"]

CMD ["uvicorn", "app.main:app", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8501"]
