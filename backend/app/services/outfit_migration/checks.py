"""Step 4.5: compare the migrated database with the snapshot, and refuse any mismatch.

Nothing here comes from a step or the classifier, so a fault in one cannot repeat itself here.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.outfit_migration import (
    check_content,
    check_deleted,
    check_records,
    check_references,
)
from app.services.outfit_migration.check_losses import reported_losses
from app.services.outfit_migration.check_state import Found, Phase, State, read_state
from app.services.outfit_migration.snapshot import Snapshot

Checks = Mapping[str, Callable[[State], Found]]

STRUCTURE_CHECKS: Checks = {
    "references": check_references.references,
    "suggestion_links": check_references.suggestion_links,
    "grouping": check_records.grouping,
    "wears": check_records.wears,
    "history": check_records.history,
    "laundry": check_records.laundry,
    "suggestions": check_records.suggestions,
}

CONTENT_CHECKS: Checks = {
    "text": check_content.text,
    "photos": check_content.photos,
    "files": check_content.files,
    "values": check_content.values,
    "reported_losses": reported_losses,
}


# Only true once nothing more will be removed.
DELETE_CHECKS: Checks = {"deleted_rows": check_deleted.deleted_rows}


class MigrationCheckError(RuntimeError):
    """Names each failed check and its rows, and never a stored text or path."""

    def __init__(self, failures: dict[str, list[str]], interrupted: str | None = None):
        self.failures = failures
        # The class of an error that stopped a later half from running.
        self.interrupted = interrupted
        listed = "; ".join(
            f"{name} ({len(rows)}): {', '.join(rows)}" for name, rows in failures.items()
        )
        super().__init__(f"Migration checks failed: {listed}")


async def run_checks(
    session: AsyncSession,
    snapshot: Snapshot,
    storage_root: Path,
    phase: Phase,
    checks: Checks,
    report: dict,
) -> dict[str, int]:
    """Run every check and return how many rows each looked at."""
    await session.flush()
    state = await read_state(session, snapshot, storage_root, phase, report)
    found = {name: check(state) for name, check in checks.items()}
    failures = {name: sorted(one.failed) for name, one in found.items() if one.failed}
    if failures:
        raise MigrationCheckError(failures)
    return {name: one.looked_at for name, one in found.items()}
