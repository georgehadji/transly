"""Security and operational middleware."""

import logging
import time

import valkey
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from services.api.config import settings

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "geolocation=(), microphone=(), camera=()"
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Simple rate limiter using Valkey. Limits requests per IP per minute."""

    def __init__(self, app, requests_per_minute: int = 120):
        super().__init__(app)
        self.requests_per_minute = requests_per_minute
        self._client: valkey.Valkey | None = None

    @property
    def client(self) -> valkey.Valkey:
        if self._client is None:
            self._client = valkey.from_url(settings.valkey_url)
        return self._client

    async def dispatch(self, request: Request, call_next):
        try:
            # Not request.headers.get("X-Forwarded-For", ...): that header is
            # entirely attacker-controlled - this app has no trusted-proxy
            # allowlist to validate or strip it. Keying on it let any caller
            # bypass the limit outright by varying the header per request
            # (verified: 20/20 requests passed a limit of 5 with a rotating
            # value). request.client.host is the actual TCP peer address and
            # cannot be spoofed by the client.
            client_ip = request.client.host or "unknown"
            key = f"ratelimit:{client_ip}"

            pipe = self.client.pipeline()
            pipe.incr(key)
            pipe.ttl(key)
            count, ttl = pipe.execute()

            # Only start the clock when the window opens. Refreshing the TTL on
            # every request would keep extending the same window, so a client
            # that polls steadily would never get its allowance back.
            if ttl < 0:
                self.client.expire(key, 60)

            if count > self.requests_per_minute:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Try again later."},
                )
        except Exception:
            # If Valkey is unavailable, allow the request through but log it.
            logger.exception("Rate limiting check failed; allowing request")

        return await call_next(request)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        duration = time.time() - start
        logger.info(
            "method=%s path=%s status=%s duration=%.3fs",
            request.method,
            request.url.path,
            response.status_code,
            duration,
        )
        return response
