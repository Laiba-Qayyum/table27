# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10

# Pick up Debian security patches newer than the base image.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-dev.txt constraints.txt ./
ARG INSTALL_DEV=true
# constraints.txt pins every transitive dependency so builds are reproducible.
# The cache mount keeps downloads between builds (it is not part of the image), so on a
# flaky network a retry only re-fetches what failed.
RUN --mount=type=cache,target=/root/.cache/pip \
    if [ "$INSTALL_DEV" = "true" ]; then pip install -r requirements-dev.txt -c constraints.txt; \
    else pip install -r requirements.txt -c constraints.txt; fi

RUN useradd --create-home --uid 10001 appuser
COPY --chown=appuser:appuser . .
USER appuser

EXPOSE 8000
# Multiprocess Prometheus metrics: each uvicorn worker writes here; /metrics aggregates.
# --timeout-keep-alive 75 outlives nginx's 60 s upstream keepalive, so nginx never reuses
# a connection uvicorn has just closed (that race showed up as 502s under load).
ENV PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus
CMD ["sh", "-c", "rm -rf $PROMETHEUS_MULTIPROC_DIR && mkdir -p $PROMETHEUS_MULTIPROC_DIR && alembic upgrade head && python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-4} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 75 --no-access-log"]
