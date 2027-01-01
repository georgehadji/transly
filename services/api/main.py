"""Transly FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text

from services.api import progress
from services.api.middleware import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
)
from services.api.progress import get_valkey_client
from services.api.routers import dashboard, documents, glossary, projects, segments
from services.shared.config import settings
from services.shared.db import AsyncSessionLocal, engine


class HealthResponse(BaseModel):
    status: str
    version: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    app.state.version = "0.1.0"
    # Database schema is managed by Alembic migrations; run `alembic upgrade head`
    # before starting the application.
    yield
    await engine.dispose()


logger = logging.getLogger(__name__)

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

app = FastAPI(
    title="Transly API",
    description="Greek-English book and document translation platform",
    version="0.1.0",
    lifespan=lifespan,
)

# The last middleware added is the outermost. CORS and the security headers must
# wrap the rate limiter, or browsers cannot read its 429 responses.
app.add_middleware(
    BodySizeLimitMiddleware,
    # 1 MB of headroom for the multipart envelope; the upload route checks the
    # file itself against the exact limit.
    max_bytes=(settings.max_upload_size_mb + 1) * 1024 * 1024,
)
app.add_middleware(RateLimitMiddleware, requests_per_minute=settings.rate_limit_per_minute)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(projects.router)
app.include_router(documents.router)
app.include_router(segments.router)
app.include_router(glossary.router)
app.include_router(progress.router)
app.include_router(dashboard.router)


@app.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=getattr(app.state, "version", "0.1.0"))


@app.get("/ready", status_code=status.HTTP_200_OK)
async def ready() -> dict[str, str]:
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        # Log the cause, never return it: this route is public and driver errors
        # carry the host, database and user.
        logger.exception("Readiness check failed: database")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )

    try:
        client = get_valkey_client()
        client.ping()
    except Exception:
        logger.exception("Readiness check failed: Valkey")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Valkey unavailable",
        )

    return {"status": "ready"}
