"""Test harness.

Tests use a separate database named `<your db>_test` on the same server as
DATABASE_URL (apta_test by default). It is created if missing and migrated with
Alembic once per run. Every test runs inside a transaction that is rolled back
afterwards, so tests are isolated and never touch real data.

    cd backend && .venv/bin/pytest            # against the compose db on localhost
    docker compose exec api pytest            # inside the api container
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from app.core.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parent.parent

# Point the whole app at the test database *before* anything creates an engine.
_base_url = make_url(get_settings().database_url)
TEST_URL = _base_url.set(database=f"{_base_url.database}_test")
os.environ["DATABASE_URL"] = TEST_URL.render_as_string(hide_password=False)
get_settings.cache_clear()

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.db.owner import own  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.services import auth  # noqa: E402


async def _ensure_database() -> None:
    admin = _base_url.set(drivername="postgresql").render_as_string(hide_password=False)
    conn = await asyncpg.connect(admin)
    try:
        if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_URL.database):
            await conn.execute(f'CREATE DATABASE "{TEST_URL.database}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_db() -> None:
    asyncio.run(_ensure_database())
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.downgrade(cfg, "base")  # start clean, and exercise the downgrade path
    command.upgrade(cfg, "head")


@pytest.fixture
async def engine(migrated_db: None) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(TEST_URL, poolclass=NullPool)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with engine.connect() as conn:
        outer = await conn.begin()
        # App code calls commit(); with create_savepoint those only release a
        # savepoint, and the outer rollback below discards everything.
        s = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
        # Every test acts as one user (see `user`); the session sees only their rows.
        tester = User(email="zz.tester@example.com", name="ZZ Tester", is_admin=True)
        s.add(tester)
        await s.flush()
        s.info["test_user"] = tester
        own(s, tester.id)
        try:
            yield s
        finally:
            await s.close()
            await outer.rollback()


@pytest.fixture
async def user(session: AsyncSession) -> User:
    """The test user, an admin, who owns `session`. Rolled back with everything else."""
    return session.info["test_user"]



@pytest.fixture
async def client(session: AsyncSession, user: User) -> AsyncIterator[AsyncClient]:
    """The API as `user`, signed in with a real session cookie."""

    async def _override() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = _override
    token = await auth.start_session(session, user, get_settings())
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", cookies={auth.SESSION_COOKIE: token}
        ) as c:
            yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def cv_data() -> dict:
    """The committed example CV (fictional), never the real one."""
    return json.loads((BACKEND_DIR / "data" / "master_cv.example.json").read_text())


@pytest.fixture(autouse=True)
def no_search_file(monkeypatch, tmp_path):
    """Your data/search.json never reaches tests; a test that wants one writes its own."""
    monkeypatch.setenv("INGEST_SEARCH_FILE", str(tmp_path / "no-search.json"))
    get_settings.cache_clear()
    get_settings.apply({}, {})  # nor do settings saved by another test
    yield
    get_settings.apply({}, {})
    get_settings.cache_clear()
