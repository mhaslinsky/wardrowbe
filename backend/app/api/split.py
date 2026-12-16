import asyncio
import logging
from typing import Annotated
from uuid import UUID

from arq import create_pool
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.api.items import _refuse_archived, _refuse_during_image_job
from app.config import get_settings
from app.database import DbSession
from app.models.considering import owned_item
from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.models.user import User
from app.schemas.item import ItemCreate
from app.services import photo_redraw_service as photos
from app.services.ai_service import AIDisabledError, AIService, require_internal_ai
from app.services.ai_telemetry_service import CallContext
from app.services.image_service import ImageService
from app.services.item_service import ItemService
from app.utils.auth import get_current_user
from app.utils.rate_limit import rate_limit_by_user
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/items", tags=["Items"])

MAX_SPLIT_BOXES = 8
MIN_BOX_SIDE = 0.02
SPLIT_ARCHIVE_REASON = "split"


class GarmentBox(BaseModel):
    """A box as fractions (0-1) of the photo's width and height."""

    left: float = Field(ge=0, lt=1)
    top: float = Field(ge=0, lt=1)
    width: float = Field(ge=MIN_BOX_SIDE, le=1)
    height: float = Field(ge=MIN_BOX_SIDE, le=1)

    @model_validator(mode="after")
    def _inside_the_photo(self) -> "GarmentBox":
        # A hair over 1 is rounding from a drag handle at the photo's edge, not a real overflow.
        if self.left + self.width > 1.001 or self.top + self.height > 1.001:
            raise ValueError("The box extends outside the photo")
        return self


class DetectedGarmentResponse(GarmentBox):
    type: str
    colors: list[str] = []


class DetectGarmentsResponse(BaseModel):
    garments: list[DetectedGarmentResponse]


class SplitRequest(BaseModel):
    boxes: list[GarmentBox] = Field(min_length=1, max_length=MAX_SPLIT_BOXES)


class SplitResponse(BaseModel):
    source_id: UUID
    item_ids: list[UUID]


def _image_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")


async def _splittable_source(
    db: DbSession, item_id: UUID, user: User, *, lock: bool
) -> ClothingItem:
    """Load an owned item whose photo can be split, or refuse it.

    With `lock`, the row stays locked until the caller commits, so a second split of the
    same photo waits and then sees it archived, and no image job can rewrite it mid-crop.
    """
    source = await ItemService(db).get_by_id(item_id, user.id)
    owned = await db.scalar(select(owned_item(ClothingItem.id)).where(ClothingItem.id == item_id))
    if source is None or not owned:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    if lock:
        source = await photos.lock_photo(db, source)
    _refuse_archived(source)
    _refuse_during_image_job(source)
    if not source.image_path or not ImageService().get_image_path(source.image_path).is_file():
        raise _image_not_found()
    return source


@router.post("/{item_id}/detect-garments", response_model=DetectGarmentsResponse)
async def detect_garments(
    item_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DetectGarmentsResponse:
    """Find the garments in an item's photo and where they are. Writes nothing."""
    item = await _splittable_source(db, item_id, current_user, lock=False)
    try:
        require_internal_ai("vision")
    except AIDisabledError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI vision is disabled",
        ) from error
    await rate_limit_by_user(current_user.id, "detect-garments", max_requests=10, window_seconds=60)

    image_path = ImageService().get_image_path(item.image_path)

    ai_endpoints = (
        await db.execute(
            select(UserPreference.ai_endpoints).where(UserPreference.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    try:
        garments = await AIService(
            endpoints=ai_endpoints,
            telemetry=CallContext(current_user.id, "garment_detection", "item", item_id),
        ).detect_garments(image_path)
    except Exception as error:
        logger.error(f"Garment detection failed for item {item_id}: {error}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The AI service could not be reached",
        ) from error

    return DetectGarmentsResponse(
        garments=[
            DetectedGarmentResponse(
                type=garment.type,
                colors=garment.colors,
                left=garment.left,
                top=garment.top,
                width=garment.width,
                height=garment.height,
            )
            for garment in garments
        ]
    )


@router.post("/{item_id}/split", response_model=SplitResponse, status_code=status.HTTP_201_CREATED)
async def split_item(
    item_id: UUID,
    body: SplitRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> SplitResponse:
    """Make one new item from each box on an item's photo, then archive the original.

    All or nothing: if any crop fails, the crops already stored are removed and nothing changes.
    The original is archived and hidden, never deleted. Crops skip the duplicate check, since
    garments that look alike (a white tee and a cream one) are the point.
    """
    # Each box becomes an upload, so a split obeys the bulk-upload cap.
    upload_cap = get_settings().max_bulk_upload_count
    if len(body.boxes) > upload_cap:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {upload_cap} images per bulk upload",
        )
    await rate_limit_by_user(current_user.id, "split", max_requests=5, window_seconds=60)
    source = await _splittable_source(db, item_id, current_user, lock=True)
    item_service = ItemService(db)
    image_service = ImageService()

    stored: list[dict[str, str]] = []
    created: list[ClothingItem] = []
    try:
        for box in body.boxes:
            try:
                crop = await asyncio.to_thread(
                    image_service.crop_to_jpeg,
                    source.image_path,
                    box.left,
                    box.top,
                    box.width,
                    box.height,
                )
                paths = await image_service.process_and_store(
                    user_id=current_user.id, image_data=crop, original_filename="split.jpg"
                )
            except ValueError as error:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
                ) from error
            stored.append(paths)
            created.append(
                await item_service.create(
                    user_id=current_user.id,
                    item_data=ItemCreate(type="unknown"),
                    image_paths=paths,
                )
            )
        await item_service.archive(source, SPLIT_ARCHIVE_REASON)
        await db.commit()
    except Exception:
        await db.rollback()
        for paths in stored:
            image_service.delete_images(paths)
        raise

    await _start_tagging(db, item_service, image_service, created)
    return SplitResponse(source_id=source.id, item_ids=[item.id for item in created])


async def _start_tagging(
    db: DbSession,
    item_service: ItemService,
    image_service: ImageService,
    items: list[ClothingItem],
) -> None:
    """Queue normal AI tagging for each new item (or mark them ready when AI vision is off)."""
    if not settings.effective_ai_vision_enabled:
        for item in items:
            await item_service.mark_pending(item, set_ready=True)
        await db.commit()
        return

    try:
        redis = await create_pool(get_redis_settings())
    except Exception as error:
        logger.error(f"Failed to connect to Redis to tag split items: {error}")
        return
    try:
        for item in items:
            try:
                job = await redis.enqueue_job(
                    "tag_item_image",
                    str(item.id),
                    str(image_service.get_image_path(item.image_path)),
                    _queue_name=TAGGING_QUEUE,
                )
                item.ai_job_id = job.job_id
                await db.commit()
            except Exception as error:
                logger.error(f"Failed to queue tagging for split item {item.id}: {error}")
    finally:
        await redis.aclose()
