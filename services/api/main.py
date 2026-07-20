"""Transly FastAPI application entry point."""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text

from services.api.database import AsyncSessionLocal, engine
from services.api.progress import get_valkey_client
from services.api.routers import dashboard, documents, glossary, projects, segments
from services.api import progress
from services.api.middleware import (
    RateLimitMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
)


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


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

app = FastAPI(
    title="Transly API",
    description="Greek-English book and document translation platform",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security & observability
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(RateLimitMiddleware, requests_per_minute=120)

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
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable: {exc}",
        )

    try:
        client = get_valkey_client()
        client.ping()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Valkey unavailable: {exc}",
        )

    return {"status": "ready"}
