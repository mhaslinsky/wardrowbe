import asyncio

from app.models.item import ClothingItem, ItemStatus
from app.services.image_service import ImageService
from app.services.photo_redraw_service import PHOTO_FIELDS
from app.workers.db import get_db_session
from app.workers.image_job import run_image_job


async def rotate_item_image_job(
    ctx: dict, item_id: str, direction: str, *, final_status: str = ItemStatus.ready
) -> dict:
    """Rotate fresh photo copies and commit their paths."""

    async def rotate(item: ClothingItem, _created: dict[str, str]) -> None:
        await asyncio.to_thread(
            ImageService().rotate_image,
            item.image_path,
            direction,
            {field: getattr(item, field) for field in PHOTO_FIELDS},
        )

    return await run_image_job(
        get_db_session(ctx), ctx, item_id, final_status, "Rotation", rotate, fresh_copy=True
    )
