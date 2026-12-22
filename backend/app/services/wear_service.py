from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import wraps
from uuid import UUID

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item, owned_outfit
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.item_service import ItemService
from app.services.suggestion_service import OPEN_STATUSES, SuggestionService, proposed_ids
from app.utils.timezone import get_user_today


class ItemOwnershipError(Exception):
    pass


class FutureWearDateError(ValueError):
    pass


class OutfitNotTemplateError(Exception):
    pass


@dataclass
class Created:
    outfit: Outfit
    wear_id: UUID | None = None


@dataclass
class AlreadyThis:
    outfit: Outfit
    wear_id: UUID | None = None


@dataclass
class DayLogged:
    existing_ids: list[UUID]


def map_wear_error(
    error: DayLogged
    | HTTPException
    | ItemOwnershipError
    | LookupError
    | FutureWearDateError
    | OutfitNotTemplateError,
    *,
    ha: bool = False,
    worn_on: date | None = None,
) -> HTTPException | JSONResponse:
    """Map wear failures and DayLogged consistently for HTTP or HA."""
    if isinstance(error, DayLogged):
        if ha:
            if worn_on is None:
                raise ValueError("HA's logged-day response requires a wear date")
            return JSONResponse(
                {
                    "ok": True,
                    "outfit_id": str(error.existing_ids[0]),
                    "date": str(worn_on),
                    "already_logged": True,
                }
            )
        return HTTPException(
            409,
            detail={
                "error_code": "DAY_LOGGED",
                "message": "A wear is already logged for this day",
                "existing_ids": [str(outfit_id) for outfit_id in error.existing_ids],
            },
        )
    if isinstance(error, ItemOwnershipError):
        mapped = HTTPException(
            403,
            detail={
                "error_code": "OUTFIT_ITEM_OWNERSHIP",
                "message": "One or more items do not belong to you",
            },
        )
    elif isinstance(error, LookupError):
        mapped = HTTPException(
            404, detail={"error_code": "OUTFIT_NOT_FOUND", "message": "Outfit not found"}
        )
    elif isinstance(error, FutureWearDateError):
        mapped = HTTPException(422, detail=str(error))
    elif isinstance(error, OutfitNotTemplateError):
        mapped = HTTPException(
            400, detail={"error_code": "OUTFIT_NOT_TEMPLATE", "message": str(error)}
        )
    else:
        mapped = error
    if ha:
        detail = mapped.detail
        if isinstance(detail, dict) and "error_code" in detail:
            detail = detail["error_code"]
        return JSONResponse(
            status_code=mapped.status_code,
            content={"ok": False, "error": str(detail)},
        )
    return mapped


def wear_http(*, ha: bool = False):
    """Apply the shared error mapping at the wear route boundary."""

    def decorate(function):
        @wraps(function)
        async def wrapped(*args, **kwargs):
            try:
                return await function(*args, **kwargs)
            except (
                HTTPException,
                ItemOwnershipError,
                LookupError,
                FutureWearDateError,
                OutfitNotTemplateError,
            ) as error:
                mapped = map_wear_error(error, ha=ha)
                if isinstance(mapped, HTTPException):
                    raise mapped from None
                return mapped

        return wrapped

    return decorate


def require_wear(result: Created | AlreadyThis | DayLogged) -> Outfit:
    """Unwrap Created/AlreadyThis or raise 409 for DayLogged; the caller commits."""
    if isinstance(result, DayLogged):
        raise map_wear_error(result)
    return result.outfit


