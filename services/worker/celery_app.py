"""Celery application for Transly background workers."""

import os
from pathlib import Path

from celery import Celery
from dotenv import load_dotenv

# The worker reads provider keys and broker URLs straight from the environment.
# Load the repo-root .env so it sees the same configuration as the API; existing
# environment variables win, so container-level settings are never overridden.
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

broker_url = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
result_backend = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/2")

app = Celery(
    "transly",
    broker=broker_url,
    backend=result_backend,
    # Task modules must be listed individually: services.worker.tasks is a
    # namespace package that does not import its submodules.
    include=[
        "services.worker.tasks.parse_document",
        "services.worker.tasks.translate_document",
    ],
)

app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=3600,
    worker_prefetch_multiplier=1,
)

if __name__ == "__main__":
    app.start()
