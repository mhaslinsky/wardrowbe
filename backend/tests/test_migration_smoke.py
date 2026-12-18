from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import text

from tests.migration_helpers import alembic_with_pool_reset


async def test_migration_round_trip_at_head(async_engine):
    migrations = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "migrations"))
    head = migrations.get_revision("head")
    version = text("SELECT version_num FROM alembic_version")

    async with async_engine.connect() as connection:
        assert (await connection.execute(version)).scalar_one() == head.revision

    try:
        await alembic_with_pool_reset(async_engine, "downgrade", "-1")
        async with async_engine.connect() as connection:
            assert (await connection.execute(version)).scalar_one() == head.down_revision
    finally:
        await alembic_with_pool_reset(async_engine, "upgrade", "head")

    async with async_engine.connect() as connection:
        assert (await connection.execute(version)).scalar_one() == head.revision
