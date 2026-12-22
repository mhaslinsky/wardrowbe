import asyncio
import logging
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import case, or_, select

from app.config import get_settings
from app.models.item import ItemHistory
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitPhoto, OutfitWear
from app.models.preview import preview_file_paths
from app.services.image_service import ALLOWED_EXTENSIONS
from app.services.outfit_rating_service import OutfitRatingService
from app.services.preview_service import PreviewService, delete_preview_files, store_photo, urls
from app.services.suggestion_service import SuggestionService
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit

logger = logging.getLogger(__name__)


def photo_fields(outfit, preview_paths=None):
    photo = urls(outfit.selfie_paths) if outfit.selfie_paths else None
    choice = outfit.card_image_choice or "automatic"
    selected = (
        urls(preview_paths)
        if choice == "preview" and preview_paths
        else photo
        if choice != "preview"
        else None
    )
    return {
        "selfie_photo": photo,
        "card_image_choice": choice,
        "card_image_url": (selected.get("medium_url") or selected.get("image_url"))
        if selected
        else None,
    }


async def read_photo(image: UploadFile):
    from app.api.selfie import _validate_photo

    try:
        data = await read_upload_within_limit(image, 20)
    except UploadTooLargeError:
        raise HTTPException(413, "Photo is too large") from None
    if Path(image.filename or "").suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Unsupported image format")
    await asyncio.to_thread(
        _validate_photo, data, image.content_type, get_settings().max_image_megapixels
    )
    return data


