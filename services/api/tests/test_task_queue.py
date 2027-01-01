"""The queue contract. Other tests mock send_task, so they cannot catch a break here."""

import re
from pathlib import Path

from services.api.task_queue import celery_client
from services.worker.celery_app import app as worker_app

API_DIR = Path(__file__).resolve().parents[1]
API_SOURCE = "\n".join(
    path.read_text(encoding="utf-8")
    for path in API_DIR.rglob("*.py")
    if "tests" not in path.relative_to(API_DIR).parts
)


def test_broker_transport_dependencies_are_installed():
    assert celery_client.connection_for_write().transport.driver_type == "redis"


def test_every_queued_task_name_is_registered_in_the_worker():
    worker_app.loader.import_default_modules()
    queued = set(re.findall(r'"(services\.worker\.tasks\.[\w.]+)"', API_SOURCE))
    assert queued
    assert queued <= set(worker_app.tasks)


def test_api_imports_no_new_worker_code():
    """Shrink this set, never grow it: each entry ties the API image to the worker."""
    imported = re.findall(r"^\s*(?:from|import) (services\.worker[\w.]*)", API_SOURCE, re.M)
    assert set(imported) == {
        "services.worker.exporters.docx_exporter",  # until export is a task (D2)
        "services.worker.translation_memory",  # approved segments are added inline
    }
