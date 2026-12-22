"""The runner and command of the one-outfit data migration."""

import asyncio
import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.cli import migrate_outfits
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitIdMap, OutfitMigrationRun, OutfitWear
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview, PreviewFeedback, PreviewPhoto
from app.models.user import User
from app.services.outfit_migration import MigrationRefusedError, Step, run_migration
from tests.conftest import migration_environment
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
    step,
    table_contents,
    write_file,
)


async def test_a_dry_run_stops_at_the_first_step_not_built(async_engine):
    ran = []

    async def built(_context):
        ran.append("built")

    async def unreachable(_context):
        raise AssertionError("ran past a missing step")

    steps = (Step("first", "built", built), Step("second", "not built"), step(unreachable))

    report = await run_migration(async_engine, steps=steps)

    assert ran == ["built"]
    assert report["schema_version"] == 1
    assert report["mode"] == "dry_run"
    assert report["checks"] == ["deferred_constraints"]
    assert report["steps_run"] == ["first"]
    assert report["steps_missing"] == ["second"]
    assert json.loads(json.dumps(report)) == report


@pytest.mark.parametrize("apply", [False, True], ids=["dry_run", "apply"])
async def test_only_an_applied_run_keeps_a_steps_writes(async_engine, db_session, apply):
    user = await seed_user(db_session)
    await db_session.commit()
    before = await table_contents(async_engine)

    async def write(context):
        context.session.add(UserPreference(user_id=user.id))

    report = await run_migration(async_engine, apply=apply, steps=(step(write),))

    assert (await table_contents(async_engine) != before) is apply
    assert report["mode"] == ("apply" if apply else "dry_run")


async def test_a_failing_step_rolls_back_the_earlier_ones(async_engine, db_session):
    user = await seed_user(db_session)
    await db_session.commit()
    before = await table_contents(async_engine)

    async def write(context):
        context.session.add(UserPreference(user_id=user.id))

    async def fail(_context):
        raise ValueError("injected")

    with pytest.raises(ValueError, match="injected"):
        await run_migration(async_engine, apply=True, steps=(step(write), step(fail)))

    assert await table_contents(async_engine) == before


async def test_apply_refuses_and_names_every_missing_step(async_engine):
    with pytest.raises(MigrationRefusedError) as refusal:
        await run_migration(async_engine, apply=True)

    for missing in ("4.6 (delete", "4.6 check"):
        assert missing in str(refusal.value)
    assert "4.5a" not in str(refusal.value)
    assert "4.5b" not in str(refusal.value)
    assert "4.1" not in str(refusal.value)
    assert "4.2a" not in str(refusal.value)
    assert "4.2b" not in str(refusal.value)
    assert "4.4" not in str(refusal.value)


async def test_a_step_runs_under_a_lock_timeout(async_engine):
    seen = []

    async def look(context):
        seen.append(await context.session.scalar(text("SHOW lock_timeout")))

    await run_migration(async_engine, apply=True, steps=(step(look),))

    assert seen == ["10s"]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (
            lambda user: OutfitMigrationRun(started_at=CREATED, finished_at=CREATED, report={}),
            "already finished",
        ),
        (
            lambda user: OutfitIdMap(old_outfit_id=uuid4(), new_outfit_id=uuid4(), user_id=user.id),
            "outfit_id_map is not empty",
        ),
    ],
    ids=["finished_run", "mapped"],
)
@pytest.mark.parametrize("apply", [False, True], ids=["dry_run", "apply"])
async def test_a_run_is_refused_after_an_earlier_one(async_engine, db_session, apply, row, message):
    user = await seed_user(db_session)
    db_session.add(row(user))
    await db_session.commit()

    with pytest.raises(MigrationRefusedError, match=message):
        await run_migration(async_engine, apply=apply, steps=())


@pytest.mark.parametrize("apply", [False, True], ids=["dry_run", "apply"])
async def test_a_broken_deferred_reference_fails_the_run(async_engine, db_session, apply):
    user = await seed_user(db_session)
    await db_session.commit()

    async def break_reference(context):
        context.session.add(OutfitWear(outfit_id=uuid4(), user_id=user.id, local_date=date.min))

    with pytest.raises(IntegrityError, match="fk_outfit_wears_outfit_id"):
        await run_migration(async_engine, apply=apply, steps=(step(break_reference),))


@pytest.mark.parametrize("ending", ["commit", "rollback"])
async def test_a_step_cannot_end_the_transaction(async_engine, db_session, ending):
    user = await seed_user(db_session)
    await db_session.commit()
    before = await table_contents(async_engine)

    async def end_early(context):
        context.session.add(UserPreference(user_id=user.id))
        await context.session.flush()
        await getattr(context.session, ending)()

    with pytest.raises(RuntimeError, match="must not"):
        await run_migration(async_engine, apply=True, steps=(step(end_early),))

    assert await table_contents(async_engine) == before


@pytest.mark.parametrize(
    "model", [Outfit, OutfitPreview, PreviewFeedback, PreviewPhoto, User], ids=lambda m: m.__name__
)
async def test_a_step_cannot_delete_through_the_orm(async_engine, db_session, storage_root, model):
    user = await seed_user(db_session)
    selfie = write_file(Path(storage_root), f"{user.id}/selfie.jpg")
    paths = {"front": f"{user.id}/selfie.jpg"}
    outfit = await seed_outfit(db_session, user, selfie_paths=paths)
    records = {
        Outfit: outfit,
        User: user,
        OutfitPreview: OutfitPreview(outfit_id=outfit.id, user_id=user.id, paths=paths),
        PreviewPhoto: PreviewPhoto(user_id=user.id, paths=paths),
        PreviewFeedback: PreviewFeedback(
            user_id=user.id, outfit_id=outfit.id, kind="comment", note="kept", paths=paths
        ),
    }
    db_session.add_all(records.values())
    await db_session.commit()
    before = await table_contents(async_engine)
    identity = inspect(records[model]).identity

    async def delete(context):
        await context.session.delete(await context.session.get(model, identity))

    with pytest.raises(RuntimeError, match="must not delete"):
        await run_migration(async_engine, apply=True, steps=(step(delete),))

    assert await table_contents(async_engine) == before
    assert selfie.is_file()


def test_the_command_refuses_to_apply_before_opening_a_session(monkeypatch, capsys):
    engine = Mock(dispose=AsyncMock())
    monkeypatch.setattr(migrate_outfits, "engine", engine)
    monkeypatch.setattr(sys, "argv", ["migrate_outfits", "--apply"])

    assert migrate_outfits.main() == 1

    assert "4.6" in capsys.readouterr().err
    assert engine.connect.call_count == 0


@pytest.mark.parametrize("arguments", [["--steps", "4.1"], ["--step=4.1"]])
def test_the_command_takes_no_step_list(monkeypatch, arguments):
    monkeypatch.setattr(sys, "argv", ["migrate_outfits", *arguments])

    with pytest.raises(SystemExit) as exit_info:
        migrate_outfits.main()

    assert exit_info.value.code == 2


async def test_the_command_is_a_dry_run_by_default(db_session):
    user = await seed_user(db_session)
    await seed_outfit(db_session, user)
    await db_session.commit()

    completed = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.cli.migrate_outfits"],
        env=migration_environment(),
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["mode"] == "dry_run"
    assert await db_session.scalar(select(func.count()).select_from(OutfitIdMap)) == 0
