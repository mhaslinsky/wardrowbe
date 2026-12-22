"""Which old rows a person made or saved, for step 4.3."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.models.outfit import OutfitSource, OutfitStatus
from app.models.outfit_record import InspirationImport
from app.models.selfie_confirm import SelfieConfirm
from app.services.outfit_migration.classify import OldOutfit, Pieces
from app.services.outfit_migration.context import MigrationContext


async def hand_made(
    context: MigrationContext, outfits: dict[UUID, OldOutfit], pieces: dict[UUID, Pieces]
) -> set[UUID]:
    """Templates and unlinked dated manual rows. Doubtful ones count, and are reported."""
    logged = set(await context.session.scalars(select(SelfieConfirm.outfit_id)))
    made = set()
    for outfit in outfits.values():
        held = pieces.get(outfit.id, Pieces())
        # A considering preview can be saved undated, which would otherwise read as a template.
        if held.on_shelf or held.bought_after:
            continue
        dated = outfit.scheduled_for is not None
        manual = outfit.source == OutfitSource.manual
        unlinked = outfit.replaces_outfit_id is None and outfit.cloned_from_outfit_id is None
        reason = None
        if outfit.id in logged:
            reason = "selfie_log"
        elif manual and dated and unlinked:
            # A delete clears the link, so a copy can look like this too.
            reason = "no_parent_link"
        if reason:
            context.field_findings["hand_made_uncertain"].append(
                {"user_id": str(outfit.user_id), "outfit_id": str(outfit.id), "reason": reason}
            )
        if reason or (manual and not dated):
            made.add(outfit.id)
    return made


async def saved_times(
    context: MigrationContext,
    outfits: dict[UUID, OldOutfit],
    survivors: dict[UUID, UUID],
    made: set[UUID],
) -> dict[UUID, datetime]:
    """The earliest save of each survivor that has one."""
    saves = [(survivors[one], outfits[one].created_at) for one in made]
    saves.extend(
        (survivors[outfit.id], outfit.responded_at or outfit.created_at)
        for outfit in outfits.values()
        if outfit.status == OutfitStatus.accepted and outfit.worn_at is None
    )
    imports = await context.session.execute(
        select(InspirationImport.outfit_id, InspirationImport.created_at).where(
            InspirationImport.outfit_id.is_not(None)
        )
    )
    saves.extend(imports.tuples().all())
    earliest = {}
    for survivor, saved_at in saves:
        earliest[survivor] = min(saved_at, earliest.get(survivor, saved_at))
    return earliest
