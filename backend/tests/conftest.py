"""Backend fixtures. Each worker resets its database lazily on first async_engine use."""

# ruff: noqa: E402

import asyncio
import logging
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

from sqlalchemy.engine import make_url


def worker_database_url(database_url: str, worker: str | None) -> str:
    url = make_url(database_url)
    if "dbname" in url.query:
        raise ValueError(
            "TEST_DATABASE_URL must use a database path instead of a dbname query parameter"
        )
    if worker is None:
        return database_url
    if not re.fullmatch(r"gw[0-9]+", worker):
        raise ValueError("PYTEST_XDIST_WORKER must be gw followed by digits")
    if not url.database:
        raise ValueError("TEST_DATABASE_URL must include a database name")
    base_name = re.sub(r"_gw[0-9]+$", "", url.database)
    database_name = f"{base_name}_{worker}"
    if len(database_name.encode("utf-8")) > 63:
        raise ValueError("Worker database name exceeds PostgreSQL's 63-byte limit")
    return url.set(database=database_name).render_as_string(hide_password=False)


def worker_rate_limit_prefix(worker: str, run_uid: str) -> str:
    return f"xdist:{quote(run_uid, safe='')}:{worker}:"


_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
TEST_DATABASE_URL = worker_database_url(os.environ["TEST_DATABASE_URL"], _WORKER)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
if _WORKER is not None:
    os.environ["TEST_DATABASE_URL"] = TEST_DATABASE_URL

# Set test environment — clear OIDC vars so auth tests run with a known state
os.environ["DEBUG"] = "true"
os.environ["SECRET_KEY"] = "change-me-in-production"
os.environ.pop("OIDC_ISSUER_URL", None)
os.environ.pop("OIDC_CLIENT_ID", None)
os.environ.pop("OIDC_CLIENT_SECRET", None)
os.environ.pop("FAL_KEY", None)

from collections.abc import AsyncGenerator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from httpx import URL, ASGITransport, AsyncClient, Request, Response
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app import database
from app.api.auth import create_access_token
from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models import User, UserIdentity, UserPreference
from app.services.weather_service import WeatherService
from app.utils import rate_limit
from tests import outfit_keys
from tests.identity_helpers import add_users_with_identities
from tests.migration_helpers import (
    checked_out,
    dispose_clean_engine,
    dispose_migrated_pools,
    loaded_app_engine,
)

# Imports before conftest can populate the settings cache.
get_settings().fal_key = None
if _WORKER is not None:
    rate_limit.key_prefix = worker_rate_limit_prefix(
        _WORKER, os.environ.get("PYTEST_XDIST_TESTRUNUID", "")
    )

# Test database URL from environment — set in docker-compose.dev.yml, never falls back to DATABASE_URL.
_TEST_DB_URL = make_url(TEST_DATABASE_URL)
_TEST_DB_NAME = _TEST_DB_URL.database
_ADMIN_DSN = _TEST_DB_URL.set(drivername="postgresql", database="postgres").render_as_string(
    hide_password=False
)
_TEST_DSN = _TEST_DB_URL.set(drivername="postgresql").render_as_string(hide_password=False)
_RESOURCE_CLEANUP_TIMEOUT = 5

WINDOWS_SKIP_REASON = "Requires Linux filesystem or OS behavior"

_shared_engine: AsyncEngine | None = None


def pytest_configure(config):
    options = ("asyncio_default_fixture_loop_scope", "asyncio_default_test_loop_scope")
    try:
        scopes = tuple(config.getini(option) for option in options)
    except ValueError as error:
        raise pytest.UsageError("Backend tests require pytest-asyncio >= 1.5.0") from error
    if config.inipath != Path(__file__).resolve().parents[1] / "pytest.ini" or scopes != (
        "session",
        "session",
    ):
        raise pytest.UsageError(
            "Use backend/pytest.ini with both asyncio loop scopes set to session"
        )
    config.addinivalue_line("markers", f"windows_skip: {WINDOWS_SKIP_REASON}")


def pytest_collection_modifyitems(items):
    if os.name == "nt":
        skip = pytest.mark.skip(reason=WINDOWS_SKIP_REASON)
        for item in items:
            if item.get_closest_marker("windows_skip"):
                item.add_marker(skip)


