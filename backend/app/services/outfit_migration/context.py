"""What the steps share. Plain values only, never ORM objects."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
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

FLAG_KINDS = ("considering_preview", "ambiguous_preview", "undone", "worn_without_date")

WEAR_FINDING_KINDS = (
    "collapsed",
    "rating_dropped",
    "rating_out_of_range",
    "dropped_links",
    "date_differs",
    "history_without_wear",
    "wears_without_history",
    "several_outfits_one_day",
    "photo_on_two_days",
)

FIELD_FINDING_KINDS = (
    "hand_made_uncertain",
    "rating_out_of_range",
    "ratings_differ",
    "family_rating_dropped",
    "value_lost",
    "long_notes",
    "value_without_home",
)


@dataclass
class MigrationContext:
    session: AsyncSession
    storage_root: Path
    # The one instant that decides each user's local date.
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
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
    buckets: dict[str, int] = field(default_factory=dict)
    flags: dict[str, list[dict]] = field(default_factory=lambda: {kind: [] for kind in FLAG_KINDS})
    wear_findings: dict[str, list[dict]] = field(
        default_factory=lambda: {kind: [] for kind in WEAR_FINDING_KINDS}
    )
    field_findings: dict[str, list[dict]] = field(
        default_factory=lambda: {kind: [] for kind in FIELD_FINDING_KINDS}
    )
    moved_references: dict[str, int] = field(default_factory=dict)
    dropped_rows: list[dict] = field(default_factory=list)
    cut_links: list[dict] = field(default_factory=list)
    # Every table as it was before the first step, and what step 4.6 found gone from it.
    original_rows: dict[str, dict] = field(default_factory=dict)
    deleted_rows: dict[str, dict] = field(default_factory=dict)
    # Feedback rows whose comment already moved, so a later step leaves them.
    moved_feedback_ids: list[UUID] = field(default_factory=list)
