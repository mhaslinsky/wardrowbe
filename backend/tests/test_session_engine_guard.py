import asyncio
from contextlib import AsyncExitStack, aclosing
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def session_fixture_loop():
    return asyncio.get_running_loop()


@pytest_asyncio.fixture
async def function_fixture_loop():
    return asyncio.get_running_loop()


async def test_session_and_function_fixtures_share_test_loop(
    session_fixture_loop, function_fixture_loop
):
    assert asyncio.get_running_loop() is session_fixture_loop
    assert function_fixture_loop is session_fixture_loop


async def test_app_and_fixture_sessions_use_separate_connections(db_session):
    from app.database import get_db

    backend_pid = text("SELECT pg_backend_pid()")
    async with aclosing(get_db()) as sessions:
        app_session = await anext(sessions)
        assert app_session.bind is db_session.bind
        assert await app_session.scalar(backend_pid) != await db_session.scalar(backend_pid)


@pytest_asyncio.fixture
async def guard_control_database():
    from tests.conftest import _ADMIN_DSN, TEST_DATABASE_URL

    name = f"war205_guard_{uuid4().hex}"
    admin = await asyncpg.connect(_ADMIN_DSN)
    try:
        await admin.execute(f"CREATE DATABASE {name}")
        url = make_url(TEST_DATABASE_URL).set(database=name)
        engine = create_async_engine(url)
        try:
            yield engine, url.set(drivername="postgresql").render_as_string(hide_password=False)
        finally:
            try:
                await engine.dispose()
            finally:
                await admin.execute(f"DROP DATABASE {name}")
    finally:
        await admin.close()


@pytest.mark.parametrize("via_session", [False, True], ids=["connection", "session"])
async def test_guard_reclaims_checked_out_connection(guard_control_database, via_session):
    from tests.conftest import check_test_resources, pending_tasks

    engine, dsn = guard_control_database
    async with AsyncExitStack() as stack:
        if via_session:
            session = await stack.enter_async_context(async_sessionmaker(engine)())
            connection = await session.connection()
        else:
            connection = await stack.enter_async_context(engine.connect())
        pid = await connection.scalar(text("SELECT pg_backend_pid()"))
        try:
            with pytest.raises(AssertionError, match=rf"control.*checked out: 1.*\[{pid}\]"):
                await check_test_resources("control", pending_tasks(), engine, dsn=dsn)
        finally:
            await connection.invalidate()

    async with engine.connect() as connection:
        assert not await connection.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                "AND pid = :pid AND state LIKE 'idle in transaction%')"
            ),
            {"pid": pid},
        )
        assert await connection.scalar(text("SELECT 1")) == 1
    await check_test_resources("after reclaim", pending_tasks(), engine, dsn=dsn)


async def test_guard_cancels_and_awaits_blocked_task(monkeypatch):
    from tests import conftest

    async def missing_database(_dsn):
        raise asyncpg.InvalidCatalogNameError("Test database does not exist")

    monkeypatch.setattr(conftest, "reclaim_database_connections", missing_database)

    started = asyncio.Event()
    finalized = asyncio.Event()

    async def stall():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            finalized.set()

    initial_tasks = conftest.pending_tasks()
    task = asyncio.create_task(stall(), name="guard-control-task")
    try:
        await started.wait()
        with pytest.raises(AssertionError, match="control.*checked out: 0.*guard-control-task"):
            await conftest.check_test_resources("control", initial_tasks, dsn="missing")
        assert task.cancelled()
        assert finalized.is_set()
        await conftest.check_test_resources("after reclaim", initial_tasks)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
