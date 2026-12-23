from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import combinations
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, Select, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item, owned_outfit
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import (
    PAIRING_SOURCE_CLAUSE,
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)
from app.models.outfit_record import OutfitWear
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview, PreviewFeedback
from app.models.user import User
from app.schemas.preference import stored_outfit_identity_types
from app.services.inspiration_service import inspiration_created
from app.services.learning_service import LearningService
from app.services.outfit_identity import outfit_identity_key
from app.services.outfit_notes import authored_note_lines, wearer_lines
from app.services.outfit_rating_service import OutfitRatingService
from app.services.outfit_tries import (
    clear_try_mark,
    is_only_try,
    lock_user_and_outfit,
    only_try,
)
from app.services.preview_service import CLAIM_LIFETIME
from app.services.studio_service import load_full_outfit, validate_item_ownership
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.clothing import canonical_item_order
from app.utils.washing import never_washed


@dataclass
class OutfitListFilters:
    user_id: UUID
    group: bool = False
    worn: bool | None = None
    ready_to_wear: bool = False
    owned_only: bool = False
    status_filter: str | None = None
    occasion: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    source: str | None = None
    is_lookbook: bool | None = None
    is_replacement: bool | None = None
    has_source_item: bool | None = None
    item_type: str | None = None
    family_member_view: bool = False
    search: str | None = None
    occasions: list[str] | None = None
    cloned_from_outfit_id: UUID | None = None
    item_id: UUID | None = None
    is_pairing: bool | None = None


def outfit_holds_item(item_id: UUID) -> ColumnElement[bool]:
    return Outfit.items.any(OutfitItem.item_id == item_id)


async def outfits_using_item(db: AsyncSession, user_id: UUID, item_id: UUID) -> ColumnElement[bool]:
    """Match the user's outfits and pairings that include the item, each outfit once.

    A row without an identity key (a dated suggestion or worn copy, or a lookbook outfit)
    stands for the outfit record whose key its pieces produce, when that record exists and
    also holds the item. Pairings are never remapped or remapped onto.
    """
    candidates = (
        await db.execute(
            select(
                Outfit.id,
                Outfit.identity_key,
                PAIRING_SOURCE_CLAUSE.label("is_pairing"),
            ).where(Outfit.user_id == user_id, outfit_holds_item(item_id))
        )
    ).all()
    # A piece that only rode along is on the wear's history and not on the outfit.
    wears = (
        await db.execute(
            select(OutfitWear.outfit_id)
            .join(ItemHistory, ItemHistory.outfit_wear_id == OutfitWear.id)
            .where(OutfitWear.user_id == user_id, ItemHistory.item_id == item_id)
        )
    ).all()
    matched = {row.id for row in candidates if row.identity_key is not None or row.is_pairing}
    matched.update(outfit_id for (outfit_id,) in wears)
    unkeyed = [row.id for row in candidates if row.id not in matched]
    if not unkeyed:
        return Outfit.id.in_(matched)

    pieces: dict[UUID, list[ClothingItem]] = {outfit_id: [] for outfit_id in unkeyed}
    for outfit_id, piece in await db.execute(
        select(OutfitItem.outfit_id, ClothingItem)
        .join(ClothingItem, ClothingItem.id == OutfitItem.item_id)
        .where(OutfitItem.outfit_id.in_(unkeyed))
    ):
        pieces[outfit_id].append(piece)
    type_settings = stored_outfit_identity_types(
        await db.scalar(
            select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
        )
    )
    keys = {
        outfit_id: outfit_identity_key(outfit_pieces, type_settings, outfit_id)
        for outfit_id, outfit_pieces in pieces.items()
    }
    record_by_key: dict[str, UUID] = {}
    for record_id, identity_key in await db.execute(
        select(Outfit.id, Outfit.identity_key)
        .where(
            Outfit.user_id == user_id,
            Outfit.identity_key.in_(set(keys.values())),
            outfit_holds_item(item_id),
            ~PAIRING_SOURCE_CLAUSE,
        )
        .order_by(Outfit.created_at.desc(), Outfit.id.desc())
    ):
        record_by_key[identity_key] = record_id
    matched.update(record_by_key.get(key, outfit_id) for outfit_id, key in keys.items())
    return Outfit.id.in_(matched)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass
class OutfitGroupRecord:
    id: UUID
    user_id: UUID
    source: OutfitSource
    status: OutfitStatus
    occasion: str
    scheduled_for: date | None
    cloned_from_outfit_id: UUID | None
    created_at: datetime
    worn: bool
    item_ids: frozenset[UUID]
    wears: int = 0


