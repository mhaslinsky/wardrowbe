"""What the steps share. Plain values only, never ORM objects."""

from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.outfit_plan import OutfitPlan

CONFLICT_KINDS = (
    "foreign_items",
    "no_items",
    "missing_file",
    "key_changed",
    "different_ride_along_pieces",
    "malformed_payload",
)


@dataclass
class MigrationContext:
    session: AsyncSession
    storage_root: Path
    # Each outfit's identity_key as it was before this run.
    stored_keys: dict[UUID, str | None] = field(default_factory=dict)
    plans: list[OutfitPlan] = field(default_factory=list)
    conflicts: dict[str, list[dict]] = field(
        default_factory=lambda: {kind: [] for kind in CONFLICT_KINDS}
    )
    merged_key_holders: list[dict] = field(default_factory=list)
    unlinked_imports: list[dict] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    checks: list[str] = field(default_factory=list)
