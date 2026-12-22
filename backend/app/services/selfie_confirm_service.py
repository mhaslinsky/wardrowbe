import hashlib
from functools import partial
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item, owned_outfit
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.models.selfie_confirm import SelfieConfirm
from app.models.user import User
from app.services.studio_service import StudioService, load_full_outfit
from app.services.wear_service import (
    Created,
    ItemOwnershipError,
    WearService,
    require_wear,
)
from app.utils.timezone import get_user_today


class SelfieConfirmService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def confirm(
        self, user: User, request_id: UUID, item_ids: list[UUID]
    ) -> tuple[Outfit, bool]:
        await WearService(self.db).begin(user)
        if not item_ids or len(item_ids) != len(set(item_ids)):
            raise HTTPException(422, detail="Choose unique items")
        payload_hash = hashlib.sha256(
            ",".join(sorted(str(item_id) for item_id in item_ids)).encode()
        ).hexdigest()
        previous = await self.db.scalar(
            select(SelfieConfirm).where(
                SelfieConfirm.user_id == user.id, SelfieConfirm.request_id == request_id
            )
        )
        if previous is not None:
            if previous.payload_hash != payload_hash:
                raise HTTPException(409, detail={"error_code": "REQUEST_REUSED"})
            deleted_result = HTTPException(
                410,
                detail={
                    "error_code": "CONFIRM_RESULT_DELETED",
                    "worn_on": previous.worn_on.isoformat(),
                },
            )
            if previous.outfit_id is None:
                raise deleted_result
            try:
                return await load_full_outfit(self.db, previous.outfit_id), False
            except NoResultFound:
                # Deletion can commit after the request lookup.
                raise deleted_result from None

        available = await self.db.scalars(
            select(ClothingItem.id).where(
                ClothingItem.id.in_(item_ids),
                ClothingItem.user_id == user.id,
                ClothingItem.status == ItemStatus.ready,
                owned_item(),
                ClothingItem.is_archived.is_(False),
            )
        )
        if set(available) != set(item_ids):
            raise ItemOwnershipError("Items are unavailable")
        worn_on = get_user_today(user)
        new_outfit_id = uuid4()
        create_source = partial(
            StudioService(self.db).create_from_scratch,
            user=user,
            item_ids=item_ids,
            occasion="casual",
            name=None,
            scheduled_for=worn_on,
            mark_worn=False,
            source_item_id=None,
            outfit_id=new_outfit_id,
        )
        source = await create_source(keyed=True)
        # A match holding a piece that is not owned cannot be copied from. It keeps its
        # pieces, and the wear reaches it through a row of what was worn.
        if not await self.db.scalar(
            select(Outfit.id).where(Outfit.id == source.id, owned_outfit())
        ):
            source = await create_source()
        result = await WearService(self.db).log_worn(
            user,
            source,
            worn_on,
            item_ids,
            caller="studio",
            # The photo shows what was worn, so it is not a change to the matched outfit.
            baseline_item_ids=item_ids,
        )
        outfit = require_wear(result)
        if source.id == new_outfit_id and outfit.id != new_outfit_id:
            # These pieces were already worn today on a row without a key.
            await self.db.delete(source)
        self.db.add(
            SelfieConfirm(
                user_id=user.id,
                request_id=request_id,
                payload_hash=payload_hash,
                worn_on=worn_on,
                outfit_id=outfit.id,
            )
        )
        await self.db.flush()
        return await load_full_outfit(self.db, outfit.id), isinstance(result, Created)
