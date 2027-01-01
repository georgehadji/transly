"""Security and operational middleware."""

import logging
import time

import valkey
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from services.shared.config import settings

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        return response


class BodySizeLimitMiddleware:
    """Cut off a request body as soon as it exceeds the limit.

    The multipart parser spools the whole body to disk before any dependency,
    including auth, or route code runs, so a check in a handler is too late.
    Plain ASGI because BaseHTTPMiddleware cannot see the body as it arrives.
    """

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_bytes:
                raise HTTPException(status_code=413, detail="File too large")
            return message

        await self.app(scope, limited_receive if scope["type"] == "http" else receive, send)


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
            # entirely attacker-controlled. Behind a proxy, uvicorn resolves it
            # into request.client for the peers in FORWARDED_ALLOW_IPS (see
            # docker-compose.prod.yml). Keying on it here let any caller
            # bypass the limit outright by varying the header per request
            # (verified: 20/20 requests passed a limit of 5 with a rotating
            # value). request.client.host is the TCP peer, or the address a
            # trusted proxy reported; the client can set neither.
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
