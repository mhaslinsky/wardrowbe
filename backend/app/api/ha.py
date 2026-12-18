"""Home Assistant actions: log today's scheduled outfit as worn, mark laundry done, and read
today's outfit with its item thumbnails for the wall tablets.

HA reaches only these routes, authenticated by a shared token, so it never holds an identity that
could edit or delete the catalog (PER-160).
"""

import base64
import hmac
import logging
from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import DbSession
from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import LIVE_OUTFIT_STATUSES, Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.image_service import IMAGE_MIME_TYPES, ImageService
from app.services.item_service import ItemService
from app.services.learning_service import LearningService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import AlreadyThis, DayLogged, WearService, map_wear_error, wear_http
from app.utils.garment_vocabulary import types_for_role
from app.utils.timezone import get_user_today
from app.utils.washing import never_washed

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/ha", tags=["home-assistant"])

FOOTWEAR_TYPES = frozenset(types_for_role("footwear"))
TODAY_ITEM_LIMIT = 6


def _error(status_code: int, error: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"ok": False, "error": error})


def _token_ok(request: Request) -> bool:
    return _matches_token(request.headers.get("x-ha-token"))


def _matches_token(supplied: str | None) -> bool:
    expected = settings.wardrowbe_ha_token
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())


# HA's generic camera can send only basic auth, so the thumbnail route also takes the same
# shared token as the basic-auth password. It is still a header secret, never a signed link (PER-263).
def _basic_password(request: Request) -> str | None:
    scheme, _, encoded = (request.headers.get("authorization") or "").partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        password = base64.b64decode(encoded, validate=True).partition(b":")[2].decode()
    except ValueError:
        return None
    return password or None


async def _ha_user(db: DbSession) -> User | None:
    result = await db.execute(select(User).where(User.email == settings.ha_user_email))
    return result.scalar_one_or_none()


async def _todays_record(
    db: DbSession, user: User, today: date
) -> OutfitWear | OutfitSuggestion | None:
    wear = await db.scalar(
        select(OutfitWear)
        .join(Outfit, Outfit.id == OutfitWear.outfit_id)
        .where(
            OutfitWear.user_id == user.id, OutfitWear.local_date == today, Outfit.user_id == user.id
        )
        .order_by(Outfit.created_at.desc(), Outfit.id.desc())
        .limit(1)
    )
    if wear is not None:
        return wear
    suggestions = await SuggestionService(db).open_for_home_assistant(user, today)
    return next(iter(suggestions), None)


def _proposed_item_ids(suggestion: OutfitSuggestion) -> list[UUID]:
    return [
        UUID(item["item_id"])
        for item in sorted(suggestion.proposed_items, key=lambda item: item["position"])
    ]


@router.post("/wore-today")
@wear_http(ha=True)
async def wore_today(request: Request, db: DbSession) -> JSONResponse:
    wear_service = WearService(db)
    await wear_service.begin(ha_email=settings.ha_user_email, authorized=_token_ok(request))
    user = await _ha_user(db)
    if user is None:
        raise HTTPException(404, detail="user_not_found")
    today = get_user_today(user)
    record = await _todays_record(db, user, today)
    if isinstance(record, OutfitWear):
        return map_wear_error(DayLogged([record.outfit_id]), ha=True, worn_on=today)
    if record is None:
        return _error(status.HTTP_404_NOT_FOUND, "no_outfit_today")
    remaining_ids = set(
        await db.scalars(
            select(ClothingItem.id).where(ClothingItem.id.in_(_proposed_item_ids(record)))
        )
    )
    scheduled = await db.scalars(
        select(Outfit)
        .where(
            Outfit.user_id == user.id,
            Outfit.source == OutfitSource.scheduled,
            Outfit.scheduled_for == today,
            Outfit.status.in_(LIVE_OUTFIT_STATUSES),
        )
        .options(selectinload(Outfit.items))
        .execution_options(populate_existing=True)
        .order_by(Outfit.created_at.desc(), Outfit.id.desc())
    )
    outfit = next(
        (
            candidate
            for candidate in scheduled
            if {item.item_id for item in candidate.items} == remaining_ids
        ),
        None,
    )
    if outfit is None:
        return _error(status.HTTP_404_NOT_FOUND, "no_outfit_today")
    result = await wear_service.log_worn(user, outfit, today, caller="ha")
    if isinstance(result, DayLogged):
        await db.commit()
        return map_wear_error(result, ha=True, worn_on=today)
    outfit = result.outfit
    outfit_id = outfit.id
    if result.wear_id is not None:
        outfit_id = (
            await db.execute(select(OutfitWear.outfit_id).where(OutfitWear.id == result.wear_id))
        ).scalar_one()
    await db.commit()

    if not isinstance(result, AlreadyThis):
        try:
            await LearningService(db).process_feedback(outfit.id, user.id)
        except Exception:
            logger.exception("learning process_feedback failed for outfit %s", outfit.id)

    return JSONResponse(
        {
            "ok": True,
            "outfit_id": str(outfit_id),
            "date": today.isoformat(),
            "already_logged": isinstance(result, AlreadyThis),
        }
    )


