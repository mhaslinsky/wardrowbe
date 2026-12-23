import asyncio
import logging
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import case, or_, select

from app.config import get_settings
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitPhoto
from app.models.preview import preview_file_paths
from app.services.image_service import ALLOWED_EXTENSIONS
from app.services.outfit_tries import clear_try_mark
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
        await clear_try_mark(self.db, outfit)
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

    async def remove(self, outfit, photo_id):
        """Delete one photo of this outfit, and take it off the outfit's card."""
        photo = await self.db.scalar(
            select(OutfitPhoto)
            .where(
                OutfitPhoto.id == photo_id,
                OutfitPhoto.user_id == outfit.user_id,
                OutfitPhoto.outfit_id == outfit.id,
            )
            .with_for_update()
        )
        if photo is None:
            raise HTTPException(404, "Photo not found")
        if outfit.selfie_paths == photo.paths:
            outfit.selfie_paths = None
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
        paths = outfit.selfie_paths
        if paths:
            removed = await self._drop(outfit, OutfitPhoto.paths == paths)
            self.db.sync_session.info.setdefault("preview_cleanup", {}).update(
                {path: path for path in preview_file_paths(paths)}
            )
        outfit.selfie_paths = None
        await self.db.flush()
        await SuggestionService(self.db).keep_referenced_files(outfit.user_id)
        return removed

    async def _drop(self, outfit, condition):
        """Delete this outfit's matching photo rows; another outfit's row is never touched."""
        query = select(OutfitPhoto).where(OutfitPhoto.outfit_id == outfit.id, condition)
        removed = list(await self.db.scalars(query.with_for_update()))
        for photo in removed:
            await self.db.delete(photo)
        self._forget(removed)
        return removed

    async def show_newest(self, outfit):
        """Put the outfit's newest remaining photo on its card, unless the preview is chosen."""
        if outfit.card_image_choice == "preview":
            return
        outfit.selfie_paths = await self.db.scalar(
            select(OutfitPhoto.paths)
            .where(OutfitPhoto.outfit_id == outfit.id)
            .order_by(OutfitPhoto.created_at.desc(), OutfitPhoto.id.desc())
            .limit(1)
        )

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
            if wear is not None:
                # Another wear's photo stays; only this wear's own one is replaced.
                await self._drop(outfit, OutfitPhoto.wear_id == wear.id)
                outfit_id, wear_id = wear.outfit_id, wear.id
            else:
                # Replacing a wear's photo keeps it on that wear in History.
                replaced = await self.clear(outfit)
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
            await SuggestionService(self.db).keep_referenced_files(outfit.user_id)
            return paths
        except BaseException:
            await self.db.rollback()
            try:
                paths = await pending
            except BaseException:
                logger.warning("Outfit photo storage failed")
            delete_preview_files(paths)
            raise
