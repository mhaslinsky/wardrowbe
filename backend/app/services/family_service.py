import secrets
import string
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.family import Family, FamilyInvite, FamilyRole
from app.models.item import ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitSource
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.user import User
from app.schemas.family import (
    FamilyCreate,
    FamilyFeedEntry,
    FamilyOutfitRatingResponse,
    FamilyUpdate,
    InviteMemberRequest,
)
from app.schemas.outfit_record import OutfitPhotoResponse
from app.services.outfit_read_service import OutfitReadService
from app.services.preview_service import urls

INVITE_TTL = timedelta(days=7)


def generate_invite_code(length: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    # Remove ambiguous characters
    alphabet = alphabet.replace("O", "").replace("0", "").replace("I", "").replace("1", "")
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_invite_token() -> str:
    return secrets.token_urlsafe(32)


class FamilyService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, family_id: UUID) -> Family | None:
        result = await self.db.execute(
            select(Family)
            .where(Family.id == family_id)
            .options(selectinload(Family.members), selectinload(Family.invites))
        )
        return result.scalar_one_or_none()

    async def get_by_invite_code(self, invite_code: str) -> Family | None:
        result = await self.db.execute(
            select(Family).where(Family.invite_code == invite_code.upper())
        )
        return result.scalar_one_or_none()

    async def get_user_family(self, user: User) -> Family | None:
        if user.family_id is None:
            return None
        return await self.get_by_id(user.family_id)

    async def create(self, user: User, family_data: FamilyCreate) -> Family:
        # Generate unique invite code
        invite_code = generate_invite_code()
        while await self.get_by_invite_code(invite_code):
            invite_code = generate_invite_code()

        family = Family(
            name=family_data.name,
            created_by=user.id,
            invite_code=invite_code,
        )
        self.db.add(family)
        await self.db.flush()

        # Update user to be admin of this family
        user.family_id = family.id
        user.role = FamilyRole.admin
        await self.db.flush()
        await self.db.refresh(family)

        return family

    async def update(self, family: Family, family_data: FamilyUpdate) -> Family:
        update_data = family_data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(family, field, value)
        await self.db.flush()
        await self.db.refresh(family)
        return family

    async def regenerate_invite_code(self, family: Family) -> str:
        new_code = generate_invite_code()
        while await self.get_by_invite_code(new_code):
            new_code = generate_invite_code()

        family.invite_code = new_code
        await self.db.flush()
        return new_code

    async def join_family(self, user: User, invite_code: str) -> Family | None:
        family = await self.get_by_invite_code(invite_code)
        if family is None:
            return None

        user.family_id = family.id
        user.role = FamilyRole.member
        await self.db.flush()

        return family

    async def leave_family(self, user: User) -> bool:
        if user.family_id is None:
            return True

        # Check if user is the only admin
        if user.role == FamilyRole.admin:
            family = await self.get_by_id(user.family_id)
            if family:
                active_members = [m for m in family.members if m.is_active]
                admin_count = sum(1 for m in active_members if m.role == FamilyRole.admin)
                if admin_count <= 1 and len(active_members) > 1:
                    # Cannot leave if only admin with other members
                    return False

                # If last member, could delete family (optional behavior)
                if len(active_members) == 1:
                    # Delete the family since no one else is in it
                    await self.db.delete(family)

        user.family_id = None
        user.role = FamilyRole.member
        await self.db.flush()
        return True

    async def remove_member(self, family: Family, member_id: UUID) -> bool:
        result = await self.db.execute(
            select(User).where(User.id == member_id, User.family_id == family.id)
        )
        member = result.scalar_one_or_none()

        if member is None:
            return False

        member.family_id = None
        member.role = FamilyRole.member
        await self.db.flush()
        return True

    async def update_member_role(
        self, family: Family, member_id: UUID, new_role: FamilyRole
    ) -> User | None:
        result = await self.db.execute(
            select(User).where(User.id == member_id, User.family_id == family.id)
        )
        member = result.scalar_one_or_none()

        if member is None:
            return None

        member.role = new_role
        await self.db.flush()
        await self.db.refresh(member)
        return member

    async def create_invite(
        self, family: Family, inviter: User, invite_data: InviteMemberRequest
    ) -> FamilyInvite:
        # Check if invite already exists for this email
        result = await self.db.execute(
            select(FamilyInvite).where(
                FamilyInvite.family_id == family.id,
                FamilyInvite.email == invite_data.email,
                FamilyInvite.accepted_at.is_(None),
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            # Update expiration
            existing.expires_at = datetime.now(UTC) + INVITE_TTL
            existing.token = generate_invite_token()
            await self.db.flush()
            await self.db.refresh(existing)
            return existing

        invite = FamilyInvite(
            family_id=family.id,
            email=invite_data.email,
            token=generate_invite_token(),
            invited_by=inviter.id,
            role=invite_data.role,
            expires_at=datetime.now(UTC) + INVITE_TTL,
        )
        self.db.add(invite)
        await self.db.flush()
        await self.db.refresh(invite)
        return invite

    async def get_invite_by_id(self, invite_id: UUID) -> FamilyInvite | None:
        result = await self.db.execute(select(FamilyInvite).where(FamilyInvite.id == invite_id))
        return result.scalar_one_or_none()

    async def cancel_invite(self, invite: FamilyInvite) -> None:
        await self.db.delete(invite)
        await self.db.flush()

    async def get_invite_by_token(self, token: str) -> FamilyInvite | None:
        result = await self.db.execute(
            select(FamilyInvite)
            .where(
                FamilyInvite.token == token,
                FamilyInvite.accepted_at.is_(None),
                FamilyInvite.expires_at > datetime.now(UTC),
            )
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def accept_invite_by_token(self, invite: FamilyInvite, user: User) -> Family | None:
        invite.accepted_at = datetime.now(UTC)
        user.family_id = invite.family_id
        user.role = invite.role
        await self.db.flush()
        return await self.get_by_id(invite.family_id)

    async def get_pending_invites(self, family: Family) -> list[FamilyInvite]:
        result = await self.db.execute(
            select(FamilyInvite).where(
                FamilyInvite.family_id == family.id,
                FamilyInvite.accepted_at.is_(None),
                FamilyInvite.expires_at > datetime.now(UTC),
            )
        )
        return list(result.scalars().all())

    async def _same_family_member(self, viewer: User, member_id: UUID) -> User:
        member = (
            await self.db.scalar(select(User).where(User.id == member_id, User.is_active.is_(True)))
            if viewer.family_id
            else None
        )
        if member is None or member.family_id != viewer.family_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error_code": "NOT_IN_FAMILY", "message": "User is not in your family"},
            )
        return member

    async def member_wears(
        self, viewer: User, member_id: UUID, *, page: int, page_size: int
    ) -> tuple[list[FamilyFeedEntry], int]:
        """One entry per logged wear, newest day first, with the outfit's family ratings."""
        await self._same_family_member(viewer, member_id)
        wears_query = select(OutfitWear).where(OutfitWear.user_id == member_id)
        total = await self.db.scalar(select(func.count()).select_from(wears_query.subquery()))
        rows = list(
            await self.db.execute(
                select(OutfitWear, Outfit)
                .join(Outfit, Outfit.id == OutfitWear.outfit_id)
                .where(OutfitWear.user_id == member_id)
                .order_by(OutfitWear.local_date.desc(), OutfitWear.created_at.desc(), OutfitWear.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        wear_ids = [wear.id for wear, _ in rows]
        outfit_ids = list({outfit.id for _, outfit in rows})
        worn_items = await OutfitReadService(self.db)._worn_items(wear_ids)
        photos: dict[UUID, list[OutfitPhotoResponse]] = defaultdict(list)
        # Wear photos stay private to their owner; family viewers get none.
        for photo in await self.db.scalars(
            select(OutfitPhoto)
            .where(OutfitPhoto.wear_id.in_(wear_ids), OutfitPhoto.user_id == viewer.id)
            .order_by(OutfitPhoto.created_at, OutfitPhoto.id)
        ):
            photos[photo.wear_id].append(
                OutfitPhotoResponse(
                    id=photo.id,
                    wear_id=photo.wear_id,
                    urls=urls(photo.paths),
                    created_at=photo.created_at,
                )
            )
        ratings = await self.outfit_ratings(outfit_ids)
        occasions = await self._wear_occasions([wear for wear, _ in rows])
        entries = []
        for wear, outfit in rows:
            outfit_ratings = ratings[outfit.id]
            entries.append(
                FamilyFeedEntry(
                    wear_id=wear.id,
                    outfit_id=outfit.id,
                    local_date=wear.local_date,
                    name=outfit.name,
                    occasion=occasions.get(wear.id) or outfit.occasion,
                    items=worn_items[wear.id],
                    photos=photos[wear.id],
                    family_ratings=outfit_ratings,
                    family_rating_average=(
                        sum(rating.rating for rating in outfit_ratings) / len(outfit_ratings)
                        if outfit_ratings
                        else None
                    ),
                )
            )
        return entries, total or 0

    # A wear logged elsewhere (Studio) still links a matching open suggestion, so the suggestion's
    # occasion wins only when the worn copy shares the suggestion outfit's lineage root.
    async def _wear_occasions(self, wears: list[OutfitWear]) -> dict[UUID, str | None]:
        worn_copies: dict[UUID, tuple[UUID | None, str | None]] = {}
        for wear_id, copy_id, occasion in await self.db.execute(
            select(ItemHistory.outfit_wear_id, ItemHistory.outfit_id, ItemHistory.occasion).where(
                ItemHistory.outfit_wear_id.in_([wear.id for wear in wears])
            )
        ):
            if worn_copies.get(wear_id, (None, None))[1] is None:
                worn_copies[wear_id] = (copy_id, occasion)
        suggestions = {
            suggestion_id: (outfit_id, occasion)
            for suggestion_id, outfit_id, occasion in await self.db.execute(
                select(
                    OutfitSuggestion.id, OutfitSuggestion.outfit_id, OutfitSuggestion.occasion
                ).where(
                    OutfitSuggestion.id.in_(
                        {wear.suggestion_id for wear in wears if wear.suggestion_id}
                    )
                )
            )
        }
        roots = await self._lineage_roots(
            {copy_id for copy_id, _ in worn_copies.values() if copy_id}
            | {outfit_id for outfit_id, _ in suggestions.values() if outfit_id}
        )
        occasions: dict[UUID, str | None] = {}
        for wear in wears:
            copy_id, own_occasion = worn_copies.get(wear.id, (None, None))
            suggestion_outfit_id, suggestion_occasion = suggestions.get(
                wear.suggestion_id, (None, None)
            )
            from_suggestion = copy_id is None or (
                suggestion_outfit_id is not None
                and roots.get(copy_id) == roots.get(suggestion_outfit_id)
            )
            occasions[wear.id] = (
                suggestion_occasion or own_occasion
                if from_suggestion
                else own_occasion or suggestion_occasion
            )
        return occasions

    async def _lineage_roots(self, outfit_ids: set[UUID]) -> dict[UUID, UUID]:
        """Each outfit's lineage root, walked the way WearService._root walks it."""
        roots: dict[UUID, UUID] = {}
        walking = {outfit_id: outfit_id for outfit_id in outfit_ids}
        for _ in range(64):
            if not walking:
                break
            rows = {
                row.id: row
                for row in await self.db.execute(
                    select(
                        Outfit.id,
                        Outfit.cloned_from_outfit_id,
                        Outfit.replaces_outfit_id,
                        Outfit.source,
                        Outfit.scheduled_for,
                    ).where(Outfit.id.in_(set(walking.values())))
                )
            }
            next_walking = {}
            for start, current in walking.items():
                row = rows.get(current)
                parent = row and (row.cloned_from_outfit_id or row.replaces_outfit_id)
                template = (
                    row is not None
                    and row.source == OutfitSource.manual
                    and row.scheduled_for is None
                )
                if parent is None or template:
                    roots[start] = current
                else:
                    next_walking[start] = parent
            walking = next_walking
        roots.update(walking)
        return roots

    async def outfit_ratings(
        self, outfit_ids: list[UUID]
    ) -> dict[UUID, list[FamilyOutfitRatingResponse]]:
        """Family ratings per outfit; each person has one row per outfit, their newest."""
        ratings: dict[UUID, list[FamilyOutfitRatingResponse]] = defaultdict(list)
        for rating, rater in await self.db.execute(
            select(FamilyOutfitRating, User)
            .join(User, User.id == FamilyOutfitRating.user_id)
            .where(FamilyOutfitRating.outfit_id.in_(outfit_ids))
            .order_by(FamilyOutfitRating.updated_at.desc(), FamilyOutfitRating.id)
        ):
            ratings[rating.outfit_id].append(_rating_response(rating, rater))
        return ratings

    async def rate_outfit(
        self, viewer: User, outfit_id: UUID, rating: int, comment: str | None
    ) -> FamilyOutfitRatingResponse:
        """Set the viewer's rating on a family member's worn outfit; the caller commits."""
        outfit = await self.db.scalar(select(Outfit).where(Outfit.id == outfit_id))
        if outfit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")
        if outfit.user_id == viewer.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot rate your own outfit"
            )
        await self._same_family_member(viewer, outfit.user_id)
        worn = await self.db.scalar(
            select(OutfitWear.id).where(OutfitWear.outfit_id == outfit_id).limit(1)
        )
        if worn is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error_code": "OUTFIT_NOT_WORN", "message": "Outfit has no wear"},
            )
        values = {"rating": rating, "comment": comment, "updated_at": func.now()}
        rating_id = await self.db.scalar(
            insert(FamilyOutfitRating)
            .values(outfit_id=outfit_id, user_id=viewer.id, **values)
            .on_conflict_do_update(constraint="uq_family_outfit_rating_outfit_user", set_=values)
            .returning(FamilyOutfitRating.id)
        )
        row = await self.db.scalar(
            select(FamilyOutfitRating)
            .where(FamilyOutfitRating.id == rating_id)
            .execution_options(populate_existing=True)
        )
        return _rating_response(row, viewer)

    async def remove_rating(self, viewer: User, outfit_id: UUID) -> None:
        """Delete the viewer's own family rating on a member's outfit; the caller commits."""
        outfit = await self.db.scalar(select(Outfit).where(Outfit.id == outfit_id))
        if outfit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")
        await self._same_family_member(viewer, outfit.user_id)
        removed = await self.db.scalar(
            delete(FamilyOutfitRating)
            .where(
                FamilyOutfitRating.outfit_id == outfit_id,
                FamilyOutfitRating.user_id == viewer.id,
            )
            .returning(FamilyOutfitRating.id)
        )
        if removed is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rating not found")


def _rating_response(rating: FamilyOutfitRating, rater: User) -> FamilyOutfitRatingResponse:
    return FamilyOutfitRatingResponse(
        id=rating.id,
        user_id=rating.user_id,
        user_display_name=rater.display_name or rater.email,
        user_avatar_url=rater.avatar_url,
        rating=rating.rating,
        comment=rating.comment,
        created_at=rating.created_at,
        updated_at=rating.updated_at,
    )
