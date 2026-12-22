"""Seeding and whole-database reads shared by the outfit migration tests."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.user import User
from app.services.outfit_migration import Step
from tests.identity_helpers import add_users_with_identities

CREATED = datetime(2026, 1, 1, tzinfo=UTC)


@pytest_asyncio.fixture(autouse=True)
async def empty_database(before_cutover, db_session):
    # The migration reads every user, and a committed run blocks the next one.
    statement = text("TRUNCATE users, outfit_id_map, outfit_migration_runs CASCADE")
    await db_session.execute(statement)
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(statement)
    await db_session.commit()


async def seed_user(db_session) -> User:
    name = uuid4().hex
    user = User(external_id=name, email=f"{name}@example.com", display_name="Migrating")
    await add_users_with_identities(db_session, user)
    return user


async def seed_outfit(db_session, user, items=(), *, day=0, **fields) -> Outfit:
    fields.setdefault("id", uuid4())
    fields.setdefault("source", OutfitSource.manual)
    fields.setdefault("occasion", "casual")
    outfit = Outfit(
        user_id=user.id,
        created_at=CREATED + timedelta(days=day),
        items=[
            OutfitItem(item_id=item.id, position=position) for position, item in enumerate(items)
        ],
        **fields,
    )
    db_session.add(outfit)
    await db_session.flush()
    return outfit


def write_file(root: Path, path: str, content: bytes = b"photo") -> Path:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def step(run) -> Step:
    return Step("test", "test step", run)


async def table_contents(async_engine) -> dict[str, list[str]]:
    """Every row of every table, read on a connection of its own."""
    async with async_engine.connect() as connection:
        names = await connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        )
        return {
            name: list(
                await connection.scalars(
                    text(f'SELECT to_jsonb(entry)::text FROM "{name}" AS entry ORDER BY 1')
                )
            )
            for name in names.all()
        }
