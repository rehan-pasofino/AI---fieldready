"""Test fixtures.

Unit tests need only ENCRYPTION_KEY. Integration tests (marked `integration`)
need a local PostgreSQL server; they create and drop a dedicated
`fieldready_test` database so the dev database is never touched.
"""

import os
from collections.abc import AsyncGenerator

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Deterministic test settings, set before app.core.config is ever imported.
# (env vars take precedence over the project .env in pydantic-settings)
os.environ.setdefault("ENCRYPTION_KEY", Fernet.generate_key().decode())
os.environ["JWT_SECRET"] = "test-jwt-secret-0123456789abcdef0123456789abcdef"
os.environ["DEV_MODE"] = "true"
os.environ["DEV_AUTH_ENABLED"] = "false"
os.environ["MEETING_INGEST_DELAY_SECONDS"] = "0"  # never sleep in the suite

TEST_DB_NAME = "fieldready_test"
PG_URL = os.environ.get("TEST_PG_URL", "postgresql+asyncpg://localhost:5432")


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _rate_limits_off():
    """Disable per-IP rate limiting for the suite (every ASGI test shares one
    client IP, so real limits would make tests order-dependent). The dedicated
    rate-limit tests re-enable it explicitly."""
    from app.core.ratelimit import limiter

    limiter.enabled = False
    yield
    limiter.enabled = False


@pytest.fixture(scope="session")
async def test_engine():
    """Create a throwaway test database with the full schema, drop it afterwards."""
    from app.db.base import Base

    admin_engine = create_async_engine(f"{PG_URL}/postgres", isolation_level="AUTOCOMMIT")
    async with admin_engine.connect() as conn:
        from sqlalchemy import text

        await conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME}"))
        await conn.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    await admin_engine.dispose()

    engine = create_async_engine(f"{PG_URL}/{TEST_DB_NAME}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()
    admin_engine = create_async_engine(f"{PG_URL}/postgres", isolation_level="AUTOCOMMIT")
    async with admin_engine.connect() as conn:
        from sqlalchemy import text

        await conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME}"))
    await admin_engine.dispose()


@pytest.fixture
async def db_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    """Per-test session inside an outer transaction that is always rolled back.

    `join_transaction_mode="create_savepoint"` means even endpoint `commit()`s
    only release a savepoint, so the outer rollback fully isolates each test.
    """
    async with test_engine.connect() as conn:
        await conn.begin()
        session = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()
            await conn.rollback()
