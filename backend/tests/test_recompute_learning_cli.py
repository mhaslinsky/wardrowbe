"""The command that rebuilds every active user's learned scores."""

import os
import subprocess
import sys

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.models.learning import ItemPairScore, UserLearningProfile
from app.models.user import User
from app.services.learning_service import LearningService
from tests.conftest import TEST_DATABASE_URL
from tests.identity_helpers import add_users_with_identities
from tests.learning_records import pair_snapshot, profile_snapshot, seed_items, seed_record


@pytest_asyncio.fixture(autouse=True)
async def _only_this_tests_users(db_session):
    # Committed users outlive their test, and the command reads all of them.
    earlier = list(await db_session.scalars(select(User.id).where(User.is_active.is_(True))))
    await db_session.execute(update(User).values(is_active=False))
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(update(User).where(User.id.in_(earlier)).values(is_active=True))
    await db_session.commit()


@pytest.fixture
def command(monkeypatch, export_session_maker, export_engine):
    from app.cli import recompute_learning

    monkeypatch.setattr(recompute_learning, "async_session_maker", export_session_maker)
    monkeypatch.setattr(recompute_learning, "engine", export_engine)
    return recompute_learning


async def _stale_user(db_session, *, is_active=True):
    """A user with two wears on record and stored scores that say something else."""
    user = User(
        external_id=f"recompute-{os.urandom(8).hex()}",
        email=f"recompute-{os.urandom(8).hex()}@example.com",
        display_name="Recompute",
        is_active=is_active,
    )
    await add_users_with_identities(db_session, user)
    items = await seed_items(db_session, user.id, ("navy", "black"))
    await seed_record(db_session, user.id, list(items.values()), wears=[{"day": 1}, {"day": 2}])
    await LearningService(db_session).recompute_learning_profile(user.id)
    await db_session.execute(
        update(ItemPairScore).where(ItemPairScore.user_id == user.id).values(times_paired=99)
    )
    await db_session.execute(
        update(UserLearningProfile)
        .where(UserLearningProfile.user_id == user.id)
        .values(feedback_count=99)
    )
    await db_session.commit()
    return user.id


async def _stored(db_session, user_id):
    pair = (await pair_snapshot(db_session, user_id))["black+navy"]
    profile = await profile_snapshot(db_session, user_id)
    return pair["paired"], profile["feedback_count"]


REBUILT = (2, 1)
STALE = (99, 99)


def test_the_module_command_fails_when_there_are_no_users(db_session):
    completed = subprocess.run(
        [sys.executable, "-m", "app.cli.recompute_learning"],
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL},
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 1, completed.stderr
    assert "no active users" in completed.stderr


@pytest.mark.asyncio
async def test_every_active_user_with_stale_scores_is_rebuilt(db_session, command, capsys):
    first = await _stale_user(db_session)
    second = await _stale_user(db_session)

    assert await command.recompute_all() == 0

    assert await _stored(db_session, first) == REBUILT
    assert await _stored(db_session, second) == REBUILT
    assert "Rebuilt: 2, failed: 0" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_an_inactive_user_is_left_alone(db_session, command, capsys):
    await _stale_user(db_session)
    inactive = await _stale_user(db_session, is_active=False)

    assert await command.recompute_all() == 0

    assert await _stored(db_session, inactive) == STALE
    assert "Rebuilt: 1, failed: 0" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_one_failed_user_is_reported_and_the_other_is_still_rebuilt(
    db_session, command, monkeypatch, capsys
):
    users = [await _stale_user(db_session), await _stale_user(db_session)]
    failed = []
    original = LearningService._recompute_profile

    async def fail_first(service, user_id):
        # Raises after the pair scores are rewritten, so the rollback is observable.
        if not failed:
            failed.append(user_id)
            raise RuntimeError("broken history")
        return await original(service, user_id)

    monkeypatch.setattr(LearningService, "_recompute_profile", fail_first)

    assert await command.recompute_all() == 1

    (rebuilt,) = [user_id for user_id in users if user_id != failed[0]]
    assert await _stored(db_session, failed[0]) == STALE
    assert await _stored(db_session, rebuilt) == REBUILT
    output = capsys.readouterr()
    assert f"{failed[0]}: RuntimeError: broken history" in output.err
    assert "Rebuilt: 1, failed: 1" in output.out
