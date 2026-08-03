"""Eval harness package marker registration.

The scored evals in this directory hit the network and cost money, so they are
marked `eval` and are never collected by the normal suite (which targets
services/api/tests and services/worker/tests). Run them deliberately with:

    pytest services/worker/evals -m eval
"""


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "eval: live, paid evaluation against OpenRouter; excluded from normal CI",
    )
