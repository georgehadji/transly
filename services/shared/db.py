"""Database connection and session management.

Shared kernel: both services/api and services/worker read/write the same
Postgres schema, so Base and the engines live here rather than under
services/api. This does not give the worker a network boundary onto the
API's data - that would be a larger, separately justified change - it just
removes the directionality where the worker imported services.api's
internals directly.
"""

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from services.shared.config import settings

Base = declarative_base()

# Async engine for FastAPI
engine = create_async_engine(
    settings.database_url,
    echo=settings.log_level == "DEBUG",
    future=True,
    pool_size=10,
    max_overflow=20,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

# Sync engine for Celery workers
sync_engine = create_engine(
    settings.database_sync_url,
    echo=settings.log_level == "DEBUG",
    future=True,
    pool_size=5,
    max_overflow=10,
)

SyncSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=sync_engine,
)


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
