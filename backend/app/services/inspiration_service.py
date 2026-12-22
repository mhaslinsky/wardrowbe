import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from PIL import ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import InspirationImport, ProposedItem
from app.models.user import User
from app.services.ai_service import AIService, require_internal_ai
from app.services.ai_telemetry_service import CallContext
from app.services.image_service import ImageService
from app.services.item_scorer import get_season, score_items
from app.services.preference_service import PreferenceService
from app.services.recommendation_service import RecommendationService
from app.services.studio_service import validate_item_ownership
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.services.weather_service import wearing_hours
from app.utils.clothing import canonical_item_order, repair_top_layers
from app.utils.garment_vocabulary import ITEM_ROLE, TYPES, is_suggestion_type
from app.utils.photo_urls import image_url
from app.utils.prompts import load_prompt
from app.utils.timezone import get_user_today


def inspiration_created(*, legacy_only: bool = False):
    original_import = select(InspirationImport.id).where(InspirationImport.id == Outfit.id).exists()
    legacy_payload = func.coalesce(Outfit.ai_raw_response.has_key("inspiration"), False)
    if legacy_only:
        return legacy_payload & ~original_import
    created_by_inspiration = func.coalesce(
        Outfit.source_payload["created_by"].astext == "inspiration", False
    )
    return original_import | legacy_payload | created_by_inspiration


def inspiration_image_path(user_id: UUID, import_id: UUID) -> str:
    """Where an import's photo lives, relative to the storage root."""
    return f"inspiration/{user_id}/{import_id}.jpg"


class InspirationSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = Field(min_length=1, max_length=50)
    color: str = Field(min_length=1, max_length=50)
    fit: str = Field(min_length=1, max_length=50)
    pattern: str = Field(min_length=1, max_length=50)
    item_id: UUID | None
    match_strength: float = Field(ge=0, le=1, allow_inf_nan=False)
    no_match: bool = False


class InspirationAnalysis(BaseModel):
    slots: list[InspirationSlot] = Field(min_length=1, max_length=20)
    allowed_item_ids: list[UUID]


def parse_analysis(text: str) -> InspirationAnalysis:
    clean = text.strip()
    if clean.startswith("```") and clean.endswith("```"):
        clean = clean.partition("\n")[2].rsplit("```", 1)[0]
    return InspirationAnalysis.model_validate_json(clean)


def match_slots(
    analysis: InspirationAnalysis, candidates: list[ClothingItem]
) -> tuple[list[InspirationSlot], list[UUID]]:
    available = {
        item.id: item
        for item in candidates
        if item.id in analysis.allowed_item_ids and is_suggestion_type(item.type)
    }
    selected = []
    for slot in analysis.slots:
        slot.type = slot.type.strip().lower()
        item = available.get(slot.item_id)
        if (
            slot.no_match
            or item is None
            or slot.match_strength < 0.5
            or slot.item_id in selected
            or ITEM_ROLE.get(slot.type) is None
            or ITEM_ROLE.get(slot.type) != ITEM_ROLE.get(item.type.strip().lower())
        ):
            slot.item_id, slot.match_strength, slot.no_match = None, 0, True
        else:
            selected.append(item.id)
            slot.no_match = False
    types = {item.id: item.type.strip().lower() for item in available.values()}
    subtypes = {item.id: item.subtype for item in available.values()}
    repaired = repair_top_layers(selected, list(available), types, subtypes)
    for slot in analysis.slots:
        if slot.item_id and slot.item_id not in repaired:
            slot.item_id, slot.match_strength, slot.no_match = None, 0, True
    return analysis.slots, canonical_item_order(repaired, types)