async def _todays_items(
    db: DbSession, user: User, record: OutfitWear | OutfitSuggestion | None
) -> list[ClothingItem]:
    if record is None:
        return []
    if isinstance(record, OutfitSuggestion):
        item_ids = _proposed_item_ids(record)
    else:
        worn_items = await db.scalars(
            select(ItemHistory.item_id)
            .outerjoin(
                OutfitItem,
                (OutfitItem.outfit_id == ItemHistory.outfit_id)
                & (OutfitItem.item_id == ItemHistory.item_id),
            )
            .where(ItemHistory.outfit_wear_id == record.id)
            .order_by(OutfitItem.position.nulls_last(), ItemHistory.created_at, ItemHistory.item_id)
        )
        item_ids = list(dict.fromkeys(worn_items))
        if not item_ids:
            item_ids = list(
                await db.scalars(
                    select(OutfitItem.item_id)
                    .where(OutfitItem.outfit_id == record.outfit_id)
                    .order_by(OutfitItem.position, OutfitItem.item_id)
                )
            )
    items = await db.scalars(
        select(ClothingItem).where(ClothingItem.user_id == user.id, ClothingItem.id.in_(item_ids))
    )
    owned = {item.id: item for item in items}
    return [owned[item_id] for item_id in item_ids if item_id in owned][:TODAY_ITEM_LIMIT]


def _item_label(item: ClothingItem) -> str:
    if item.name and item.name.strip():
        return item.name.strip()
    return " ".join(part for part in (item.primary_color, item.type) if part)


@router.get("/today")
async def today_outfit(request: Request, db: DbSession) -> JSONResponse:
    if not _token_ok(request):
        return _error(status.HTTP_401_UNAUTHORIZED, "unauthorized")
    user = await _ha_user(db)
    if user is None:
        return _error(status.HTTP_404_NOT_FOUND, "user_not_found")
    today = get_user_today(user)
    record = await _todays_record(db, user, today)
    items = await _todays_items(db, user, record)
    if isinstance(record, OutfitSuggestion):
        await SuggestionService(db).mark_viewed(user.id, [record.id])
        await db.commit()
    return JSONResponse(
        {
            "ok": True,
            "date": today.isoformat(),
            "outfit_id": str(record.outfit_id) if record is not None else None,
            "items": [
                {
                    "id": str(item.id),
                    "name": _item_label(item),
                    "has_photo": bool(item.thumbnail_path),
                }
                for item in items
            ],
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/items/{item_id}/thumbnail")
async def today_item_thumbnail(item_id: UUID, request: Request, db: DbSession) -> Response:
    if not (_token_ok(request) or _matches_token(_basic_password(request))):
        return _error(status.HTTP_401_UNAUTHORIZED, "unauthorized")
    user = await _ha_user(db)
    if user is None:
        return _error(status.HTTP_404_NOT_FOUND, "user_not_found")
    record = await _todays_record(db, user, get_user_today(user))
    items = await _todays_items(db, user, record)
    item = next((candidate for candidate in items if candidate.id == item_id), None)
    if item is None:
        return _error(status.HTTP_404_NOT_FOUND, "not_in_todays_outfit")
    if not item.thumbnail_path:
        return _error(status.HTTP_404_NOT_FOUND, "no_photo")
    image_service = ImageService()
    image_path = image_service.get_image_path(item.thumbnail_path)
    if not image_path.resolve().is_relative_to(image_service.storage_path.resolve()):
        return _error(status.HTTP_404_NOT_FOUND, "no_photo")
    if not image_path.is_file():
        return _error(status.HTTP_404_NOT_FOUND, "no_photo")
    return FileResponse(
        path=str(image_path),
        media_type=IMAGE_MIME_TYPES.get(image_path.suffix.lower(), "image/jpeg"),
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/laundry-done")
async def laundry_done(request: Request, db: DbSession) -> JSONResponse:
    if not _token_ok(request):
        return _error(status.HTTP_401_UNAUTHORIZED, "unauthorized")
    user = await _ha_user(db)
    if user is None:
        return _error(status.HTTP_404_NOT_FOUND, "user_not_found")

    # A concurrent call waits on these row locks, then rechecks the dirty state and washes nothing.
    result = await db.execute(
        select(ClothingItem)
        .where(
            owned_item(),
            ClothingItem.user_id == user.id,
            ClothingItem.is_archived.is_(False),
            or_(
                ClothingItem.needs_wash.is_(True),
                ClothingItem.clean_count < ClothingItem.quantity,
            ),
            ClothingItem.type.not_in(FOOTWEAR_TYPES),
            ~never_washed(ClothingItem),
        )
        .order_by(ClothingItem.id)
        .with_for_update()
    )
    items = list(result.scalars().all())
    today = get_user_today(user)
    item_service = ItemService(db)
    for item in items:
        await item_service.log_wash(item=item, washed_at=today)
    await db.commit()
    return JSONResponse({"ok": True, "washed": len(items)})
