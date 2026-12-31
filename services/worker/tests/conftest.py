"""Shared test setup for the worker."""

import os

# Dummy values so the suite needs no .env, and never reaches a paid provider
# when there is one. Set before any services import: Settings reads them once.
# Kept in step with services/api/tests/conftest.py. Not in a parent conftest,
# because services/worker/evals needs the real keys.
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-outside-tests-0123456789")
os.environ.setdefault("OPENROUTER_API_KEY", "test-openrouter-key")
os.environ.setdefault("DEEPL_API_KEY", "test-deepl-key")