@dataclass
class OutfitGroup:
    id: UUID
    hidden_member_ids: list[UUID]
    wear_count: int


def family_visible() -> ColumnElement[bool]:
    """A family member sees and rates an outfit that was worn, suggested or planned."""
    return or_(Outfit.scheduled_for.is_not(None), Outfit.wears.any(), Outfit.suggestions.any())


def _is_template(outfit: OutfitGroupRecord) -> bool:
    return outfit.source == OutfitSource.manual and outfit.scheduled_for is None


def _is_wear(outfit: OutfitGroupRecord) -> bool:
    return (
        outfit.scheduled_for is not None
        and outfit.worn
        and outfit.cloned_from_outfit_id is not None
    )


def _saved_families(ordered, groups, hidden):
    by_id = {outfit.id: outfit for outfit in ordered}
    children = {}
    for outfit in ordered:
        children.setdefault(outfit.cloned_from_outfit_id, []).append(outfit)
    templates = {outfit.id: outfit for outfit in ordered if _is_template(outfit)}
    for template_id in templates:
        wears = [child for child in children.get(template_id, []) if _is_wear(child)]
        groups[template_id].extend(wears)
        hidden.update(wear.id for wear in wears)
    for parent_id, siblings in children.items():
        parent = by_id.get(parent_id)
        candidates = [child for child in siblings if child.id in templates]
        if not parent or not candidates or parent.id in templates or _is_wear(parent):
            continue
        owner = min(
            candidates,
            key=lambda template: (
                len(groups[template.id]) == 1,
                template.created_at,
                str(template.id),
            ),
        )
        groups[owner.id].append(parent)
        hidden.add(parent.id)


def _ai_sets(ordered, groups, hidden):
    matching = {}
    for outfit in ordered:
        if outfit.id not in hidden and outfit.source == OutfitSource.on_demand and outfit.item_ids:
            key = (outfit.user_id, outfit.occasion, outfit.item_ids)
            matching.setdefault(key, []).append(outfit)
    for members in matching.values():
        representative = min(
            members,
            key=lambda outfit: (
                0 if outfit.worn else 1 if outfit.status == OutfitStatus.accepted else 2,
                -outfit.created_at.timestamp(),
                str(outfit.id),
            ),
        )
        groups[representative.id] = members
        hidden.update(member.id for member in members if member.id != representative.id)


def _visible_groups(ordered, groups, hidden) -> list[OutfitGroup]:
    return [
        OutfitGroup(
            id=outfit.id,
            hidden_member_ids=[member.id for member in groups[outfit.id] if member.id != outfit.id],
            wear_count=sum(member.wears for member in groups[outfit.id]),
        )
        for outfit in ordered
        if outfit.id not in hidden
    ]


def group_outfits(outfits: list[OutfitGroupRecord]) -> list[OutfitGroup]:
    """Partition filtered records into cards, with each hidden id owned by exactly one card.

    Wears belong to their direct template; shared parents prefer worn, then oldest templates.
    Remaining AI sets prefer the newest worn, then accepted, then other record, with id ties.
    """
    ordered = sorted(outfits, key=lambda outfit: str(outfit.id))
    ordered.sort(key=lambda outfit: outfit.created_at, reverse=True)
    groups = {outfit.id: [outfit] for outfit in ordered}
    hidden = set()
    _saved_families(ordered, groups, hidden)
    _ai_sets(ordered, groups, hidden)
    return _visible_groups(ordered, groups, hidden)


