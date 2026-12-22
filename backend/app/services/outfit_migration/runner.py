"""Runs the steps in one transaction that only an applied run commits."""

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import takewhile
from pathlib import Path

from sqlalchemy import event, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import Session, object_session

from app.config import get_settings
from app.models.outfit import Outfit
from app.models.outfit_record import (
    OutfitIdMap,
    OutfitMigrationRun,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview, PreviewFeedback, PreviewPhoto
from app.models.user import User
from app.services.outfit_migration import (
    delete,
    deleted_rows,
    fields,
    group_and_map,
    repoint,
    suggestions,
    wears,
)
from app.services.outfit_migration.check_state import Phase
from app.services.outfit_migration.checks import (
    CONTENT_CHECKS,
    DELETE_CHECKS,
    STRUCTURE_CHECKS,
    Checks,
    MigrationCheckError,
    run_checks,
)
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.report import build_report, stored_report
from app.services.outfit_migration.rows import (
    KeepUpdatedAtUnsupportedError,
    require_keep_updated_at,
)
from app.services.outfit_migration.snapshot import take_snapshot


@dataclass(frozen=True)
class Step:
    task: str
    name: str
    run: Callable[[MigrationContext], Awaitable[None]] | None = None
    # The runner runs checks itself, so that no step ever holds the snapshot.
    phase: Phase | None = None
    checks: Checks | None = None

    @property
    def built(self) -> bool:
        return self.run is not None or self.checks is not None


STEPS = (
    Step("4.1", "group outfits and write the ID map", group_and_map.run),
    Step("4.2a", "move suggestions", suggestions.run),
    Step("4.2b", "move wears and photos", wears.run),
    Step("4.3", "move rating, display fields, notes, never and saved", fields.run),
    Step("4.4", "re-point references", repoint.run),
    Step("4.5a", "check structure", phase=Phase.before_delete, checks=STRUCTURE_CHECKS),
    Step("4.5b", "check content", phase=Phase.before_delete, checks=CONTENT_CHECKS),
    Step("4.6", "delete merged outfits", delete.run),
    Step(
        "4.6 check",
        "check after the delete",
        phase=Phase.after_delete,
        checks={**STRUCTURE_CHECKS, **CONTENT_CHECKS, **DELETE_CHECKS},
    ),
)


class MigrationRefusedError(Exception):
    pass


class _StepSession(Session):
    """The runner owns the transaction, so a step may only flush."""

    def commit(self):
        raise RuntimeError("A migration step must not commit")

    def rollback(self):
        raise RuntimeError("A migration step must not roll back")


# Deleting these through the ORM removes their files once a session commits.
def _refuse_orm_delete(_mapper, _connection, record):
    if isinstance(object_session(record), _StepSession):
        raise RuntimeError(f"A migration step must not delete a {type(record).__name__} in the ORM")


for _model in (Outfit, OutfitPreview, PreviewFeedback, PreviewPhoto, User):
    event.listen(_model, "before_delete", _refuse_orm_delete)


@dataclass
class _Progress:
    """Where a run is, so that a failure can say so."""

    phase: str = "preflight"


async def run_migration(
    engine: AsyncEngine,
    *,
    apply: bool = False,
    steps: Sequence[Step] = STEPS,
    storage_root: Path | None = None,
    now: datetime | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Run the steps and return the report; without apply, every change is rolled back.

    An error carries the step or phase it came from as `migration_phase`.
    """
    missing = [f"{step.task} ({step.name})" for step in steps if not step.built]
    if apply and missing:
        raise MigrationRefusedError(f"Cannot apply, steps not built: {', '.join(missing)}")

    progress = _Progress()
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            async with AsyncSession(
                bind=connection, sync_session_class=_StepSession, autoflush=False
            ) as session:
                await _preflight(session)
                context = MigrationContext(
                    session=session,
                    storage_root=Path(storage_root or get_settings().storage_path),
                    now=now or datetime.now(UTC),
                )
                report = await _run_steps(context, steps, apply, progress)
                # A value JSON cannot hold must fail here, not after the commit.
                json.dumps(report)
                if not missing:
                    progress.phase = "marker"
                    await session.execute(
                        insert(OutfitMigrationRun).values(
                            started_at=context.now,
                            finished_at=clock(),
                            report=stored_report(report),
                        )
                    )
            if apply:
                progress.phase = "commit"
                await transaction.commit()
            else:
                await transaction.rollback()
    except Exception as error:
        error.migration_phase = progress.phase
        raise
    return report


async def _run_steps(
    context: MigrationContext, steps: Sequence[Step], apply: bool, progress: _Progress
) -> dict:
    session = context.session
    ready = list(takewhile(lambda step: step.built, steps))

    def report_after(count: int) -> dict:
        return build_report(
            context,
            mode="apply" if apply else "dry_run",
            steps_run=[step.task for step in ready[:count]],
            steps_missing=[step.task for step in steps if not step.built],
        )

    if any(step.run is delete.run for step in ready):
        progress.phase = "snapshot"
        context.original_rows = await deleted_rows.read(session)

    snapshot = None
    if any(step.checks for step in ready):
        progress.phase = "snapshot"
        snapshot = await take_snapshot(session, context.storage_root)

    looked_at = {}
    # Checks that failed wait for the rest of their phase, so one error lists them all.
    failures, failed_tasks, failed_phase = {}, [], None

    def check_error(interrupted: str | None = None) -> MigrationCheckError:
        progress.phase = f"step {', '.join(failed_tasks)}"
        return MigrationCheckError(failures, interrupted)

    for index, step in enumerate(ready):
        if failures and step.phase != failed_phase:
            raise check_error()
        progress.phase = f"step {step.task}"
        try:
            if step.checks:
                looked_at[step.task] = await run_checks(
                    session,
                    snapshot,
                    context.storage_root,
                    step.phase,
                    step.checks,
                    report_after(index),
                )
                context.checks.append(f"invariants_{step.task}")
            else:
                await step.run(context)
            await session.flush()
        except MigrationCheckError as error:
            if not step.checks:
                raise
            failures.update(error.failures)
            failed_tasks.append(step.task)
            failed_phase = step.phase
        except Exception as error:
            if failures:
                raise check_error(type(error).__name__) from error
            raise
    if failures:
        raise check_error()

    # Deferred foreign keys are otherwise checked only by a commit, which a dry run lacks.
    progress.phase = "deferred constraints"
    await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    context.checks.append("deferred_constraints")
    report = report_after(len(ready))
    if looked_at:
        report["invariant_rows"] = looked_at
    return report


async def _preflight(session: AsyncSession) -> None:
    await session.execute(text("SET LOCAL lock_timeout = '10s'"))
    try:
        await require_keep_updated_at(session)
    except KeepUpdatedAtUnsupportedError as error:
        raise MigrationRefusedError(str(error)) from error
    if await session.scalar(select(func.count()).select_from(OutfitMigrationRun)):
        raise MigrationRefusedError(
            "The migration already finished: outfit_migration_runs has a row"
        )
    if await session.scalar(select(func.count()).select_from(OutfitIdMap)):
        raise MigrationRefusedError("outfit_id_map is not empty, so outfits were already mapped")
    for model in (OutfitSuggestion, OutfitWear, OutfitPhoto):
        if count := await session.scalar(select(func.count()).select_from(model)):
            raise MigrationRefusedError(f"{model.__tablename__} is not empty: {count} rows")
