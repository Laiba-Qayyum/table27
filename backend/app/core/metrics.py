"""Prometheus metrics.

uvicorn runs several worker processes, so metrics use prometheus_client's multiprocess
mode (PROMETHEUS_MULTIPROC_DIR) and /metrics aggregates all workers.
"""

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
    multiprocess,
)

# The worker shares the API image (and this env var); make sure the directory exists
# in every process that might increment a metric.
if _dir := os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
    os.makedirs(_dir, exist_ok=True)

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
HOLD_ATTEMPTS = Counter("booking_hold_attempts_total", "Hold attempts by outcome", ["result"])
PAYMENT_EVENTS = Counter("payment_webhook_events_total", "Webhook outcomes", ["outcome"])
TICKET_SCANS = Counter("ticket_scans_total", "Ticket scans by result", ["result"])
DEGRADED = Counter("dependency_degraded_total", "Requests served in degraded mode", ["dependency"])


def render() -> tuple[bytes, str]:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)  # type: ignore[no-untyped-call]
        return generate_latest(registry), CONTENT_TYPE_LATEST
    from prometheus_client import REGISTRY

    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
