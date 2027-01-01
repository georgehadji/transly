"""Queues worker tasks by name, without importing worker code."""

from celery import Celery

from services.shared.config import settings

# No result backend: nothing in the API reads task results.
celery_client = Celery("transly", broker=settings.celery_broker_url)
