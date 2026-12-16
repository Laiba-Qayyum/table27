"""Celery worker + beat schedule.

The worker only does housekeeping that is safe to delay. If it is down:
- holds still expire on time (every read/write path checks hold_expires_at itself);
  the live map is just refreshed by polling instead of pushes;
- refunds wait in REFUND_PENDING (durable in Postgres) and run when it is back.
"""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery("table27", broker=settings.redis_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_acks_late=True,  # a task killed mid-run is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_retry_delay=10,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "expire-stale-holds": {"task": "app.workers.tasks.expire_holds", "schedule": 15.0},
        "process-refunds": {"task": "app.workers.tasks.process_refunds", "schedule": 30.0},
    },
)