async def _reset_worker_database(conn: asyncpg.Connection, quoted_name: str) -> None:
    if conn.get_server_version().major < 13:
        raise RuntimeError("Parallel tests require PostgreSQL 13 or newer")
    can_reset = await conn.fetchval(
        """
        SELECT (rolcreatedb OR rolsuper) AND (
            rolsuper OR NOT EXISTS (
                SELECT FROM pg_database
                WHERE datname = $1 AND NOT pg_has_role(datdba, 'USAGE')
            )
        )
        FROM pg_roles WHERE rolname = current_user
        """,
        _TEST_DB_NAME,
    )
    if not can_reset:
        raise RuntimeError("Parallel tests require CREATEDB and ownership of the worker database")
    await conn.execute(f"DROP DATABASE IF EXISTS {quoted_name} WITH (FORCE)")
    await conn.execute(f"CREATE DATABASE {quoted_name}")


def migration_environment() -> dict[str, str]:
    return {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}


@pytest_asyncio.fixture(scope="session")
async def _ensure_test_db():
    conn = await asyncpg.connect(_ADMIN_DSN)
    try:
        quoted = await conn.fetchval("SELECT quote_ident($1)", _TEST_DB_NAME)
        if _WORKER is not None:
            await _reset_worker_database(conn, quoted)
        elif not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", _TEST_DB_NAME):
            await conn.execute(f"CREATE DATABASE {quoted}")
    finally:
        await conn.close()

    try:
        subprocess.run(
            ["python", "-m", "alembic", "upgrade", "head"],
            env=migration_environment(),
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as failure:
        if _WORKER is None:
            raise
        stderr = failure.stderr.decode(errors="replace")
        stderr = re.sub(r"(?:postgres(?:ql)?)[^\s'\"<>]*://[^\s'\"<>]+", "[database URL]", stderr)
        if _TEST_DB_URL.password:
            stderr = stderr.replace(_TEST_DB_URL.password, "[password]")
        raise RuntimeError(
            f"Alembic upgrade failed (exit {failure.returncode}):\n{stderr}"
        ) from None

    try:
        yield
    finally:
        if _WORKER is not None:
            conn = await asyncpg.connect(_ADMIN_DSN)
            try:
                await conn.execute(f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)")
            finally:
                await conn.close()


@pytest_asyncio.fixture
async def before_cutover(async_engine):
    """The schema and rows as they are when the data migration runs: no key required."""
    async with async_engine.begin() as connection:
        await connection.execute(text("SET LOCAL lock_timeout = '10s'"))
        await connection.execute(text("DROP INDEX uq_outfits_user_identity_key"))
        await connection.execute(
            text("ALTER TABLE outfits ALTER COLUMN identity_key DROP NOT NULL")
        )
    try:
        with outfit_keys.suspended():
            yield
    finally:
        async with async_engine.begin() as connection:
            await connection.execute(text("SET LOCAL lock_timeout = '10s'"))
            # Keyless and duplicate rows cannot stay once the rule is back.
            await connection.execute(text("TRUNCATE outfits CASCADE"))
            await connection.execute(
                text("ALTER TABLE outfits ALTER COLUMN identity_key SET NOT NULL")
            )
            await connection.execute(
                text(
                    "CREATE UNIQUE INDEX uq_outfits_user_identity_key "
                    "ON outfits (user_id, identity_key)"
                )
            )


@pytest.fixture(scope="session", autouse=True)
def storage_root(tmp_path_factory) -> str:
    # Each session gets its own folder, so file snapshots never see another run's files.
    root = str(tmp_path_factory.mktemp("storage"))
    os.environ["STORAGE_PATH"] = root
    get_settings().storage_path = root
    return root


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def async_engine(_ensure_test_db):
    global _shared_engine
    _shared_engine = create_async_engine(TEST_DATABASE_URL, pool_size=4, max_overflow=1)
    try:
        yield _shared_engine
    finally:
        try:
            await dispose_clean_engine(_shared_engine)
        finally:
            _shared_engine = None
            app_engine = loaded_app_engine()
            if app_engine is not None:
                await dispose_clean_engine(app_engine)


@pytest_asyncio.fixture(scope="function")
async def db_session(session_maker) -> AsyncGenerator[AsyncSession, None]:
    async with session_maker() as session:
        yield session


@pytest.fixture
def session_maker(async_engine):
    return async_sessionmaker(
        async_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )


@pytest_asyncio.fixture
async def export_engine(_ensure_test_db):
    engine = create_async_engine(
        TEST_DATABASE_URL,
        echo=get_settings().database_echo,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )
    try:
        yield engine
    finally:
        await dispose_clean_engine(engine)


@pytest.fixture
def export_session_maker(export_engine):
    return async_sessionmaker(export_engine, expire_on_commit=False, autoflush=False)


@pytest.fixture(autouse=True)
def _route_app_sessions(request, monkeypatch):
    if "async_engine" in request.fixturenames:
        maker = request.getfixturevalue("session_maker")
        monkeypatch.setattr(database, "async_session_maker", maker)


def pending_tasks() -> set[asyncio.Task]:
    current = asyncio.current_task()
    return {task for task in asyncio.all_tasks() if task is not current and not task.done()}


async def reclaim_database_connections(dsn: str) -> list[int]:
    connection = await asyncpg.connect(dsn, timeout=_RESOURCE_CLEANUP_TIMEOUT)
    try:
        async with asyncio.timeout(_RESOURCE_CLEANUP_TIMEOUT):
            activity = """
                FROM pg_stat_activity
                WHERE datname = current_database() AND pid <> pg_backend_pid()
            """
            idle = [
                record["pid"]
                for record in await connection.fetch(
                    "SELECT pid " + activity + " AND state LIKE 'idle in transaction%'"
                )
            ]
            await connection.fetch("SELECT pg_terminate_backend(pid) " + activity)
            while await connection.fetchval("SELECT EXISTS (SELECT 1 " + activity + ")"):
                await asyncio.sleep(0)
            return idle
    finally:
        await connection.close(timeout=_RESOURCE_CLEANUP_TIMEOUT)


async def check_test_resources(
    node_id: str, initial_tasks: set[asyncio.Task], *engines: AsyncEngine, dsn: str | None = None
) -> None:
    for _ in range(3):
        await asyncio.sleep(0)
    leaked_tasks = pending_tasks() - initial_tasks
    checkouts = sum(checked_out(engine) for engine in engines)
    if not checkouts and not leaked_tasks:
        return

    names = sorted(task.get_name() for task in leaked_tasks)
    details = f"{node_id} leaked resources (checked out: {checkouts}, tasks: {names})"
    for task in leaked_tasks:
        task.cancel()
    if leaked_tasks:
        done, _ = await asyncio.wait(leaked_tasks, timeout=_RESOURCE_CLEANUP_TIMEOUT)
        await asyncio.gather(*done, return_exceptions=True)

    idle = []
    try:
        if checkouts:
            if dsn is not None:
                try:
                    idle = await reclaim_database_connections(dsn)
                except asyncpg.InvalidCatalogNameError:
                    pass
            for engine in engines:
                await engine.dispose()
    except (TimeoutError, OSError, asyncpg.PostgresError) as error:
        pytest.exit(f"{details}; database cleanup failed: {error}")

    remaining = pending_tasks() - initial_tasks
    if remaining:
        pytest.exit(
            f"{details}; tasks still running: {sorted(task.get_name() for task in remaining)}"
        )
    raise AssertionError(f"{details}; idle-in-transaction backends: {idle}")


@pytest_asyncio.fixture(autouse=True)
async def _check_test_resources(request):
    initial_tasks = pending_tasks()
    try:
        yield
    finally:
        engines = tuple(engine for engine in (_shared_engine, loaded_app_engine()) if engine)
        await check_test_resources(request.node.nodeid, initial_tasks, *engines, dsn=_TEST_DSN)
        await dispose_migrated_pools(_shared_engine)


@pytest_asyncio.fixture(scope="function")
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _disable_ai_recording(monkeypatch):
    from app.services import ai_telemetry_service

    monkeypatch.setattr(get_settings(), "fal_key", None)
    monkeypatch.setattr(ai_telemetry_service, "_enqueue", lambda record: None)


# configure_logging is a once-per-process startup call, so a test that runs worker startup or the
# API lifespan would otherwise leave its handler and level on "app" for every later test.
@pytest.fixture(autouse=True)
def preview_note_queue(monkeypatch):
    pool = AsyncMock()
    monkeypatch.setattr(
        "app.services.preview_learning_service.create_pool", AsyncMock(return_value=pool)
    )
    return pool


@pytest.fixture(autouse=True)
def _restore_app_logger():
    logger = logging.getLogger("app")
    saved_level, saved_handlers = logger.level, list(logger.handlers)
    yield
    logger.setLevel(saved_level)
    logger.handlers = saved_handlers


async def clear_rate_limits(redis: Redis) -> None:
    async for key in redis.scan_iter(match=rate_limit.build_key("rate_limit:*")):
        await redis.delete(key)


@pytest_asyncio.fixture(autouse=True)
async def _clear_rate_limits():
    settings = get_settings()
    if _WORKER is not None:
        async with Redis.from_url(settings.redis_url) as redis:
            await clear_rate_limits(redis)
            try:
                yield
            finally:
                await clear_rate_limits(redis)
        return
    try:
        async with Redis.from_url(settings.redis_url) as redis:
            keys = await redis.keys("rate_limit:*")
            if keys:
                await redis.delete(*keys)
    except Exception:
        pass
    yield


@pytest_asyncio.fixture
async def test_user_identity(db_session: AsyncSession) -> UserIdentity:
    unique_id = uuid4()
    user = User(
        id=unique_id,
        external_id=f"test-user-{unique_id}",
        email=f"test-{unique_id}@example.com",
        display_name="Test User",
        timezone="UTC",
        is_active=True,
        onboarding_completed=False,
        email_verified=True,
    )
    (identity,) = await add_users_with_identities(db_session, user)
    await db_session.commit()
    await db_session.refresh(user)
    return identity


@pytest_asyncio.fixture
async def test_user(db_session: AsyncSession, test_user_identity: UserIdentity) -> User:
    return await db_session.get(User, test_user_identity.user_id)


@pytest_asyncio.fixture
async def test_user_with_preferences(db_session: AsyncSession, test_user: User) -> User:
    preferences = UserPreference(
        user_id=test_user.id,
        color_favorites=["black", "navy", "white"],
        color_avoid=["orange"],
    )
    db_session.add(preferences)
    await db_session.commit()
    await db_session.refresh(test_user)
    return test_user


@pytest.fixture
def auth_headers(test_user: User, test_user_identity: UserIdentity) -> dict[str, str]:
    token = create_access_token(test_user.id, test_user_identity.id)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sample_item_data() -> dict[str, Any]:
    return {
        "type": "shirt",
        "subtype": "casual",
        "name": "Blue Oxford Shirt",
        "brand": "Uniqlo",
        "colors": ["blue", "white"],
        "primary_color": "blue",
        "favorite": False,
    }


@pytest.fixture
def sample_tags() -> dict[str, Any]:
    return {
        "type": "shirt",
        "subtype": "oxford",
        "primary_color": "blue",
        "colors": ["blue", "white"],
        "pattern": "solid",
        "material": "cotton",
        "style": ["casual", "smart-casual"],
        "formality": "smart-casual",
        "season": ["spring", "fall", "all-season"],
        "confidence": 0.85,
    }


@pytest.fixture
def openmeteo_http(monkeypatch):
    original_get = AsyncClient.get
    provider_host = URL(get_settings().openmeteo_url).host
    state = SimpleNamespace(payload=None, requests=[])

    async def get(client, url, **kwargs):
        target = URL(url)
        if target.host == provider_host and target.path.endswith("/forecast"):
            assert state.payload is not None, (
                "Set the Open-Meteo response before requesting weather"
            )
            params = dict(kwargs["params"])
            state.requests.append(params)
            payload = state.payload(params) if callable(state.payload) else state.payload
            return Response(200, json=payload, request=Request("GET", url))
        return await original_get(client, url, **kwargs)

    monkeypatch.setattr(AsyncClient, "get", get)
    return state


@pytest.fixture
def weather_cache(monkeypatch):
    state = SimpleNamespace(read=AsyncMock(return_value=None), write=AsyncMock())
    monkeypatch.setattr(WeatherService, "_cache_get", state.read)
    monkeypatch.setattr(WeatherService, "_cache_set", state.write)
    return state
