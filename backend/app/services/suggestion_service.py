from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemHistory, ItemImage
from app.models.outfit import PAIRING_OCCASION, Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
    ProposedItem,
)
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview, PreviewFeedback, preview_file_paths
from app.models.trip import Trip
from app.models.user import User
from app.schemas.preference import stored_outfit_identity_types
from app.services.ai_call_query_service import linked_call_id
from app.services.outfit_identity import counting_rule, key_keeping_unowned
from app.services.outfit_name_service import headline_name
from app.services.outfit_tries import TRY_KEY, clear_try_mark, lock_user_and_outfit
from app.services.photo_redraw_service import retained_paths
from app.utils.timezone import get_user_today

SuggestionOrigin = Literal["scheduled", "on_demand", "pairing", "external", "inspiration", "manual"]
OPEN_STATUSES = ("suggested", "viewed")


def proposed_ids(suggestion: OutfitSuggestion) -> set[str]:
    return {item["item_id"] for item in suggestion.proposed_items}


class SuggestionNotFoundError(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            404, detail={"error_code": "SUGGESTION_NOT_FOUND", "message": "Suggestion not found"}
        )


class SuggestionClosedError(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            409,
            detail={"error_code": "SUGGESTION_CLOSED", "message": "Suggestion is already answered"},
        )


class OutfitHasWearsError(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            409, detail={"error_code": "OUTFIT_HAS_WEARS", "message": "Undo wears before deleting"}
        )


async def referenced_paths(db: AsyncSession, user_id: UUID) -> set[str]:
    """Every file one of the user's rows still names, in a column or inside its JSON."""
    found: set[str] = set()
    for column in (
        OutfitPhoto.paths,
        Outfit.selfie_paths,
        OutfitPreview.paths,
        PreviewFeedback.paths,
    ):
        for stored in await db.scalars(select(column).where(column.class_.user_id == user_id)):
            found.update(preview_file_paths(stored or {}))
    for column in (Outfit.image_path, InspirationImport.image_path):
        found.update(
            await db.scalars(
                select(column).where(column.class_.user_id == user_id, column.is_not(None))
            )
        )
    for column in (
        Outfit.ai_raw_response,
        Outfit.source_payload,
        OutfitSuggestion.ai_raw_response,
        OutfitSuggestion.proposed_items,
        InspirationImport.payload,
        OutfitIdMap.merged_payload,
    ):
        for stored in await db.scalars(select(column).where(column.class_.user_id == user_id)):
            found.update(_strings(stored))
    for item in await db.scalars(select(ClothingItem).where(ClothingItem.user_id == user_id)):
        found.update(retained_paths(item).values())
    images = await db.execute(
        select(ItemImage.image_path, ItemImage.medium_path, ItemImage.thumbnail_path)
        .join(ClothingItem, ClothingItem.id == ItemImage.item_id)
        .where(ClothingItem.user_id == user_id)
    )
    found.update(path for row in images for path in row if path)
    return found


