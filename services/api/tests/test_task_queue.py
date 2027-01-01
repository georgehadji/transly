"""Other tests mock send_task, so nothing else loads the broker transport."""

from services.worker.celery_app import app


def test_broker_transport_dependencies_are_installed():
    assert app.connection_for_write().transport.driver_type == "redis"
