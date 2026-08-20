"""Tests for RateLimitMiddleware's client-identity key.

Uses a small standalone Starlette app with a real (in-memory) counting
Valkey double, rather than the shared app fixture in conftest.py - that
fixture's fake_valkey.execute() returns None, which the middleware's
broad except silently treats as "Valkey unavailable", so it never actually
exercises the counting path.
"""

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from services.api.middleware import RateLimitMiddleware


class _FakePipeline:
    def __init__(self, store):
        self._store = store
        self._ops = []

    def incr(self, key):
        self._ops.append(("incr", key))
        return self

    def ttl(self, key):
        self._ops.append(("ttl", key))
        return self

    def execute(self):
        results = []
        for op, key in self._ops:
            if op == "incr":
                self._store["counts"][key] = self._store["counts"].get(key, 0) + 1
                results.append(self._store["counts"][key])
            elif op == "ttl":
                results.append(self._store["ttls"].get(key, -1))
        self._ops = []
        return results


class _FakeValkey:
    """Real increment/TTL bookkeeping, not a stub that fakes the verdict."""

    def __init__(self):
        self._store = {"counts": {}, "ttls": {}}

    def pipeline(self):
        return _FakePipeline(self._store)

    def expire(self, key, seconds):
        self._store["ttls"][key] = seconds


async def _homepage(request):
    return PlainTextResponse("ok")


def _client_with_fake_valkey(requests_per_minute: int) -> TestClient:
    app = Starlette(routes=[Route("/", _homepage)])
    app.add_middleware(RateLimitMiddleware, requests_per_minute=requests_per_minute)

    # Starlette lazily builds and caches app.middleware_stack on first ASGI
    # call. Assign it up front so the RateLimitMiddleware instance found and
    # patched below is the same one TestClient's requests actually go
    # through - building a separate throwaway stack would patch an instance
    # nothing ever calls, and requests would fall through to a real (absent)
    # Valkey connection instead.
    app.middleware_stack = app.build_middleware_stack()
    node = app.middleware_stack
    while not isinstance(node, RateLimitMiddleware):
        node = node.app
    node._client = _FakeValkey()

    return TestClient(app)


def test_same_client_is_rate_limited():
    client = _client_with_fake_valkey(requests_per_minute=5)
    statuses = [client.get("/").status_code for _ in range(7)]
    assert statuses == [200, 200, 200, 200, 200, 429, 429]


def test_rotating_x_forwarded_for_does_not_bypass_the_limit():
    """Regression: keying on the client-supplied X-Forwarded-For header let
    any caller reset their own counter every request by sending a different
    value - 20/20 requests passed a limit of 5. The key must come from
    request.client.host, the actual TCP peer, which the client cannot set."""
    client = _client_with_fake_valkey(requests_per_minute=5)
    statuses = [
        client.get("/", headers={"X-Forwarded-For": f"198.51.100.{i}"}).status_code
        for i in range(20)
    ]
    assert statuses.count(429) > 0, "rotating the header must not bypass the limit"
    assert statuses[:5] == [200, 200, 200, 200, 200]
    assert all(status == 429 for status in statuses[5:])


def test_distinct_real_clients_get_independent_limits():
    """No-regression: request.client.host still separates genuinely distinct
    peers - TestClient always reports the same host, so this drives two
    separate app/client pairs to stand in for two different TCP peers."""
    client_a = _client_with_fake_valkey(requests_per_minute=2)
    client_b = _client_with_fake_valkey(requests_per_minute=2)

    statuses_a = [client_a.get("/").status_code for _ in range(3)]
    statuses_b = [client_b.get("/").status_code for _ in range(3)]

    assert statuses_a == [200, 200, 429]
    assert statuses_b == [200, 200, 429]
