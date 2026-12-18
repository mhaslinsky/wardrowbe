import os
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.database import engine as app_engine
from app.utils import rate_limit
from tests.conftest import (
    TEST_DATABASE_URL,
    clear_rate_limits,
    migration_environment,
    worker_database_url,
    worker_rate_limit_prefix,
)

BASE_URL = "postgresql+asyncpg://test:p%40ss@localhost:5432/wardrobe?ssl=require"


def test_worker_database_names_are_distinct_and_idempotent():
    names = set()
    for index in range(32):
        worker = f"gw{index}"
        result = worker_database_url(BASE_URL, worker)
        result_url = make_url(result)
        assert result_url == make_url(BASE_URL).set(database=f"wardrobe_{worker}")
        assert worker_database_url(result, worker) == result
        assert worker_database_url(worker_database_url(BASE_URL, "gw31"), worker) == result
        names.add(result_url.database)
    assert len(names) == 32


def test_serial_database_url_is_unchanged():
    assert worker_database_url(BASE_URL, None) == BASE_URL


@pytest.mark.parametrize("worker", ["", "gw1suffix", "gw-1", "gw1\n"])
def test_invalid_worker_id_is_rejected(worker):
    with pytest.raises(ValueError, match="must be gw followed by digits"):
        worker_database_url(BASE_URL, worker)


def test_dbname_query_override_is_rejected():
    with pytest.raises(ValueError, match="dbname query parameter"):
        worker_database_url(f"{BASE_URL}&dbname=other", "gw0")


def test_worker_name_respects_postgres_byte_limit():
    exact_limit = make_url(BASE_URL).set(database="é" * 29 + "x")
    assert len(make_url(worker_database_url(str(exact_limit), "gw0")).database.encode()) == 63
    over_limit = make_url(BASE_URL).set(database="é" * 30)
    with pytest.raises(ValueError, match="63-byte limit"):
        worker_database_url(str(over_limit), "gw0")


async def test_database_matches_test_and_migration_urls(async_engine):
    expected = make_url(TEST_DATABASE_URL).database
    async with async_engine.connect() as connection:
        assert await connection.scalar(text("SELECT current_database()")) == expected
        assert await connection.scalar(text("SELECT count(*) FROM alembic_version")) == 1
    assert make_url(os.environ["TEST_DATABASE_URL"]).database == expected
    assert make_url(migration_environment()["DATABASE_URL"]).database == expected
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if worker is not None:
        assert expected.endswith(f"_{worker}")
        assert make_url(os.environ["DATABASE_URL"]).database == expected
        assert app_engine.url.database == expected


async def test_clearing_one_worker_leaves_other_counters_intact(monkeypatch):
    run_uid = uuid4().hex
    logical_key = f"rate_limit:parallel-probe:{run_uid}"
    prefixes = [worker_rate_limit_prefix(worker, run_uid) for worker in ("gw0", "gw1", "gw10")]
    prefixes.append("")
    async with Redis.from_url(get_settings().redis_url) as redis:
        keys = []
        try:
            for prefix in prefixes:
                monkeypatch.setattr(rate_limit, "key_prefix", prefix)
                keys.append(rate_limit.build_key(logical_key))
                await rate_limit.check_rate_limit(logical_key, 10, 60)
            monkeypatch.setattr(rate_limit, "key_prefix", prefixes[1])
            await clear_rate_limits(redis)
            assert await redis.mget(keys) == [b"1", None, b"1", b"1"]
        finally:
            if keys:
                await redis.delete(*keys)
