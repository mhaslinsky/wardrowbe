import asyncio

from app.models.item import ClothingItem, ItemStatus
from app.services.image_service import ImageService
from app.services.photo_redraw_service import PHOTO_FIELDS, swap_photo
from app.workers.db import get_db_session
from app.workers.image_job import run_image_job


async def remove_item_background_job(
    ctx: dict, item_id: str, bg_color_hex: str | None, *, final_status: str = ItemStatus.ready
) -> dict:
    bg_color = None
    if bg_color_hex:
        hex_color = bg_color_hex.lstrip("#")
        bg_color = tuple(int(hex_color[i : i + 2], 16) for i in (0, 2, 4))

    async def remove(item: ClothingItem, created: dict[str, str]) -> dict[str, str]:
        out = await asyncio.to_thread(
            ImageService().remove_background,
            item.image_path,
            bg_color,
            {field: getattr(item, field) for field in PHOTO_FIELDS},
            item.original_image_path,
        )
        replaced = swap_photo(item, out, created)
        item.original_image_path = out["original_backup_path"]
        return replaced

    return await run_image_job(
        get_db_session(ctx), ctx, item_id, final_status, "Background removal", remove
    )