class OutfitPhotoService:
    def __init__(self, db):
        self.db = db

    async def owned(self, outfit_id, user_id):
        await PreviewService(self.db).lock_user(user_id)
        outfit = await self.db.scalar(
            select(Outfit)
            .where(Outfit.id == outfit_id, Outfit.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if outfit is None:
            raise HTTPException(404, "Outfit not found")
        return outfit

    async def response(self, outfit):
        from app.models.preview import OutfitPreview

        preview = (
            await self.db.get(OutfitPreview, outfit.id)
            if outfit.card_image_choice == "preview"
            else None
        )
        return photo_fields(outfit, preview.paths if preview else None)

    def _card_match(self, outfit):
        """Rows owned by the outfit, plus the row its legacy card photo mirrors."""
        owned = OutfitPhoto.outfit_id == outfit.id
        if not outfit.selfie_paths:
            return owned, None
        mirrored = OutfitPhoto.paths == outfit.selfie_paths
        return or_(owned, mirrored), mirrored

    async def card_photo(self, outfit):
        """The photo shown beside the outfit: its mirrored card photo, else its newest photo."""
        match, mirrored = self._card_match(outfit)
        query = select(OutfitPhoto).where(OutfitPhoto.user_id == outfit.user_id, match)
        if mirrored is not None:
            query = query.order_by(case((mirrored, 0), else_=1))
        return await self.db.scalar(
            query.order_by(OutfitPhoto.created_at.desc(), OutfitPhoto.id.desc()).limit(1)
        )

    async def wear_on(self, user_id, local_date):
        return await self.db.scalar(
            select(OutfitWear).where(
                OutfitWear.user_id == user_id, OutfitWear.local_date == local_date
            )
        )

    async def owner_of_copy(self, outfit):
        """The record ID and wear an unkeyed copy stands for, or None for any other outfit."""
        record = await OutfitRatingService(self.db).record_for(outfit)
        if record.id == outfit.id:
            return None
        wear = await self.db.scalar(
            select(OutfitWear)
            .join(ItemHistory, ItemHistory.outfit_wear_id == OutfitWear.id)
            .where(ItemHistory.outfit_id == outfit.id, OutfitWear.outfit_id == record.id)
            .order_by(OutfitWear.local_date.desc())
            .limit(1)
        )
        return record.id, wear

    async def remove(self, outfit, photo_id):
        """Delete one photo of this outfit or its copies, and take it off their cards."""
        photo = await self.db.scalar(
            select(OutfitPhoto)
            .where(OutfitPhoto.id == photo_id, OutfitPhoto.user_id == outfit.user_id)
            .with_for_update()
        )
        if photo is not None and photo.outfit_id != outfit.id:
            holder = await self.db.get(Outfit, photo.outfit_id)
            owner = await self.owner_of_copy(holder) if holder.identity_key is None else None
            if owner is None or owner[0] != outfit.id:
                photo = None
        if photo is None:
            raise HTTPException(404, "Photo not found")
        mirrors = await self.db.scalars(
            select(Outfit).where(
                Outfit.user_id == outfit.user_id, Outfit.selfie_paths == photo.paths
            )
        )
        for mirror in list(mirrors):
            if mirror.id != outfit.id:
                # A copy since edited to other pieces belongs elsewhere and keeps its picture.
                owner = await self.owner_of_copy(mirror) if mirror.identity_key is None else None
                if owner is None or owner[0] != outfit.id:
                    continue
            mirror.selfie_paths = None
        await self.db.delete(photo)
        await self.db.flush()
        self._forget([photo])
        await SuggestionService(self.db).keep_referenced_files(outfit.user_id)

    def _forget(self, photos):
        cleanup = self.db.sync_session.info.setdefault("preview_cleanup", {})
        for photo in photos:
            cleanup.update({path: path for path in preview_file_paths(photo.paths)})

    async def _mirroring(self, outfit, paths):
        return await self.db.scalar(
            select(Outfit.id)
            .where(
                Outfit.user_id == outfit.user_id,
                Outfit.id != outfit.id,
                Outfit.selfie_paths == paths,
            )
            .limit(1)
        )

    async def _delete(self, outfit, query):
        """Delete rows and files; a row another outfit's card still shows moves to that outfit."""
        removed = []
        for photo in list(await self.db.scalars(query.with_for_update())):
            holder = await self._mirroring(outfit, photo.paths)
            if holder is None:
                await self.db.delete(photo)
                removed.append(photo)
            else:
                photo.outfit_id, photo.wear_id = holder, None
        self._forget(removed)
        return removed

    async def clear(self, outfit):
        """Delete the outfit's card photo row and file, leaving its other photos."""
        removed = []
        if outfit.selfie_paths:
            removed = await self._delete(
                outfit,
                select(OutfitPhoto).where(
                    OutfitPhoto.user_id == outfit.user_id,
                    OutfitPhoto.paths == outfit.selfie_paths,
                ),
            )
            if await self._mirroring(outfit, outfit.selfie_paths) is None:
                self.db.sync_session.info.setdefault("preview_cleanup", {}).update(
                    {path: path for path in preview_file_paths(outfit.selfie_paths)}
                )
        outfit.selfie_paths = None
        return removed

    async def delete_for_outfit(self, outfit):
        """Delete the photo rows of an outfit being deleted; files go after commit."""
        await self._delete(outfit, select(OutfitPhoto).where(OutfitPhoto.outfit_id == outfit.id))
        if outfit.selfie_paths:
            self.db.sync_session.info.setdefault("preview_cleanup", {}).update(
                {path: path for path in preview_file_paths(outfit.selfie_paths)}
            )
        outfit.selfie_paths = None

    async def save(self, outfit, data, filename, *, wear=None):
        """Store a photo for the outfit, or for a wear when given, and make it the card photo."""
        pending = asyncio.create_task(
            asyncio.to_thread(store_photo, outfit.user_id, data, filename)
        )
        paths = {}
        try:
            paths = await asyncio.shield(pending)
            replaced = await self.clear(outfit)
            owner = None
            if wear is None and outfit.identity_key is None:
                owner = await self.owner_of_copy(outfit)
            if wear is not None:
                outfit_id, wear_id = wear.outfit_id, wear.id
            elif owner is not None:
                outfit_id, wear_id = owner[0], owner[1].id if owner[1] else None
            else:
                # Replacing a wear's photo keeps it on that wear in History.
                worn = next((photo for photo in replaced if photo.wear_id is not None), None)
                outfit_id, wear_id = (worn.outfit_id, worn.wear_id) if worn else (outfit.id, None)
            self.db.add(
                OutfitPhoto(
                    outfit_id=outfit_id, user_id=outfit.user_id, wear_id=wear_id, paths=paths
                )
            )
            # The legacy card reads selfie_paths until the frontend moves (3.24) and 4.15
            # drops the column.
            outfit.selfie_paths = paths
            await self.db.flush()
            return paths
        except BaseException:
            await self.db.rollback()
            try:
                paths = await pending
            except BaseException:
                logger.warning("Outfit photo storage failed")
            delete_preview_files(paths)
            raise