class OutfitService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def require_owned(self, outfit_id: UUID, user_id: UUID) -> None:
        if not await self.db.scalar(
            select(Outfit.id).where(
                Outfit.id == outfit_id, Outfit.user_id == user_id, owned_outfit()
            )
        ):
            raise HTTPException(422, "Outfit contains unowned items")

    async def _lock_owned_outfit(self, outfit_id: UUID, user_id: UUID) -> Outfit:
        outfit = await self.db.scalar(
            select(Outfit)
            .where(Outfit.id == outfit_id, Outfit.user_id == user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        if outfit is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
            )
        return outfit

    async def save(self, user: User, outfit_id: UUID, *, legacy_accept: bool = False) -> Outfit:
        posted = await self._lock_owned_outfit(outfit_id, user.id)
        await self.require_owned(posted.id, user.id)
        record = await OutfitRatingService(self.db).record_for(posted)
        if record.id != posted.id:
            record = await self._lock_owned_outfit(record.id, user.id)
        now = datetime.now(UTC)
        if record.saved_at is None:
            if record.identity_key is None:
                item_ids = list(
                    await self.db.scalars(
                        select(OutfitItem.item_id).where(OutfitItem.outfit_id == record.id)
                    )
                )
                record.identity_key = await SuggestionService(self.db).identity_key_for_items(
                    user.id, item_ids, record.id
                )
            record.saved_at = now
        await clear_try_mark(self.db, record)
        if legacy_accept:
            posted.status = OutfitStatus.accepted
            posted.responded_at = now
            feedback = await self.db.scalar(
                select(UserFeedback).where(UserFeedback.outfit_id == posted.id)
            )
            if feedback is not None:
                feedback.accepted = True
        await self.db.flush()
        return await load_full_outfit(self.db, posted.id if legacy_accept else record.id)

    async def patch_outfit(
        self,
        user: User,
        outfit_id: UUID,
        items: list[UUID] | None,
        fields: dict[str, str | None],
    ) -> Outfit:
        await WearService(self.db).begin(user)
        await lock_user_and_outfit(self.db, user.id, outfit_id)
        outfit = await self._lock_owned_outfit(outfit_id, user.id)
        await clear_try_mark(self.db, outfit)
        if items is not None:
            outfit, reused = await self._patch_items(user, outfit, items)
            if reused:
                return outfit
        if fields.get("name") is not None:
            outfit.name = fields["name"]
        if "notes" in fields:
            outfit.notes = fields["notes"]
        await self.db.flush()
        return outfit

    async def _patch_items(
        self,
        user: User,
        outfit: Outfit,
        item_ids: list[UUID],
    ) -> tuple[Outfit, bool]:
        outfit = await load_full_outfit(self.db, outfit.id)
        validated = await validate_item_ownership(self.db, user.id, item_ids)
        old_links = {link.item_id: link for link in outfit.items}
        new_ids = canonical_item_order(
            list(dict.fromkeys(item_ids)), {item.id: item.type or "" for item in validated}
        )
        suggestions = SuggestionService(self.db)
        old_key = await suggestions.identity_key_for_items(user.id, list(old_links), outfit.id)
        new_key = await suggestions.identity_key_for_items(user.id, new_ids, outfit.id)
        match = None
        if new_key != old_key:
            match = await suggestions.find_keyed_outfit(user.id, new_key)
            if match is not None and match.id == outfit.id:
                match = None
        # An edit onto a try ends as it would without the try, and keeps its picture.
        tried = None
        if match is not None:
            await lock_user_and_outfit(self.db, user.id, match.id)
            if await only_try(self.db, match.id):
                tried, match = match, None

        protected = (
            outfit.feedback is not None
            or outfit.status in (OutfitStatus.accepted, OutfitStatus.rejected)
            or await self.db.scalar(select(Outfit.wears.any()).where(Outfit.id == outfit.id))
        )
        if match is not None or protected:
            owned_ids = set(
                await self.db.scalars(
                    select(ClothingItem.id).where(ClothingItem.id.in_(new_ids), owned_item())
                )
            )
            if owned_ids != set(new_ids):
                if not protected:
                    raise HTTPException(
                        409,
                        detail={
                            "error_code": "OUTFIT_MATCH_UNOWNED_ITEMS",
                            "message": "Remove unowned items before saving to an existing outfit.",
                        },
                    )
                raise HTTPException(
                    409,
                    detail={
                        "error_code": "OUTFIT_WORN_IMMUTABLE",
                        "message": "Copy the outfit instead.",
                    },
                )

        if new_key != old_key:
            record = await OutfitRatingService(self.db).record_for(outfit)
            if record.id != outfit.id:
                record = await self._lock_owned_outfit(record.id, user.id)
            has_wear = await self.db.scalar(
                select(OutfitWear.id)
                .where(OutfitWear.outfit_id.in_({outfit.id, record.id}))
                .limit(1)
            )
            frozen = (
                has_wear is not None
                or outfit.rating is not None
                or record.rating is not None
                or (
                    outfit.feedback is not None
                    and (outfit.feedback.worn_at is not None or outfit.feedback.rating is not None)
                )
            )
            if frozen or match is not None:
                if match is not None:
                    match = await self._lock_owned_outfit(match.id, user.id)
                    match = await load_full_outfit(self.db, match.id)
                    match_key = await suggestions.identity_key_for_items(
                        user.id, [link.item_id for link in match.items], match.id
                    )
                    if match_key != new_key:
                        raise self._needs_regrouping()
                    if match.saved_at is None:
                        match.saved_at = datetime.now(UTC)
                    await clear_try_mark(self.db, match)
                    await self._replace_items(match, new_ids)
                    return match, True
                authored = await authored_note_lines(self.db, user.id, [outfit])
                copied = {
                    "occasion": outfit.occasion,
                    "name": outfit.name,
                    "notes": "\n".join(wearer_lines(outfit.notes, authored[outfit.id])) or None,
                    "saved_at": datetime.now(UTC),
                }
                if tried is not None:
                    tried = await self._lock_owned_outfit(tried.id, user.id)
                    tried = await load_full_outfit(self.db, tried.id)
                    for field, value in copied.items():
                        setattr(tried, field, value)
                    await clear_try_mark(self.db, tried)
                    await self._replace_items(tried, new_ids)
                    for link in tried.items:
                        old = old_links.get(link.item_id)
                        link.layer_type = old.layer_type if old else None
                    await self.db.flush()
                    return tried, False
                new_outfit = Outfit(
                    user_id=user.id,
                    source=OutfitSource.manual,
                    **copied,
                    items=[
                        OutfitItem(
                            item_id=item_id,
                            position=position,
                            layer_type=old_links[item_id].layer_type
                            if item_id in old_links
                            else None,
                        )
                        for position, item_id in enumerate(new_ids)
                    ],
                )
                async with self.db.begin_nested():
                    if outfit.identity_key == new_key:
                        await self._write_edit_identity_key(outfit, old_key)
                        await self.db.flush()
                    await self._write_edit_identity_key(new_outfit, new_key)
                    self.db.add(new_outfit)
                return new_outfit, False

        if tried is not None:
            await self._fold_try(outfit, tried)
        if new_key != old_key and outfit.identity_key is not None:
            await self._write_edit_identity_key(outfit, new_key)
        await self._replace_items(outfit, new_ids)
        return outfit, False

    async def _fold_try(self, outfit: Outfit, tried: Outfit) -> None:
        """Move the try's picture or running drawing to the outfit, then delete the try."""
        from app.services.outfit_try_service import delete_try

        try_id = tried.id
        pictures = {
            picture.outfit_id: picture
            for picture in await self.db.scalars(
                select(OutfitPreview)
                .where(OutfitPreview.outfit_id.in_([outfit.id, try_id]))
                .execution_options(populate_existing=True)
            )
        }
        own, new = pictures.get(outfit.id), pictures.get(try_id)
        finished = new is not None and bool(new.paths)
        drawing = new is not None and new.claim_id is not None
        if finished or (drawing and own is None):
            if own is not None:
                await self.db.delete(own)
                await self.db.flush()
            await self.db.execute(
                update(OutfitPreview)
                .where(OutfitPreview.outfit_id == try_id)
                .values(outfit_id=outfit.id)
            )
            self.db.expunge(new)
            if finished:
                await self.db.execute(
                    update(PreviewFeedback)
                    .where(PreviewFeedback.outfit_id == try_id)
                    .values(outfit_id=outfit.id)
                )
        elif drawing:
            # A crashed claim never replaces a live one.
            cutoff = datetime.now(UTC) - CLAIM_LIFETIME
            if new.started_at > cutoff or own.claim_id is None or own.started_at <= cutoff:
                own.claim_id, own.started_at = new.claim_id, new.started_at
        # Loaded relationships would still hold the moved rows.
        self.db.expire(tried)
        self.db.expire(outfit, ["preview"])
        await delete_try(self.db, try_id)
        await self.db.flush()

    @staticmethod
    def _needs_regrouping() -> HTTPException:
        return HTTPException(
            409,
            detail={
                "error_code": "OUTFIT_NEEDS_REGROUPING",
                "message": "Matching outfit needs regrouping",
            },
        )

    async def _write_edit_identity_key(self, outfit: Outfit, key: str) -> None:
        other_id = await self.db.scalar(
            select(Outfit.id)
            .where(
                Outfit.user_id == outfit.user_id,
                Outfit.identity_key == key,
                Outfit.id.is_distinct_from(outfit.id),
            )
            .limit(1)
        )
        if other_id is not None:
            raise self._needs_regrouping()
        outfit.identity_key = key

    async def _replace_items(self, outfit: Outfit, new_ids: list[UUID]) -> None:
        old_links = {link.item_id: link for link in outfit.items}
        new_links = []
        for position, item_id in enumerate(new_ids):
            link = old_links.get(item_id) or OutfitItem(item_id=item_id)
            link.position = position
            new_links.append(link)
        outfit.items = new_links
        await self.db.flush()
        old_pairs = set(combinations(sorted(old_links), 2))
        new_pairs = set(combinations(sorted(new_ids), 2))
        if old_pairs != new_pairs:
            await LearningService(self.db).process_item_diff(outfit, old_pairs - new_pairs)

    async def set_status(self, outfit_id: UUID, user_id: UUID, new_status: OutfitStatus) -> Outfit:
        result = await self.db.execute(
            select(Outfit).where(and_(Outfit.id == outfit_id, Outfit.user_id == user_id))
        )
        outfit = result.scalar_one_or_none()

        if not outfit:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
            )

        await self.require_owned(outfit_id, user_id)
        outfit.status = new_status
        outfit.responded_at = datetime.now(UTC)
        await self.db.commit()

        refreshed = await self.db.execute(
            select(Outfit)
            .where(Outfit.id == outfit_id)
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
            )
        )
        return refreshed.scalar_one()

    async def _build_filter_clauses(
        self, filters: OutfitListFilters, *, one_per_outfit: bool = False
    ) -> list:
        clauses = [Outfit.user_id == filters.user_id, ~is_only_try()]

        if filters.worn is not None:
            clauses.append(Outfit.wears.any() if filters.worn else ~Outfit.wears.any())
        if filters.status_filter and "pending" in [
            part.strip() for part in filters.status_filter.split(",")
        ]:
            clauses.append(~inspiration_created())

        if (
            filters.ready_to_wear
            or filters.owned_only
            or filters.date_from is not None
            or filters.date_to is not None
            or filters.has_source_item is True
            or filters.is_pairing is True
        ):
            clauses.append(owned_outfit())

        if filters.ready_to_wear:
            clauses.append(
                ~Outfit.items.any(
                    OutfitItem.item.has(
                        ClothingItem.needs_wash.is_(True) & ~never_washed(ClothingItem)
                    )
                )
            )

        if filters.family_member_view:
            clauses.append(family_visible())

        if filters.status_filter:
            parsed_statuses: list[OutfitStatus] = []
            for s in filters.status_filter.split(","):
                try:
                    parsed_statuses.append(OutfitStatus(s.strip()))
                except ValueError:
                    continue
            if len(parsed_statuses) == 1:
                clauses.append(Outfit.status == parsed_statuses[0])
            elif parsed_statuses:
                clauses.append(Outfit.status.in_(parsed_statuses))

        if filters.occasion:
            clauses.append(Outfit.occasion == filters.occasion)

        if filters.date_from:
            clauses.append(Outfit.scheduled_for >= filters.date_from)

        if filters.date_to:
            clauses.append(Outfit.scheduled_for <= filters.date_to)

        if filters.source:
            source_values: list[OutfitSource] = []
            for s in filters.source.split(","):
                try:
                    source_values.append(OutfitSource(s.strip()))
                except ValueError:
                    continue
            if OutfitSource.pairing in source_values:
                clauses.append(owned_outfit())
            if len(source_values) == 1:
                clauses.append(Outfit.source == source_values[0])
            elif source_values:
                clauses.append(Outfit.source.in_(source_values))

        if filters.is_lookbook is True:
            # A saved record may be dated; not the inverse of False, which is every dated row.
            # Undated manual means saved only on rows from before identity keys.
            clauses.append(
                or_(
                    Outfit.saved_at.is_not(None),
                    and_(
                        Outfit.source == OutfitSource.manual,
                        Outfit.scheduled_for.is_(None),
                        Outfit.identity_key.is_(None),
                    ),
                )
            )
        elif filters.is_lookbook is False:
            clauses.append(Outfit.scheduled_for.is_not(None))

        if filters.is_replacement is True:
            clauses.append(Outfit.replaces_outfit_id.is_not(None))
        elif filters.is_replacement is False:
            clauses.append(Outfit.replaces_outfit_id.is_(None))

        if filters.has_source_item is True:
            clauses.append(Outfit.source_item_id.is_not(None))
        elif filters.has_source_item is False:
            clauses.append(Outfit.source_item_id.is_(None))

        if filters.item_type:
            clauses.append(Outfit.source_item.has(ClothingItem.type == filters.item_type))

        # Occasions match too because unnamed outfits are titled by their translated occasion;
        # the client sends the occasion keys whose label contains the search term.
        search_matches = []
        if filters.search:
            search_matches.append(
                Outfit.name.ilike(f"%{_escape_like(filters.search)}%", escape="\\")
            )
        if filters.occasions:
            search_matches.append(Outfit.occasion.in_(filters.occasions))
        if search_matches:
            clauses.append(or_(*search_matches))

        if filters.cloned_from_outfit_id is not None:
            clauses.append(Outfit.cloned_from_outfit_id == filters.cloned_from_outfit_id)

        if filters.item_id is not None:
            clauses.append(
                await outfits_using_item(self.db, filters.user_id, filters.item_id)
                if one_per_outfit
                else outfit_holds_item(filters.item_id)
            )

        if filters.is_pairing is True:
            clauses.append(PAIRING_SOURCE_CLAUSE)
        elif filters.is_pairing is False:
            clauses.append(~PAIRING_SOURCE_CLAUSE)

        return clauses

    async def get_ids_by_filter(
        self,
        filters: OutfitListFilters,
        excluded_ids: list[UUID] | None = None,
        after_id: UUID | None = None,
        limit: int | None = None,
    ) -> list[UUID]:
        clauses = await self._build_filter_clauses(filters)
        if excluded_ids:
            clauses.append(Outfit.id.notin_(excluded_ids))
        if after_id is not None:
            clauses.append(Outfit.id > after_id)

        # invariant: a capped bulk delete resumes with after_id, so the order
        # has to be total and stable across requests.
        query = select(Outfit.id).where(and_(*clauses)).order_by(Outfit.id.asc())
        if limit is not None:
            query = query.limit(limit)

        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_with_filters(
        self, filters: OutfitListFilters, page: int, page_size: int
    ) -> tuple[list[Outfit], int]:
        clauses = await self._build_filter_clauses(filters, one_per_outfit=True)

        if filters.group:
            result = await self.db.execute(
                select(
                    Outfit.id,
                    Outfit.user_id,
                    Outfit.source,
                    Outfit.status,
                    Outfit.occasion,
                    Outfit.scheduled_for,
                    Outfit.cloned_from_outfit_id,
                    Outfit.created_at,
                    Outfit.wears.any().label("worn"),
                    select(func.count(OutfitWear.id))
                    .where(OutfitWear.outfit_id == Outfit.id)
                    .scalar_subquery()
                    .label("wears"),
                    func.array_agg(OutfitItem.item_id)
                    .filter(OutfitItem.item_id.is_not(None))
                    .label("item_ids"),
                )
                .outerjoin(OutfitItem, OutfitItem.outfit_id == Outfit.id)
                .where(and_(*clauses))
                .group_by(Outfit.id)
            )
            records = []
            for row in result:
                values = dict(row._mapping)
                values["item_ids"] = frozenset(values["item_ids"] or [])
                records.append(OutfitGroupRecord(**values))
            grouped = group_outfits(records)
            start = (page - 1) * page_size
            page_groups = grouped[start : start + page_size]
            if not page_groups:
                return [], len(grouped)
            hydrated = await self.db.execute(
                select(Outfit)
                .where(Outfit.id.in_([group.id for group in page_groups]))
                .options(
                    selectinload(Outfit.items).selectinload(OutfitItem.item),
                    selectinload(Outfit.feedback),
                    selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
                )
            )
            by_id = {outfit.id: outfit for outfit in hydrated.scalars().all()}
            outfits = []
            for group in page_groups:
                outfit = by_id[group.id]
                outfit.group_size = 1 + len(group.hidden_member_ids)
                outfit.hidden_member_ids = group.hidden_member_ids
                outfit.wear_count = group.wear_count
                outfits.append(outfit)
            return outfits, len(grouped)

        count_query: Select = select(func.count()).select_from(Outfit).where(and_(*clauses))
        total = (await self.db.execute(count_query)).scalar_one()

        query = (
            select(Outfit)
            .where(and_(*clauses))
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
            )
        )
        query = (
            query.order_by(Outfit.created_at.desc(), Outfit.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        result = await self.db.execute(query)
        outfits = list(result.scalars().all())
        return outfits, total

    async def verify_family_access(self, current_user: User, family_member_id: UUID) -> UUID:
        if not current_user.family_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": "You must be in a family to view family member outfits",
                    "error_code": "NOT_IN_FAMILY",
                },
            )
        member_result = await self.db.execute(
            select(User).where(User.id == family_member_id, User.is_active == True)  # noqa: E712
        )
        member = member_result.scalar_one_or_none()
        if not member or member.family_id != current_user.family_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not in your family",
            )
        return family_member_id