class InspirationService:
    def __init__(self, db: AsyncSession):
        self.db = db

    def image_path(self, user_id: UUID, import_id: UUID) -> Path:
        return ImageService().get_image_path(inspiration_image_path(user_id, import_id))

    def cleanup_image(self, outfit: Outfit) -> None:
        if (outfit.ai_raw_response or {}).get("inspiration"):
            self.image_path(outfit.user_id, outfit.id).unlink(missing_ok=True)

    async def find(
        self, user_id: UUID | None, outfit_id: UUID, *, for_update: bool = False
    ) -> Outfit | None:
        query = select(Outfit).where(Outfit.id == outfit_id, inspiration_created(legacy_only=True))
        if user_id is not None:
            query = query.where(Outfit.user_id == user_id)
        if for_update:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.db.scalar(query)

    def response(self, look: InspirationImport | Outfit) -> dict:
        if isinstance(look, InspirationImport):
            data, outfit_id = look.payload, look.outfit_id
        else:
            data, outfit_id = look.ai_raw_response["inspiration"], look.id
        photo_url = f"/photos/inspiration/{look.id}/image"
        items = [{**item, "image_url": image_url(item["image_path"])} for item in data["items"]]
        return {
            **data,
            "id": str(look.id),
            "outfit_id": str(outfit_id) if outfit_id else None,
            "items": items,
            "image_url": photo_url,
        }

    async def list_looks(self, user_id: UUID) -> list[dict]:
        imports = await self.db.scalars(
            select(InspirationImport)
            .where(InspirationImport.user_id == user_id)
            .order_by(InspirationImport.created_at.desc(), InspirationImport.id.desc())
            .limit(50)
        )
        legacy = await self.db.scalars(
            select(Outfit)
            .where(
                Outfit.user_id == user_id,
                inspiration_created(legacy_only=True),
            )
            .order_by(Outfit.created_at.desc(), Outfit.id.desc())
            .limit(50)
        )
        latest = sorted(
            [*imports, *legacy], key=lambda look: (look.created_at, look.id), reverse=True
        )
        return [self.response(look) for look in latest[:50]]

    async def create(self, user: User, image_bytes: bytes) -> dict:
        require_internal_ai("vision")
        with ImageService()._open_bounded(image_bytes, ".jpg") as original:
            if original.format not in {"JPEG", "MPO", "PNG", "WEBP"}:
                raise ValueError("Unsupported image format")
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((1600, 1600))
        preferences = await PreferenceService(self.db).get_preferences(user.id)
        recommendations = RecommendationService(self.db)
        if user.location_lat is None or user.location_lon is None:
            raise ValueError("Set your location first")
        weather = await recommendations.weather_service.get_current_weather(
            float(user.location_lat),
            float(user.location_lon),
            active_hours=wearing_hours(preferences),
        )
        candidates = await recommendations.get_candidate_items(
            user, weather, "casual", preferences, []
        )
        today = get_user_today(user)
        scored = score_items(
            candidates,
            weather.for_scoring(),
            "casual",
            preferences,
            today,
            get_season(today.month, float(user.location_lat)),
            None,
            {},
            {},
        )
        ranks = {entry.item.id: rank for rank, entry in enumerate(scored)}
        candidates.sort(key=lambda item: ranks.get(item.id, len(ranks)))
        wardrobe = [
            {
                "id": str(item.id),
                "type": item.type,
                "subtype": item.subtype,
                "color": item.primary_color,
                "pattern": item.pattern,
                "tags": item.tags,
            }
            for item in candidates
        ]
        notes = await recommendations._get_recent_outfit_notes(user)
        prompt = (
            load_prompt("inspiration")
            + "\nTypes: "
            + json.dumps([item_type for item_type in TYPES if is_suggestion_type(item_type)])
        )
        prompt += (
            "\n<WARDROBE>\n"
            + json.dumps(wardrobe).replace("<", "\\u003c").replace(">", "\\u003e")
            + "\n</WARDROBE>"
        )
        prompt += "\n" + recommendations._format_wearer_preferences(preferences, notes)
        call_context = CallContext(user.id, "inspiration")
        ai = AIService(
            endpoints=preferences.ai_endpoints if preferences else None,
            telemetry=call_context,
        )
        import_id = uuid4()
        path = self.image_path(user.id, import_id)
        stored_path = path.relative_to(get_settings().storage_path).as_posix()
        path.parent.mkdir(parents=True, exist_ok=True)
        committed = False
        try:
            image.save(path, format="JPEG", quality=90)
            encoded = ai._preprocess_image(path)
            text, error, _ = await ai._call_with_fallback(
                [
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                            },
                        ],
                    },
                ],
                "inspiration",
                use_vision_model=True,
            )
            if not text:
                raise RuntimeError("Image analysis failed") from error
            slots, item_ids = match_slots(parse_analysis(text), candidates)
            if item_ids:
                await validate_item_ownership(self.db, user.id, item_ids)
            items_by_id = {item.id: item for item in candidates}
            payload = {
                "slots": [slot.model_dump(mode="json") for slot in slots],
                "items": [
                    {
                        "id": str(item_id),
                        "name": items_by_id[item_id].name or items_by_id[item_id].type,
                        "image_path": items_by_id[item_id].thumbnail_path
                        or items_by_id[item_id].image_path,
                    }
                    for item_id in item_ids
                ],
            }
            ai_response = {
                "_ai_call_id": str(call_context.last_call_id)
                if call_context.last_call_id
                else None,
                "inspiration": payload,
            }
            links = [
                OutfitItem(item_id=item_id, position=position)
                for position, item_id in enumerate(item_ids)
            ]
            proposed = [
                ProposedItem(item_id=str(link.item_id), layer_type=None, position=link.position)
                for link in links
            ]
            await WearService(self.db).begin(user)
            now = datetime.now(UTC)
            suggestions = SuggestionService(self.db)
            # A look that is an outfit marked Never links to it and offers nothing.
            outfit = await suggestions.never_outfit(user.id, item_ids)
            if outfit is None:
                suggestion = await suggestions.record(
                    user,
                    proposed,
                    origin="inspiration",
                    suggested_for=today,
                    weather=weather.to_dict(),
                    occasion="casual",
                    reasoning=None,
                    ai_raw_response=ai_response,
                    adopt_outfit=Outfit(
                        id=import_id,
                        user_id=user.id,
                        occasion="casual",
                        name="Inspiration",
                        source=OutfitSource.external,
                        status=OutfitStatus.pending,
                        saved_at=now,
                        image_path=stored_path,
                        source_payload={"inspiration": payload, "created_by": "inspiration"},
                        items=links,
                    ),
                )
                outfit = await self.db.get(Outfit, suggestion.outfit_id)
            if outfit.saved_at is None:
                outfit.saved_at = now
            if outfit.image_path is None:
                outfit.image_path = stored_path
            if outfit.source_payload is None:
                outfit.source_payload = {"inspiration": payload}
            look = InspirationImport(
                id=import_id,
                user_id=user.id,
                outfit_id=outfit.id,
                payload=payload,
                image_path=stored_path,
            )
            self.db.add(look)
            response = self.response(look)
            await self.db.commit()
            committed = True
            return response
        finally:
            if not committed:
                path.unlink(missing_ok=True)
