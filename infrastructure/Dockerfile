FROM node:22-bookworm-slim AS ui
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/tsconfig.json frontend/build.mjs ./
COPY frontend/src ./src
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.11.17 AS uv
FROM python:3.12-slim-bookworm AS base
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1
COPY voice/pyproject.toml voice/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --extra opus --no-cache \
    && mkdir /data && chown 10001:10001 /data
COPY voice/edith_voice/*.py ./edith_voice/

FROM base AS worker
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && uv sync --locked --no-dev --no-install-project --extra local --no-cache
USER 10001:10001
CMD ["python", "-m", "edith_voice.worker", "--model", "/model", "--device", "cpu"]

FROM base AS dashboard
COPY --from=ui /build/voice/edith_voice/web/dist/ ./edith_voice/web/dist/
USER 10001:10001
EXPOSE 8782
CMD ["uvicorn", "edith_voice.rehearsal:app", "--factory", "--host", "0.0.0.0", "--port", "8782", "--no-access-log"]