class WearService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def begin(
        self,
        user: User | None = None,
        worn_on: date | None = None,
        *,
        ha_email: str | None = None,
        authorized: bool = True,
    ) -> None:
        """Lock writer entry before account/date discovery; the caller commits."""
        if not authorized:
            raise HTTPException(401, detail="unauthorized")
        # HA and feedback must discover their account or wear date after locking writer entry.
        if user is None:
            result = await self.db.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(id::text || :entry_suffix, 0)) "
                    "FROM users WHERE email = :email"
                ),
                {"email": ha_email, "entry_suffix": ":wear-entry"},
            )
            if result.first() is None:
                raise HTTPException(404, detail="user_not_found")
        else:
            await self.db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"{user.id}:wear-entry"},
            )
            if worn_on is not None and worn_on > get_user_today(user):
                raise FutureWearDateError("Wear date cannot be in the future")

    @staticmethod
    def date_for(user: User, outfit: Outfit, requested: date | None = None) -> date:
        """Choose the requested date, existing wear date, or eligible suggestion date."""
        if requested is not None:
            return requested
        if outfit.feedback is not None and outfit.feedback.worn_at is not None:
            return outfit.feedback.worn_at
        today = get_user_today(user)
        return (
            outfit.scheduled_for
            if outfit.scheduled_for is not None and outfit.scheduled_for <= today
            else today
        )

    async def lock_day(self, user_id: UUID, worn_on: date) -> None:
        await self.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{user_id}:{worn_on.isoformat()}"},
        )

    async def _load(self, user_id: UUID, outfit_id: UUID) -> Outfit:
        result = await self.db.execute(
            select(Outfit)
            .where(Outfit.id == outfit_id, Outfit.user_id == user_id)
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
            )
            .execution_options(populate_existing=True)
        )
        outfit = result.scalar_one_or_none()
        if outfit is None:
            raise LookupError("Outfit not found")
        return outfit

    async def _validate(
        self,
        user: User,
        outfit: Outfit,
        item_ids: list[UUID],
        *,
        availability: bool = True,
        outfit_status: bool = True,
    ) -> None:
        # A suggestion wear skips the shared row's legacy status check;
        # never_at only stops re-suggesting, and the wear clears it.
        if outfit_status and outfit.status in (OutfitStatus.rejected, OutfitStatus.expired):
            raise HTTPException(422, detail="Outfit cannot be worn")
        if not item_ids or len(item_ids) != len(set(item_ids)):
            raise HTTPException(422, detail="Choose unique items")
        if not await self.db.scalar(
            select(Outfit.id).where(
                Outfit.id == outfit.id, Outfit.user_id == user.id, owned_outfit()
            )
        ):
            raise ItemOwnershipError("Source outfit contains unowned items")
        if not availability:
            return
        result = await self.db.execute(
            select(ClothingItem.id).where(
                ClothingItem.id.in_(item_ids),
                ClothingItem.user_id == user.id,
                ClothingItem.is_archived.is_(False),
                ClothingItem.status == ItemStatus.ready,
                owned_item(),
            )
        )
        if set(result.scalars()) != set(item_ids):
            raise ItemOwnershipError("Items are unavailable")

    async def _root(self, user_id: UUID, outfit: Outfit) -> Outfit:
        seen = {outfit.id}
        while parent_id := outfit.cloned_from_outfit_id or outfit.replaces_outfit_id:
            # A saved template starts its own wear history, even when copied from a suggestion.
            if outfit.source == OutfitSource.manual and outfit.scheduled_for is None:
                return outfit
            if parent_id in seen:
                raise HTTPException(422, detail="Invalid outfit lineage")
            seen.add(parent_id)
            outfit = await self._load(user_id, parent_id)
        return outfit

    async def _logged_day(
        self,
        user_id: UUID,
        worn_on: date,
        keyed: Outfit | None,
        item_ids: list[UUID],
    ) -> AlreadyThis | DayLogged | None:
        legacy = {
            outfit.id: outfit
            for outfit in await self.db.scalars(
                select(Outfit)
                .where(
                    Outfit.user_id == user_id, Outfit.feedback.has(UserFeedback.worn_at == worn_on)
                )
                .options(selectinload(Outfit.items), selectinload(Outfit.feedback))
                .execution_options(populate_existing=True)
                .order_by(Outfit.id)
            )
        }
        wear_links = await self.db.execute(
            select(OutfitWear.id, OutfitWear.outfit_id, ItemHistory.outfit_id, ItemHistory.item_id)
            .outerjoin(ItemHistory, ItemHistory.outfit_wear_id == OutfitWear.id)
            .where(OutfitWear.user_id == user_id, OutfitWear.local_date == worn_on)
            .order_by(OutfitWear.id, ItemHistory.outfit_id, ItemHistory.item_id)
        )
        wears: dict[UUID, tuple[UUID, UUID | None, set[UUID]]] = {}
        paired: set[UUID] = set()
        for wear_id, keyed_id, legacy_id, item_id in wear_links:
            if legacy_id in legacy:
                paired.add(legacy_id)
            _, existing_legacy_id, worn_items = wears.get(wear_id, (keyed_id, None, set()))
            if item_id is not None:
                worn_items.add(item_id)
            wears[wear_id] = (
                keyed_id,
                existing_legacy_id or (legacy_id if legacy_id in legacy else None),
                worn_items,
            )

        requested = set(item_ids)
        existing_ids = []
        for wear_id, (keyed_id, legacy_id, worn_items) in wears.items():
            existing_ids.append(legacy_id or keyed_id)
            if keyed is not None and keyed.id == keyed_id and worn_items == requested:
                outfit = legacy[legacy_id] if legacy_id else await self._load(user_id, keyed_id)
                return AlreadyThis(outfit, wear_id)
        for legacy_id, outfit in legacy.items():
            if legacy_id not in paired:
                existing_ids.append(legacy_id)
                if {item.item_id for item in outfit.items} == requested:
                    return AlreadyThis(outfit)
        return DayLogged(sorted(existing_ids)) if existing_ids else None

    async def _record_suggestions(
        self,
        user_id: UUID,
        keyed_id: UUID,
        worn_on: date,
        item_ids: list[UUID],
        source: Outfit,
        source_suggestion_id: UUID | None,
    ) -> tuple[UUID | None, UUID | None, str | None]:
        loaded = list(
            await self.db.scalars(
                select(OutfitSuggestion)
                .where(
                    OutfitSuggestion.user_id == user_id,
                    OutfitSuggestion.suggested_for == worn_on,
                    or_(
                        OutfitSuggestion.status.in_((*OPEN_STATUSES, "expired")),
                        (OutfitSuggestion.outfit_id == keyed_id)
                        & (OutfitSuggestion.status == "skipped"),
                        OutfitSuggestion.id == source_suggestion_id,
                    ),
                )
                .order_by(OutfitSuggestion.created_at, OutfitSuggestion.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        pinned_row = next(
            (suggestion for suggestion in loaded if suggestion.id == source_suggestion_id), None
        )
        # The pinned row is loaded in any status for its occasion; only these statuses can change.
        suggestions = [
            suggestion
            for suggestion in loaded
            if suggestion is not pinned_row
            or suggestion.status in (*OPEN_STATUSES, "expired", "not_today")
            or (suggestion.status == "skipped" and suggestion.outfit_id == keyed_id)
        ]
        candidates = [suggestion for suggestion in suggestions if suggestion.outfit_id == keyed_id]
        candidates = [
            suggestion for suggestion in candidates if suggestion.status in OPEN_STATUSES
        ] or candidates
        requested = {str(item_id) for item_id in item_ids}
        pinned = pinned_row if pinned_row in suggestions else None
        chosen = (
            pinned
            if pinned in candidates
            or (
                pinned is not None and pinned.status == "not_today" and pinned.outfit_id == keyed_id
            )
            else next(
                (suggestion for suggestion in candidates if proposed_ids(suggestion) == requested),
                candidates[0] if candidates else None,
            )
        )
        swapped = self._swapped_source(suggestions, pinned, keyed_id, requested, source)
        now = datetime.now(UTC)
        for suggestion in suggestions:
            if suggestion is chosen:
                suggestion.status = "worn"
            elif suggestion is swapped:
                suggestion.status = "swapped"
                proposal = proposed_ids(suggestion)
                suggestion.wore_instead_item_ids = [
                    str(item_id) for item_id in item_ids if str(item_id) not in proposal
                ]
            elif suggestion.status in OPEN_STATUSES:
                suggestion.status = "skipped"
            else:
                continue
            suggestion.responded_at = now
            suggestion.updated_at = now
        # Undo needs the swap source even when the wear links to a destination.
        linked_suggestion = chosen or swapped
        suggestion_id = linked_suggestion.id if linked_suggestion is not None else None
        swapped_suggestion_id = swapped.id if chosen is not None and swapped is not None else None
        # A pinned card names the occasion outright; an inferred one does so only for its own outfit.
        started = swapped or chosen
        if pinned_row is not None:
            occasion = pinned_row.occasion
        elif started is not None and started.outfit_id == source.id:
            occasion = started.occasion
        else:
            occasion = None
        return suggestion_id, swapped_suggestion_id, occasion

    @staticmethod
    def _swapped_source(
        suggestions: list[OutfitSuggestion],
        pinned: OutfitSuggestion | None,
        keyed_id: UUID,
        requested: set[str],
        source: Outfit,
    ) -> OutfitSuggestion | None:
        """The open suggestion the wear started from, when a counting swap moved it elsewhere."""
        source_proposal = {str(item.item_id) for item in source.items}
        if pinned is not None:
            origin = pinned
        elif requested != source_proposal:
            open_suggestions = [
                suggestion
                for suggestion in suggestions
                if suggestion.status in (*OPEN_STATUSES, "expired")
            ]
            # Sock variants share one outfit_id, so the card with the source's pieces wins.
            origin = next(
                (
                    suggestion
                    for suggestion in open_suggestions
                    if proposed_ids(suggestion) == source_proposal
                ),
                next(
                    (
                        suggestion
                        for suggestion in open_suggestions
                        if suggestion.outfit_id == source.id
                    ),
                    None,
                ),
            )
        else:
            origin = None
        if (
            origin is None
            or origin.outfit_id == keyed_id
            or origin.status not in (*OPEN_STATUSES, "not_today", "expired")
        ):
            return None
        return origin

    async def log_worn(
        self,
        user: User,
        source_outfit: Outfit,
        worn_on: date,
        item_ids: list[UUID] | None = None,
        *,
        caller: str,
        source_suggestion_id: UUID | None = None,
        baseline_item_ids: list[UUID] | None = None,
    ) -> Created | AlreadyThis | DayLogged:
        """Return Created, unchanged AlreadyThis, or DayLogged; the caller commits.

        baseline_item_ids defines what counts as unmodified instead of the source row's pieces.
        """
        if worn_on > get_user_today(user):
            raise HTTPException(422, detail="Wear date cannot be in the future")
        await self.lock_day(user.id, worn_on)
        source = await self._load(user.id, source_outfit.id)
        effective_ids = (
            item_ids if item_ids is not None else [item.item_id for item in source.items]
        )
        outfit_status = baseline_item_ids is None
        await self._validate(
            user, source, effective_ids, availability=False, outfit_status=outfit_status
        )
        was_worn = source.feedback is not None and source.feedback.worn_at is not None
        is_child = source.scheduled_for is not None and source.cloned_from_outfit_id is not None
        root = await self._root(user.id, source) if was_worn or is_child else source
        source_ids = {item.item_id for item in source.items}
        suggestions = SuggestionService(self.db)
        worn_key = await suggestions.identity_key_for_items(user.id, effective_ids, source.id)
        keyed = await suggestions.find_keyed_outfit(user.id, worn_key)
        result = await self._logged_day(user.id, worn_on, keyed, effective_ids)
        if result is not None:
            return result
        await self._validate(user, source, effective_ids, outfit_status=outfit_status)

        inspiration = "inspiration" in (source.ai_raw_response or {})
        was_worn = source.feedback is not None and source.feedback.worn_at is not None
        template = source.source == OutfitSource.manual and source.scheduled_for is None
        if (
            not inspiration
            and not was_worn
            and not template
            and source.scheduled_for == worn_on
            and source_ids == set(effective_ids)
        ):
            wear = source
        else:
            template_root = root.source == OutfitSource.manual and root.scheduled_for is None
            wear = Outfit(
                user_id=user.id,
                occasion=source.occasion,
                scheduled_for=worn_on,
                source=OutfitSource.manual,
                status=OutfitStatus.pending,
                cloned_from_outfit_id=root.id if template_root and not inspiration else None,
                replaces_outfit_id=(
                    source.id
                    if caller == "wore_instead"
                    else None
                    if template_root and not inspiration
                    else root.id
                ),
                name=source.name,
                source_item_id=source.source_item_id,
                ai_raw_response=(
                    {"_ai_call_id": source.ai_raw_response["_ai_call_id"]}
                    if source.ai_raw_response and source.ai_raw_response.get("_ai_call_id")
                    else None
                ),
            )
            self.db.add(wear)
            await self.db.flush()
            layers = {item.item_id: item.layer_type for item in source.items}
            for position, item_id in enumerate(effective_ids):
                self.db.add(
                    OutfitItem(
                        outfit_id=wear.id,
                        item_id=item_id,
                        position=position,
                        layer_type=layers.get(item_id),
                    )
                )
            await self.db.flush()
            wear = await self._load(user.id, wear.id)
        wear.status = OutfitStatus.accepted
        wear.responded_at = datetime.now(UTC)
        if wear.feedback is None:
            wear.feedback = UserFeedback(outfit_id=wear.id)
            self.db.add(wear.feedback)
        wear.feedback.accepted = True
        wear.feedback.actually_worn = True
        wear.feedback.worn_at = worn_on
        baseline_ids = set(baseline_item_ids) if baseline_item_ids is not None else source_ids
        if baseline_ids != set(effective_ids):
            wear.feedback.worn_with_modifications = True
            wear.feedback.wore_instead_items = [
                str(item_id) for item_id in effective_ids if item_id not in baseline_ids
            ]
        if keyed is None:
            source_key = await suggestions.identity_key_for_items(
                user.id, list(source_ids), source.id
            )
            if source.identity_key != source_key and source_key == worn_key:
                keyed = source
            elif wear.identity_key is None:
                keyed = wear
            else:
                raise RuntimeError("No outfit can store the worn items' identity")
            keyed.identity_key = worn_key
        keyed.never_at = None
        if (
            await self.db.scalar(select(Outfit.id).where(Outfit.id == keyed.id).with_for_update())
            is None
        ):
            raise LookupError("Outfit not found")
        suggestion_id, swapped_suggestion_id, suggestion_occasion = await self._record_suggestions(
            user.id, keyed.id, worn_on, effective_ids, source, source_suggestion_id
        )
        # Studio and Lookbook wears are independent of any suggestion they happen to match.
        if caller in ("studio", "wear_today"):
            suggestion_occasion = None
        wear_row = OutfitWear(
            outfit_id=keyed.id,
            user_id=user.id,
            local_date=worn_on,
            worn_with_modifications=bool(wear.feedback.worn_with_modifications),
            wore_instead_item_ids=wear.feedback.wore_instead_items,
            suggestion_id=suggestion_id,
            swapped_suggestion_id=swapped_suggestion_id,
        )
        self.db.add(wear_row)
        await self.db.flush()
        await ItemService(self.db).record_wears(
            user.id,
            effective_ids,
            worn_on,
            occasion=suggestion_occasion or source.occasion,
            outfit_id=wear.id,
            outfit_wear_id=wear_row.id,
        )
        await self.db.execute(
            update(Outfit)
            .where(
                Outfit.user_id == user.id,
                Outfit.id != wear.id,
                or_(Outfit.id == source.id, Outfit.scheduled_for == worn_on),
                Outfit.source.in_(
                    [OutfitSource.scheduled, OutfitSource.on_demand, OutfitSource.external]
                ),
                Outfit.status.in_([OutfitStatus.pending, OutfitStatus.sent, OutfitStatus.viewed]),
                ~Outfit.feedback.has(UserFeedback.worn_at.is_not(None)),
            )
            .values(status=OutfitStatus.skipped)
            .execution_options(synchronize_session="fetch")
        )
        await self.db.flush()
        return Created(wear, wear_row.id)
