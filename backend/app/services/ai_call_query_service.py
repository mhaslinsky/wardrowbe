from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_call import AICall
from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion, OutfitWear
from app.models.preview import PreviewFeedback
from app.schemas.ai_call import AICallPage, AICallRead, CallFeedback


def linked_call_id(metadata: dict | None) -> UUID | None:
    """Read a correlation ID without requiring its recorded row to exist."""
    try:
        return UUID(str((metadata or {}).get("_ai_call_id")))
    except (ValueError, TypeError, AttributeError):
        return None


def parse_cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    """Parse an API or export cursor into a UTC timestamp and call ID."""
    if not cursor:
        return None
    timestamp, identifier = cursor.split(",", 1)
    try:
        created_at = datetime.fromisoformat(timestamp)
        if created_at.utcoffset() is None:
            raise ValueError("Cursor requires timezone")
        return created_at.astimezone(UTC), UUID(identifier)
    except OverflowError as error:
        raise ValueError("Cursor timestamp out of range") from error


class AICallQueryService:
    """Read calls with current feedback, scoped to the call owner's records."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, user_id: UUID, call_id: UUID) -> AICallRead | None:
        """Return an owner's call or None, including for a dropped recording."""
        call = await self.db.scalar(
            select(AICall).where(AICall.id == call_id, AICall.user_id == user_id)
        )
        return (await self._enrich([call], user_id))[0] if call else None

    async def page(
        self, user_id: UUID | None, limit: int = 100, cursor: tuple[datetime, UUID] | None = None
    ) -> AICallPage:
        """Page in creation order; None selects the server-only all-user export."""
        query = select(AICall)
        if user_id is not None:
            query = query.where(AICall.user_id == user_id)
        if cursor:
            query = query.where(tuple_(AICall.created_at, AICall.id) > cursor)
        rows = list(
            await self.db.scalars(query.order_by(AICall.created_at, AICall.id).limit(limit + 1))
        )
        next_cursor = (
            f"{rows[limit - 1].created_at.isoformat()},{rows[limit - 1].id}"
            if len(rows) > limit
            else None
        )
        return AICallPage(items=await self._enrich(rows[:limit], user_id), next_cursor=next_cursor)

    async def _enrich(self, calls: list[AICall], author_id: UUID | None) -> list[AICallRead]:
        results = {call.id: AICallRead.model_validate(call) for call in calls}
        if not results:
            return []
        suggestions = (
            select(OutfitSuggestion, Outfit.rating, Outfit.notes, Outfit.updated_at)
            .select_from(AICall)
            .join(
                OutfitSuggestion,
                and_(
                    OutfitSuggestion.ai_call_id == AICall.id,
                    OutfitSuggestion.user_id == AICall.user_id,
                ),
            )
            .join(
                Outfit,
                and_(Outfit.id == OutfitSuggestion.outfit_id, Outfit.user_id == AICall.user_id),
            )
            .where(AICall.id.in_(results))
        )
        latest_wear_id = (
            select(OutfitWear.id)
            .where(
                OutfitSuggestion.status == "worn",
                OutfitWear.suggestion_id == OutfitSuggestion.id,
                OutfitWear.user_id == OutfitSuggestion.user_id,
            )
            .order_by(OutfitWear.local_date.desc(), OutfitWear.id.desc())
            .limit(1)
            .correlate(OutfitSuggestion)
            .scalar_subquery()
        )
        outcomes = suggestions.add_columns(OutfitWear).outerjoin(
            OutfitWear, OutfitWear.id == latest_wear_id
        )
        responded = {"worn": True, "not_today": False}
        for suggestion, rating, notes, noted_at, wear in await self.db.execute(outcomes):
            accepted = responded.get(suggestion.status)
            actually_worn = False if suggestion.status == "swapped" else accepted
            comment = wear.note if wear else suggestion.dismiss_comment
            commented_at = wear.updated_at if wear else suggestion.updated_at
            if not comment and not suggestion.dismiss_comment and notes:
                comment, commented_at = notes, noted_at
            if actually_worn is None and rating is None and wear is None and comment is None:
                continue
            results[suggestion.ai_call_id].feedback.append(
                CallFeedback(
                    id=suggestion.id,
                    kind="outfit",
                    user_id=suggestion.user_id,
                    outfit_id=suggestion.outfit_id,
                    created_at=suggestion.created_at,
                    data={
                        "accepted": accepted,
                        "rating": rating,
                        "comfort_rating": wear.comfort_rating if wear else None,
                        "style_rating": wear.style_rating if wear else None,
                        "comment": comment,
                        "comment_updated_at": commented_at if comment else None,
                        "worn_at": wear.local_date if wear else None,
                        "worn_with_modifications": wear.worn_with_modifications if wear else False,
                        "modification_notes": wear.modification_notes if wear else None,
                        "actually_worn": actually_worn,
                    },
                )
            )
        links = (
            suggestions.with_only_columns(AICall.id.label("call_id"), Outfit.id.label("outfit_id"))
            .distinct()
            .subquery()
        )
        family_ratings = select(links.c.call_id, FamilyOutfitRating).join(
            FamilyOutfitRating, FamilyOutfitRating.outfit_id == links.c.outfit_id
        )
        if author_id is not None:
            family_ratings = family_ratings.where(FamilyOutfitRating.user_id == author_id)
        for call_id, feedback in await self.db.execute(family_ratings):
            results[call_id].feedback.append(
                CallFeedback(
                    id=feedback.id,
                    kind="family_rating",
                    user_id=feedback.user_id,
                    outfit_id=feedback.outfit_id,
                    created_at=feedback.created_at,
                    data={
                        "rating": feedback.rating,
                        "comment": feedback.comment,
                        "updated_at": feedback.updated_at,
                    },
                )
            )
        query = (
            select(PreviewFeedback)
            .join(
                AICall,
                and_(
                    PreviewFeedback.ai_call_id == AICall.id,
                    PreviewFeedback.user_id == AICall.user_id,
                ),
            )
            .where(AICall.id.in_(results))
        )
        for feedback in await self.db.scalars(query):
            results[feedback.ai_call_id].feedback.append(
                CallFeedback(
                    id=feedback.id,
                    kind="preview_" + feedback.kind,
                    user_id=feedback.user_id,
                    outfit_id=feedback.outfit_id,
                    created_at=feedback.created_at,
                    data={
                        "note": feedback.note,
                        "preview_created_at": feedback.preview_created_at,
                        "comparison_call_id": feedback.comparison_call_id,
                        "real_photo_informed": feedback.kind == "comparison"
                        or feedback.comparison_call_id is not None,
                    },
                )
            )
        # A call keeps the ID it was made for, which may since have merged into another outfit.
        merged_into = (
            select(OutfitIdMap.new_outfit_id)
            .where(
                OutfitIdMap.old_outfit_id == AICall.resource_id,
                OutfitIdMap.user_id == AICall.user_id,
                ~select(Outfit.id)
                .where(Outfit.id == AICall.resource_id)
                .correlate(AICall)
                .exists(),
            )
            .correlate(AICall)
            .scalar_subquery()
        )
        purchase_calls = (
            select(
                AICall.id.label("call_id"),
                ItemPurchase.item_id.label("item_id"),
                func.row_number()
                .over(
                    # Keep the buy-check outcome independent of pairing and preview feedback.
                    partition_by=(ItemPurchase.item_id, AICall.feature == "buy_check"),
                    order_by=(AICall.created_at.desc(), AICall.id.desc()),
                )
                .label("position"),
            )
            .select_from(AICall)
            .join(
                ClothingItem,
                and_(
                    ClothingItem.user_id == AICall.user_id,
                    or_(
                        and_(
                            AICall.feature.in_(("pairing", "buy_check")),
                            AICall.resource_type == "item",
                            AICall.resource_id == ClothingItem.id,
                        ),
                        and_(
                            AICall.feature == "considering_preview",
                            AICall.resource_type == "outfit",
                            select(Outfit.id)
                            .where(
                                Outfit.id == func.coalesce(merged_into, AICall.resource_id),
                                Outfit.user_id == AICall.user_id,
                                Outfit.source_item_id == ClothingItem.id,
                            )
                            .exists(),
                        ),
                    ),
                ),
            )
            .join(ItemPurchase, ItemPurchase.item_id == ClothingItem.id)
            .where(
                AICall.user_id.in_({call.user_id for call in calls}),
                AICall.outcome == "success",
                AICall.created_at < ItemPurchase.updated_at,
            )
            .subquery()
        )
        query = (
            select(purchase_calls.c.call_id, ItemPurchase)
            .select_from(purchase_calls)
            .join(ItemPurchase, ItemPurchase.item_id == purchase_calls.c.item_id)
            .where(purchase_calls.c.position == 1, purchase_calls.c.call_id.in_(results))
        )
        for call_id, purchase in await self.db.execute(query):
            results[call_id].feedback.append(
                CallFeedback(
                    id=purchase.item_id,
                    kind="purchase",
                    user_id=results[call_id].user_id,
                    created_at=purchase.created_at,
                    data={
                        "state": purchase.state,
                        "updated_at": purchase.updated_at,
                        "passed_reason": purchase.passed_reason,
                    },
                )
            )
        return list(results.values())
