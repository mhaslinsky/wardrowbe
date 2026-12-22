"""The revision that makes an outfit's identity key required and unique per user."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import delete, text

from app import models
from tests.migration_helpers import alembic, insert_at_revision, migration_downgrade

PREVIOUS = "ac1075000001"
INDEX = "uq_outfits_user_identity_key"
NOTE = "PRIVATE-TEXT"


@pytest_asyncio.fixture
async def two_users(db_session):
    users = [models.User(email=f"{uuid4()}@example.com", display_name="Keys") for _ in range(2)]
    db_session.add_all(users)
    await db_session.commit()
    ids = [user.id for user in users]
    yield ids
    await db_session.rollback()
    await db_session.execute(delete(models.User).where(models.User.id.in_(ids)))
    await db_session.commit()


async def _outfit(db_session, user_id, key):
    outfit = models.Outfit(
        id=uuid4(), user_id=user_id, occasion="casual", identity_key=key, name=NOTE, notes=NOTE
    )
    await insert_at_revision(db_session, outfit)
    return outfit.id


async def _schema(db_session) -> tuple[str, bool, str]:
    nullable = await db_session.scalar(
        text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name = 'outfits' AND column_name = 'identity_key'"
        )
    )
    indexed = await db_session.scalar(
        text("SELECT count(*) FROM pg_indexes WHERE indexname = :name"), {"name": INDEX}
    )
    version = await db_session.scalar(text("SELECT version_num FROM alembic_version"))
    await db_session.commit()
    return nullable, bool(indexed), version


async def _empty(db_session, user_ids):
    """A refused upgrade must be able to run again when the test ends."""
    await db_session.rollback()
    await db_session.execute(delete(models.Outfit).where(models.Outfit.user_id.in_(user_ids)))
    await db_session.commit()


async def test_upgrade_accepts_unique_keys_and_downgrade_undoes_it(db_session, two_users):
    first, second = two_users
    async with migration_downgrade(db_session, PREVIOUS):
        assert await _schema(db_session) == ("YES", False, PREVIOUS)
        # Two users may hold the same key.
        for user_id, key in ((first, "a"), (first, "b"), (second, "a")):
            await _outfit(db_session, user_id, key)
        await db_session.commit()

        alembic("upgrade", "head")

        nullable, indexed, version = await _schema(db_session)
        assert (nullable, indexed) == ("NO", True) and version != PREVIOUS
        alembic("downgrade", PREVIOUS)
        assert await _schema(db_session) == ("YES", False, PREVIOUS)


@pytest.mark.parametrize(
    ("keys", "counts"),
    [
        ((None, "a"), "1 with no key, 0 sharing one"),
        (("a", "a", "b"), "0 with no key, 2 sharing one"),
    ],
    ids=["missing", "duplicate"],
)
async def test_upgrade_refuses_and_changes_nothing(db_session, two_users, keys, counts):
    first, _second = two_users
    async with migration_downgrade(db_session, PREVIOUS):
        try:
            ids = [await _outfit(db_session, first, key) for key in keys]
            await db_session.commit()

            with pytest.raises(RuntimeError) as failure:
                alembic("upgrade", "head")

            message = str(failure.value)
            assert counts in message
            assert str(ids[0]) in message and NOTE not in message
            assert await _schema(db_session) == ("YES", False, PREVIOUS)
        finally:
            await _empty(db_session, two_users)


async def test_a_refusal_lists_at_most_20_ids(db_session, two_users):
    first, _second = two_users
    async with migration_downgrade(db_session, PREVIOUS):
        try:
            ids = [await _outfit(db_session, first, None) for _ in range(25)]
            await db_session.commit()

            with pytest.raises(RuntimeError) as failure:
                alembic("upgrade", "head")

            message = str(failure.value).rsplit("RuntimeError:", 1)[-1]
            assert "25 with no key" in message
            assert sum(str(one) in message for one in ids) == 20
        finally:
            await _empty(db_session, two_users)
