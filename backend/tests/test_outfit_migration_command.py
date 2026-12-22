"""The migration command's output, exit codes and finished-run marker."""

import asyncio
import json
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.cli import migrate_outfits
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import OutfitMigrationRun
from app.models.preference import UserPreference
from app.services.outfit_migration import STEPS, Step, run_migration, runner
from app.services.outfit_migration.check_state import Found, Phase
from app.services.outfit_migration.checks import MigrationCheckError
from app.services.outfit_migration.report import stored_report
from tests.conftest import TEST_DATABASE_URL
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    seed_user,
    step,
    table_contents,
)
from tests.test_outfit_migration_suggestions import NOW, Wardrobe

MARK = "PRIVATE-TEXT"
TO_4_5B = STEPS[:7]


async def _command(monkeypatch, capsys, steps, *arguments, echo=False):
    """Call main() as the shell would, and return its exit code, stdout and stderr."""
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool, echo=echo)
    monkeypatch.setattr(migrate_outfits, "engine", engine)
    monkeypatch.setattr(migrate_outfits, "STEPS", steps)
    monkeypatch.setattr(sys, "argv", ["migrate_outfits", *arguments])
    capsys.readouterr()
    code = await asyncio.to_thread(migrate_outfits.main)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


async def _marked_wardrobe(db_session) -> None:
    """Two rows that merge, each value that loses carrying the mark."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    relative = await seed_user(db_session)
    shirt = await wardrobe.item()
    for number in (1, 2):
        row = await wardrobe.row(f"row{number}", [shirt], name=f"{MARK}-name-{number}")
        db_session.add(
            FamilyOutfitRating(
                outfit_id=row.id,
                user_id=relative.id,
                rating=number,
                comment=f"{MARK}-comment-{number}",
            )
        )
    await db_session.commit()


async def _markers(db_session) -> list[OutfitMigrationRun]:
    return list(await db_session.scalars(select(OutfitMigrationRun)))


async def _nothing(_context):
    pass


async def test_a_database_error_prints_no_row_values(async_engine, db_session, monkeypatch, capsys):
    user = await seed_user(db_session)
    db_session.add(UserPreference(user_id=user.id))
    await db_session.commit()
    before = await table_contents(async_engine)

    async def clash(context):
        context.session.add(UserPreference(user_id=user.id, wash_intervals={MARK: 1}))
        await context.session.flush()

    code, out, err = await _command(monkeypatch, capsys, (step(clash),), "--apply", echo=True)

    assert (code, out) == (1, "")
    assert MARK not in err
    assert "IntegrityError" in err and "23505" in err and "user_preferences" in err
    assert "step test" in err and "rolled back" in err
    assert await table_contents(async_engine) == before


async def test_a_finished_run_writes_the_marker_and_a_rerun_changes_nothing(
    async_engine, db_session
):
    await _marked_wardrobe(db_session)
    finished = datetime(2026, 3, 21, tzinfo=UTC)

    await run_migration(async_engine, apply=True, steps=TO_4_5B, now=NOW, clock=lambda: finished)

    [marker] = await _markers(db_session)
    assert (marker.started_at, marker.finished_at) == (NOW, finished)
    assert marker.report["steps_run"] == [one.task for one in TO_4_5B]
    after = await table_contents(async_engine)
    with pytest.raises(Exception, match="already finished"):
        await run_migration(async_engine, apply=True, steps=TO_4_5B)
    assert await table_contents(async_engine) == after


async def test_a_dry_run_leaves_no_marker(db_session, monkeypatch, capsys):
    await _marked_wardrobe(db_session)

    code, out, _err = await _command(monkeypatch, capsys, TO_4_5B)

    assert code == 0
    assert json.loads(out)["mode"] == "dry_run"
    assert await _markers(db_session) == []


async def test_a_run_with_a_missing_step_never_writes_the_marker(db_session, monkeypatch, capsys):
    steps = (step(_nothing), Step("later", "not built"))

    code, out, err = await _command(monkeypatch, capsys, steps)

    assert code == 0 and json.loads(out)["steps_missing"] == ["later"]
    assert "later" in err and "not built" in err
    assert await _markers(db_session) == []

    code, out, err = await _command(monkeypatch, capsys, steps, "--apply")

    assert (code, out) == (3, "")
    assert "later" in err
    assert await _markers(db_session) == []


async def test_marked_texts_are_printed_and_never_stored(db_session, monkeypatch, capsys):
    await _marked_wardrobe(db_session)

    code, out, err = await _command(monkeypatch, capsys, TO_4_5B, "--apply")

    assert code == 0, err
    assert f"{MARK}-name" in out and f"{MARK}-comment" in out
    assert MARK not in err
    [marker] = await _markers(db_session)
    assert MARK not in json.dumps(marker.report)
    assert marker.report["dropped_keys"]["comment"] == 1
    [lost] = marker.report["fields"]["value_lost"]
    assert lost["field"] == "name" and lost["outfit_id"] and "value" not in lost


def test_a_kind_added_later_stores_no_text():
    identifier = str(uuid4())
    report = {
        "schema_version": 1,
        "conflicts": {"new_kind": [{"outfit_id": identifier, "new_key": MARK}]},
        "new_section": {"anything": MARK},
    }

    stored = stored_report(report)

    assert stored["conflicts"] == {"new_kind": [{"outfit_id": identifier}]}
    assert MARK not in json.dumps(stored)
    assert stored["dropped_keys"] == {"new_key": 1, "new_section": 1}


async def test_a_value_json_cannot_hold_fails_before_the_commit(async_engine, db_session):
    user = await seed_user(db_session)
    await db_session.commit()
    before = await table_contents(async_engine)

    async def unprintable(context):
        context.session.add(UserPreference(user_id=user.id))
        context.counts["bad"] = object()

    with pytest.raises(TypeError):
        await run_migration(async_engine, apply=True, steps=(step(unprintable),))

    assert await table_contents(async_engine) == before


async def test_a_failed_check_exits_1_and_names_the_check(
    async_engine, db_session, monkeypatch, capsys
):
    await _marked_wardrobe(db_session)
    before = await table_contents(async_engine)

    async def break_both_halves(context):
        await context.session.execute(Outfit.__table__.update().values(identity_key="wrong"))
        await context.session.execute(Outfit.__table__.update().values(never_at=NOW))

    steps = (*STEPS[:5], step(break_both_halves), *STEPS[5:7])
    code, out, err = await _command(monkeypatch, capsys, steps, "--apply")

    assert (code, out) == (1, "")
    assert "step 4.5a, 4.5b" in err and "rolled back" in err
    assert "grouping (" in err and "values (" in err
    assert MARK not in err
    assert await table_contents(async_engine) == before


async def test_only_the_first_50_ids_are_listed(monkeypatch, capsys):
    rows = [f"outfits/{number:03}" for number in range(60)]

    async def fail(_context):
        raise MigrationCheckError({"grouping": rows})

    code, _out, err = await _command(monkeypatch, capsys, (step(fail),))

    assert code == 1
    assert "grouping (60)" in err and "outfits/049" in err and "outfits/050" not in err


async def test_another_error_prints_only_its_class(monkeypatch, capsys):
    async def fail(_context):
        raise ValueError(MARK)

    code, out, err = await _command(monkeypatch, capsys, (step(fail),), "--apply")

    assert (code, out) == (1, "")
    assert "ValueError" in err and MARK not in err


async def test_sql_echo_stays_off_stdout(monkeypatch, capsys):
    code, out, _err = await _command(monkeypatch, capsys, (step(_nothing),), echo=True)

    assert code == 0
    assert json.loads(out)["mode"] == "dry_run"


@pytest.mark.parametrize("argument", ["--app", "--appl"])
async def test_an_abbreviated_flag_is_refused(db_session, monkeypatch, capsys, argument):
    with pytest.raises(SystemExit) as exit_info:
        await _command(monkeypatch, capsys, (step(_nothing),), argument)

    assert exit_info.value.code == 2
    assert await db_session.scalar(select(func.count()).select_from(OutfitMigrationRun)) == 0


def _check(name, run):
    return Step(name, "check", phase=Phase.before_delete, checks={name: run})


async def test_a_failed_check_stops_the_run_before_the_next_step(monkeypatch, capsys):
    ran = []

    async def later(_context):
        ran.append("later")

    def failing(_state):
        return Found(1, {"outfits/first"})

    def broken(_state):
        raise KeyError(MARK)

    steps = (_check("first", failing), _check("second", broken), step(later))
    code, _out, err = await _command(monkeypatch, capsys, steps)

    assert (code, ran) == (1, [])
    assert "first (1): outfits/first" in err
    assert "could not run: KeyError" in err and MARK not in err


async def test_a_failed_phase_stops_before_the_next_step(monkeypatch, capsys):
    ran = []

    async def delete(_context):
        ran.append("delete")

    def failing(_state):
        return Found(1, {"outfits/first"})

    steps = (_check("first", failing), step(delete))
    code, _out, err = await _command(monkeypatch, capsys, steps)

    assert (code, ran) == (1, [])
    assert "step first" in err


async def test_a_database_error_in_a_later_check_names_its_state(db_session, monkeypatch, capsys):
    user = await seed_user(db_session)
    db_session.add(UserPreference(user_id=user.id))
    await db_session.commit()

    async def clash(context):
        context.session.add(UserPreference(user_id=user.id, wash_intervals={MARK: 1}))
        await context.session.flush()

    def failing(_state):
        return Found(1, {"outfits/first"})

    async def run_checks(session, snapshot, root, phase, checks, report):
        if "second" in checks:
            await session.execute(
                insert(UserPreference).values(user_id=user.id, wash_intervals={MARK: 1})
            )
        return await real_checks(session, snapshot, root, phase, checks, report)

    real_checks = runner.run_checks
    monkeypatch.setattr(runner, "run_checks", run_checks)

    code, _out, err = await _command(
        monkeypatch, capsys, (_check("first", failing), _check("second", failing))
    )

    assert code == 1
    assert "first (1): outfits/first" in err
    assert "IntegrityError" in err and "23505" in err and "user_preferences" in err
    assert MARK not in err


async def test_a_failed_partial_dry_run_names_the_missing_steps(monkeypatch, capsys):
    async def fail(_context):
        raise ValueError(MARK)

    code, out, err = await _command(monkeypatch, capsys, (step(fail), Step("later", "not built")))

    assert (code, out) == (1, "")
    assert "steps not built: later" in err and MARK not in err
