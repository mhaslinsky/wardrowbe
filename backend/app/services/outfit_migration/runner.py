"""Runs the steps in one transaction that only an applied run commits."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import takewhile
from pathlib import Path

from sqlalchemy import event, func, select, text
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
from app.services.outfit_migration import fields, group_and_map, repoint, suggestions, wears
from app.services.outfit_migration.check_state import Phase
from app.services.outfit_migration.checks import (
    CONTENT_CHECKS,
    STRUCTURE_CHECKS,
    Checks,
    run_checks,
)
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.report import build_report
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
    Step("4.6", "delete merged outfits"),
    # Unbuilt until the delete is built. It then runs both halves of 4.5 again.
    Step("4.6 check", "check after the delete", phase=Phase.after_delete),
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


async def run_migration(
    engine: AsyncEngine,
    *,
    apply: bool = False,
    steps: Sequence[Step] = STEPS,
    storage_root: Path | None = None,
    now: datetime | None = None,
) -> dict:
    """Run the steps and return the report; without apply, every change is rolled back."""
    missing = [f"{step.task} ({step.name})" for step in steps if not step.built]
    if apply and missing:
        raise MigrationRefusedError(f"Cannot apply, steps not built: {', '.join(missing)}")
    ready = list(takewhile(lambda step: step.built, steps))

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
            snapshot = None
            if any(step.checks for step in ready):
                snapshot = await take_snapshot(session, context.storage_root)
            looked_at = {}
            for index, step in enumerate(ready):
                if step.checks:
                    so_far = build_report(
                        context,
                        mode="apply" if apply else "dry_run",
                        steps_run=[one.task for one in ready[:index]],
                        steps_missing=[one.task for one in steps if not one.built],
                    )
                    looked_at[step.task] = await run_checks(
                        session, snapshot, context.storage_root, step.phase, step.checks, so_far
                    )
                    context.checks.append(f"invariants_{step.task}")
                else:
                    await step.run(context)
                await session.flush()
            # Deferred foreign keys are otherwise checked only by a commit, which a dry run lacks.
            await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            context.checks.append("deferred_constraints")
            report = build_report(
                context,
                mode="apply" if apply else "dry_run",
                steps_run=[step.task for step in ready],
                steps_missing=[step.task for step in steps if not step.built],
            )
            if looked_at:
                report["invariant_rows"] = looked_at
        if apply:
            await transaction.commit()
        else:
            await transaction.rollback()
    return report


async def _preflight(session: AsyncSession) -> None:
    await session.execute(text("SET LOCAL lock_timeout = '10s'"))
    if await session.scalar(select(func.count()).select_from(OutfitMigrationRun)):
        raise MigrationRefusedError(
            "The migration already finished: outfit_migration_runs has a row"
        )
    if await session.scalar(select(func.count()).select_from(OutfitIdMap)):
        raise MigrationRefusedError("outfit_id_map is not empty, so outfits were already mapped")
    for model in (OutfitSuggestion, OutfitWear, OutfitPhoto):
        if count := await session.scalar(select(func.count()).select_from(model)):
            raise MigrationRefusedError(f"{model.__tablename__} is not empty: {count} rows")