def _strings(value) -> Iterator[str]:
    """Any string in a JSON value may be a path; one that is not matches no file."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from _strings(inner)


class SuggestionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def effective_status(suggestion: OutfitSuggestion, local_today: date) -> str:
        if suggestion.status in OPEN_STATUSES and suggestion.suggested_for < local_today:
            return "expired"
        return suggestion.status

    async def identity_key(self, user: User, items: list[ProposedItem], outfit_id: UUID) -> str:
        item_ids = [UUID(item["item_id"]) for item in items]
        return await self.identity_key_for_items(user.id, item_ids, outfit_id)

    async def identity_key_for_items(
        self, user_id: UUID, item_ids: list[UUID], outfit_id: UUID
    ) -> str:
        theirs = (ClothingItem.user_id == user_id, ClothingItem.id.in_(item_ids))
        stored_items = await self.db.scalars(select(ClothingItem).where(*theirs))
        identity_types = await self.db.scalar(
            select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
        )
        unowned = await self.db.scalars(select(ClothingItem.id).where(*theirs, ~owned_item()))
        return key_keeping_unowned(
            stored_items,
            counting_rule(stored_outfit_identity_types(identity_types)),
            outfit_id,
            set(unowned),
        )

    async def find_keyed_outfit(self, user_id: UUID, identity_key: str) -> Outfit | None:
        return await self.db.scalar(
            select(Outfit)
            .where(Outfit.user_id == user_id, Outfit.identity_key == identity_key)
            .order_by(Outfit.created_at, Outfit.id)
            .limit(1)
        )

    async def never_outfit(self, user_id: UUID, item_ids: list[UUID]) -> Outfit | None:
        """The outfit marked Never that these counting pieces make, if there is one."""
        key = await self.identity_key_for_items(user_id, item_ids, uuid4())
        return await self.db.scalar(
            select(Outfit)
            .where(
                Outfit.user_id == user_id,
                Outfit.identity_key == key,
                Outfit.never_at.is_not(None),
            )
            .order_by(Outfit.created_at, Outfit.id)
            .limit(1)
        )

    async def record(
        self,
        user: User,
        items: list[ProposedItem],
        origin: SuggestionOrigin,
        suggested_for: date,
        weather: dict | None,
        occasion: str | None,
        reasoning: str | None,
        ai_raw_response: dict | None,
        adopt_outfit: Outfit | None = None,
        *,
        identity_key: str | None = None,
        suggestion_id: UUID | None = None,
        name_from_headline: bool = False,
    ) -> OutfitSuggestion:
        outfit_id = adopt_outfit.id if adopt_outfit is not None else uuid4()
        if outfit_id is None:
            outfit_id = uuid4()
        if identity_key is None:
            identity_key = await self.identity_key(user, items, outfit_id)

        matching_outfit = await self.find_keyed_outfit(user.id, identity_key)
        if matching_outfit is not None and TRY_KEY in (matching_outfit.source_payload or {}):
            await lock_user_and_outfit(self.db, user.id, matching_outfit.id)
        if matching_outfit is not None and not await clear_try_mark(self.db, matching_outfit):
            # The cleanup deleted this try while it was being adopted.
            matching_outfit = None
        matching_outfit_id = matching_outfit.id if matching_outfit is not None else None
        if matching_outfit_id is None:
            if adopt_outfit is not None:
                adopt_outfit.id = outfit_id
                adopt_outfit.identity_key = identity_key
                outfit = adopt_outfit
            else:
                outfit = Outfit(
                    id=outfit_id,
                    user_id=user.id,
                    identity_key=identity_key,
                    occasion=occasion,
                    name=headline_name(ai_raw_response) if name_from_headline else None,
                    items=[
                        OutfitItem(
                            item_id=UUID(item["item_id"]),
                            layer_type=item["layer_type"],
                            position=item["position"],
                        )
                        for item in items
                    ],
                )
            try:
                async with self.db.begin_nested():
                    self.db.add(outfit)
                matching_outfit_id = outfit_id
            except IntegrityError:
                # Another request recorded these pieces first.
                winner = await self.find_keyed_outfit(user.id, identity_key)
                if winner is None:
                    raise
                matching_outfit_id = winner.id

        suggestion = OutfitSuggestion(
            id=suggestion_id,
            user_id=user.id,
            outfit_id=matching_outfit_id,
            origin=origin,
            suggested_for=suggested_for,
            proposed_items=items,
            weather_data=weather,
            occasion=occasion,
            reasoning=reasoning,
            ai_raw_response=ai_raw_response,
            ai_call_id=linked_call_id(ai_raw_response),
        )
        self.db.add(suggestion)
        await self.db.flush()
        return suggestion

    def _open(self, user: User, day: date):
        return select(OutfitSuggestion).where(
            OutfitSuggestion.user_id == user.id,
            OutfitSuggestion.suggested_for == day,
            OutfitSuggestion.status.in_(OPEN_STATUSES),
        )

    async def open_for_day(self, user: User, day: date) -> list[OutfitSuggestion]:
        return list(
            await self.db.scalars(
                self._open(user, day).order_by(
                    (OutfitSuggestion.origin == "scheduled").desc(),
                    OutfitSuggestion.created_at,
                    OutfitSuggestion.id,
                )
            )
        )

    async def listed_for_day(self, user: User, day: date) -> list[OutfitSuggestion]:
        """The day's open cards, plans first and newest first; a planned outfit is listed once."""
        rows = await self.open_for_day(user, day)
        plans: dict[UUID, OutfitSuggestion] = {}
        for row in sorted(rows, key=lambda row: (row.created_at, row.id), reverse=True):
            if row.is_plan:
                plans.setdefault(row.outfit_id, row)
        return [*plans.values(), *(row for row in rows if row.outfit_id not in plans)]

    async def open_plans(
        self, user: User, day: date, also: UUID | None = None
    ) -> list[OutfitSuggestion]:
        """The day's open plans, and `also` in any status, locked oldest first."""
        return list(
            await self.db.scalars(
                select(OutfitSuggestion)
                .where(
                    OutfitSuggestion.user_id == user.id,
                    OutfitSuggestion.suggested_for == day,
                    OutfitSuggestion.is_plan,
                    or_(OutfitSuggestion.status.in_(OPEN_STATUSES), OutfitSuggestion.id == also),
                )
                .order_by(OutfitSuggestion.created_at, OutfitSuggestion.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    async def keep_one_plan(
        self, user: User, day: date, open_before: set[UUID], *preferred: UUID | None
    ) -> None:
        """If an undo reopened a plan, leave one open: a preferred one, else the newest."""
        plans = await self.open_plans(user, day)
        reopened = [row for row in plans if row.id not in open_before]
        if not reopened:
            return
        kept = next(
            (row for wanted in preferred for row in reopened if row.id == wanted), reopened[-1]
        )
        self.mark_skipped([row for row in plans if row is not kept])

    async def plan(self, user: User, outfit: Outfit, day: date) -> OutfitSuggestion:
        """Make the outfit the day's one plan; the caller holds the day's locks and commits."""
        items: list[ProposedItem] = [
            {"item_id": str(link.item_id), "layer_type": link.layer_type, "position": link.position}
            for link in sorted(outfit.items, key=lambda link: link.position)
        ]
        plans = await self.open_plans(user, day)
        pieces = {item["item_id"] for item in items}
        kept = next(
            (
                row
                for row in reversed(plans)
                if row.outfit_id == outfit.id and proposed_ids(row) == pieces
            ),
            None,
        )
        self.mark_skipped([row for row in plans if row is not kept])
        if kept is not None:
            return kept
        suggestion = await self.record(
            user,
            items,
            "manual",
            day,
            None,
            # A row under the pairing occasion does not count as a plan.
            None if outfit.occasion == PAIRING_OCCASION else outfit.occasion,
            None,
            None,
            identity_key=outfit.identity_key,
        )
        await self.db.refresh(suggestion)
        return suggestion

    async def open_for_home_assistant(
        self, user: User, local_today: date
    ) -> list[OutfitSuggestion]:
        return list(
            await self.db.scalars(
                self._open(user, local_today)
                .where(OutfitSuggestion.origin == "scheduled")
                .order_by(OutfitSuggestion.created_at.desc(), OutfitSuggestion.id.desc())
            )
        )

    async def mark_viewed(self, user_id: UUID, ids: list[UUID]) -> None:
        if not ids:
            return
        now = datetime.now(UTC)
        # Waiting here while holding other rows could deadlock, so a taken row is left unstamped.
        free = (
            select(OutfitSuggestion.id)
            .where(
                OutfitSuggestion.user_id == user_id,
                OutfitSuggestion.id.in_(ids),
                OutfitSuggestion.status == "suggested",
            )
            .with_for_update(skip_locked=True)
            .correlate(None)
        )
        updated = await self.db.execute(
            update(OutfitSuggestion)
            .where(OutfitSuggestion.id.in_(free))
            .values(status="viewed", viewed_at=now, updated_at=now)
            .returning(
                OutfitSuggestion.id,
                OutfitSuggestion.status,
                OutfitSuggestion.viewed_at,
                OutfitSuggestion.updated_at,
            )
            .execution_options(synchronize_session=False)
        )
        for suggestion_id, status, viewed_at, updated_at in updated:
            key = self.db.identity_key(OutfitSuggestion, suggestion_id)
            loaded = self.db.identity_map.get(key)
            if loaded is not None:
                set_committed_value(loaded, "status", status)
                set_committed_value(loaded, "viewed_at", viewed_at)
                set_committed_value(loaded, "updated_at", updated_at)

    async def delete_outfit(self, outfit: Outfit) -> None:
        await self.db.scalar(select(Outfit.id).where(Outfit.id == outfit.id).with_for_update())
        if await self.db.scalar(
            select(
                or_(
                    select(OutfitWear.id).where(OutfitWear.outfit_id == outfit.id).exists(),
                    select(ItemHistory.id)
                    .where(
                        ItemHistory.outfit_id == outfit.id,
                        ItemHistory.outfit_wear_id.is_not(None),
                    )
                    .exists(),
                    # Wears logged before outfit_wears existed live only here.
                    select(UserFeedback.id)
                    .where(UserFeedback.outfit_id == outfit.id, UserFeedback.worn_at.is_not(None))
                    .exists(),
                )
            )
        ):
            raise OutfitHasWearsError()
        await self.db.execute(
            delete(OutfitSuggestion).where(OutfitSuggestion.outfit_id == outfit.id)
        )
        from app.services.outfit_photo_service import OutfitPhotoService

        await OutfitPhotoService(self.db).delete_for_outfit(outfit)
        cleanup = self.db.sync_session.info.setdefault("preview_cleanup", {})
        own_images = [outfit.image_path]
        if (outfit.ai_raw_response or {}).get("inspiration"):
            own_images.append(f"inspiration/{outfit.user_id}/{outfit.id}.jpg")
        cleanup.update({path: path for path in own_images if path})
        await self.db.delete(outfit)
        await self.db.flush()
        await self.keep_referenced_files(outfit.user_id)

    async def keep_referenced_files(self, user_id: UUID) -> None:
        """Unqueue files that a remaining row still points at."""
        cleanup = self.db.sync_session.info.get("preview_cleanup")
        if not cleanup:
            return
        for path in await referenced_paths(self.db, user_id):
            cleanup.pop(path, None)

    async def owned(self, user_id: UUID, suggestion_id: UUID) -> OutfitSuggestion:
        suggestion = await self.db.scalar(
            select(OutfitSuggestion)
            .where(OutfitSuggestion.id == suggestion_id, OutfitSuggestion.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if suggestion is None:
            raise SuggestionNotFoundError()
        return suggestion

    async def card(self, user_id: UUID, suggestion_id: UUID):
        """A row's outfit, day, and whether it is a plan, unlocked; None when not theirs."""
        result = await self.db.execute(
            select(
                OutfitSuggestion.outfit_id,
                OutfitSuggestion.suggested_for,
                OutfitSuggestion.is_plan.label("is_plan"),
            ).where(OutfitSuggestion.id == suggestion_id, OutfitSuggestion.user_id == user_id)
        )
        return result.first()

    async def dismiss(
        self, user: User, suggestion_id: UUID, *, never: bool, comment: str | None
    ) -> OutfitSuggestion:
        """Answer "Not today", or "Never" which also bans the outfit; the caller commits."""
        card = await self.card(user.id, suggestion_id)
        planned = not never and card is not None and card.is_plan
        if planned:
            # Oldest first, as the outfit page's answers lock them, and before the pressed row.
            outfit_rows = list(
                await self.db.scalars(
                    self._open(user, card.suggested_for)
                    .where(OutfitSuggestion.outfit_id == card.outfit_id)
                    .order_by(OutfitSuggestion.created_at, OutfitSuggestion.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            )
        suggestion = await self.owned(user.id, suggestion_id)
        expired = suggestion.suggested_for < get_user_today(user)
        if suggestion.status not in OPEN_STATUSES or expired:
            raise SuggestionClosedError()
        now = datetime.now(UTC)
        note = (comment or "").strip()
        self.mark_not_today([suggestion], note, now)
        if never:
            outfit = await self.db.scalar(
                select(Outfit)
                .where(Outfit.id == suggestion.outfit_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            await clear_try_mark(self.db, outfit)
            outfit.never_at = now
            await self.withdraw(user.id, outfit.id, get_user_today(user), suggestion.id)
        elif planned:
            # The plan hid the outfit's other rows, which would otherwise come back as new cards.
            self.mark_skipped([row for row in outfit_rows if row is not suggestion])
        return suggestion

    async def undo_dismiss(self, user: User, suggestion_id: UUID) -> OutfitSuggestion:
        """Reopen a "Not today"; the caller holds the locks and commits.

        The locks are the wear-entry one, and for a plan, its day's too.
        """
        from app.services.recommendation_service import REJECTED_MARK

        card = await self.card(user.id, suggestion_id)
        open_before: set[UUID] = set()
        if card is not None and card.is_plan:
            rows = await self.open_plans(user, card.suggested_for, suggestion_id)
            open_before = {row.id for row in rows if row.id != suggestion_id}
        suggestion = await self.owned(user.id, suggestion_id)
        never_at = await self.db.scalar(
            select(Outfit.never_at).where(Outfit.id == suggestion.outfit_id)
        )
        # Deleting a pairing keeps an answered card as manual, and it must not come back open.
        deleted_pairing = suggestion.origin == "manual" and not suggestion.is_plan
        worn_that_day = await self.db.scalar(
            select(
                select(OutfitWear.id)
                .where(
                    OutfitWear.user_id == user.id,
                    OutfitWear.outfit_id == suggestion.outfit_id,
                    OutfitWear.local_date == suggestion.suggested_for,
                )
                .exists()
            )
        )
        if (
            suggestion.status != "not_today"
            or worn_that_day
            or suggestion.suggested_for < get_user_today(user)
            or never_at is not None
            or deleted_pairing
            # Every proposed piece has been deleted since.
            or not suggestion.proposed_items
        ):
            raise SuggestionClosedError()
        suggestion.status = "viewed" if suggestion.viewed_at else "suggested"
        suggestion.responded_at = None
        suggestion.dismiss_comment = None
        if suggestion.ai_raw_response and REJECTED_MARK in suggestion.ai_raw_response:
            suggestion.ai_raw_response = {
                name: value
                for name, value in suggestion.ai_raw_response.items()
                if name != REJECTED_MARK
            }
        suggestion.updated_at = datetime.now(UTC)
        if suggestion.is_plan:
            await self.db.flush()
            await self.keep_one_plan(user, suggestion.suggested_for, open_before)
        return suggestion

    async def withdraw(
        self, user_id: UUID, outfit_id: UUID, today: date, pressed_id: UUID | None = None
    ) -> None:
        """Close a Never outfit's open options and empty its trip days, from today on.

        The caller holds a lock that keeps a new option off the outfit until it commits.
        """
        from app.services.trip_service import repack

        others = list(
            await self.db.scalars(
                select(OutfitSuggestion)
                .where(
                    OutfitSuggestion.user_id == user_id,
                    OutfitSuggestion.outfit_id == outfit_id,
                    OutfitSuggestion.id.is_distinct_from(pressed_id),
                    OutfitSuggestion.suggested_for >= today,
                    OutfitSuggestion.status.in_(OPEN_STATUSES),
                )
                .order_by(OutfitSuggestion.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        # No response time: it teaches nothing, and undoing a wear does not reopen it.
        self.mark_skipped(others)
        closed = {str(row.id) for row in others} | ({str(pressed_id)} if pressed_id else set())
        trips = await self.db.scalars(
            select(Trip)
            .where(Trip.user_id == user_id, Trip.end_date >= today)
            .order_by(Trip.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        for trip in trips:
            days = []
            for day in trip.days:
                if day.get("date", "") >= today.isoformat() and (
                    day.get("outfit_id") == str(outfit_id) or day.get("suggestion_id") in closed
                ):
                    day = {
                        name: value
                        for name, value in day.items()
                        if name not in ("outfit_id", "legacy_outfit_id")
                    }
                days.append(day)
            if days != trip.days:
                trip.days = days
                await repack(self.db, trip)
        await self.db.flush()

    @staticmethod
    def mark_skipped(suggestions: list[OutfitSuggestion]) -> None:
        """Pass over an option without judging it, so learning reads nothing into it."""
        now = datetime.now(UTC)
        for suggestion in suggestions:
            suggestion.status = "skipped"
            suggestion.updated_at = now

    @staticmethod
    def mark_not_today(suggestions: list[OutfitSuggestion], note: str, now: datetime) -> None:
        for suggestion in suggestions:
            suggestion.status = "not_today"
            suggestion.responded_at = now
            suggestion.updated_at = now
            if note:
                suggestion.dismiss_comment = note

    async def open_for_legacy_outfit(self, user_id: UUID, outfit: Outfit) -> list[OutfitSuggestion]:
        """Open suggestions a dated legacy outfit row stands for: its own, or the same pieces."""
        if outfit.scheduled_for is None:
            return []
        rows = await self.db.scalars(
            select(OutfitSuggestion)
            .where(
                OutfitSuggestion.user_id == user_id,
                OutfitSuggestion.suggested_for == outfit.scheduled_for,
                OutfitSuggestion.status.in_(OPEN_STATUSES),
            )
            .order_by(OutfitSuggestion.created_at, OutfitSuggestion.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        pieces = {
            str(item_id)
            for item_id in await self.db.scalars(
                select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit.id)
            )
        }
        # Sock variants share one outfit_id, so the card with these exact pieces wins.
        rows = list(rows)
        match = next(
            (suggestion for suggestion in rows if pieces and proposed_ids(suggestion) == pieces),
            next((suggestion for suggestion in rows if suggestion.outfit_id == outfit.id), None),
        )
        return [match] if match is not None else []
