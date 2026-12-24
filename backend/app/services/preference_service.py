import time
import uuid

from fastapi import HTTPException
from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.preference import UserPreference
from app.schemas.preference import PreferenceUpdate, StyleProfile, stored_outfit_identity_types
from app.services.color_preferences import NEAR_FACE_AVOID_KEY, near_face_after
from app.utils.preference_defaults import (
    DEFAULT_LAYERING_PREFERENCE,
    DEFAULT_OCCASION,
    DEFAULT_PREFER_UNDERUSED_ITEMS,
    DEFAULT_TEMPERATURE_SENSITIVITY,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_VARIETY_LEVEL,
)
from app.utils.scales import (
    DEFAULT_AVOID_REPEAT_DAYS,
    DEFAULT_COLD_THRESHOLD,
    DEFAULT_HOT_THRESHOLD,
)

REMOVED_LINES_KEPT = 30


def line_key(line: str) -> str:
    return " ".join(line.casefold().split()).rstrip(".!")


def with_preview_defaults(stored: dict | None) -> dict:
    """An old save could store the version alone."""
    return {"lines": [], "tuck": "outfit", **(stored or {})}


def saved_pose(stored: dict | None) -> dict:
    return {"pose": stored["pose"]} if stored and "pose" in stored else {}


def learning_after_edit(stored: dict, lines: list[str], tuck: str) -> dict:
    """Remember what the person removed, so a note about a picture cannot bring it back."""
    learning = stored.get("learning", {})
    kept = {line_key(line) for line in lines}
    gone = [
        line
        for line in [*learning.get("removed", []), *stored["lines"]]
        if line_key(line) not in kept
    ]
    changed = lines != stored["lines"] or tuck != stored["tuck"]
    return {
        "pending": learning.get("pending", []),
        "removed": gone[-REMOVED_LINES_KEPT:],
        "replaced": learning.get("replaced", []),
        "edited_at": time.time() if changed else learning.get("edited_at", 0),
        "reset_at": learning.get("reset_at", 0),
    }


class PreferenceService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_preferences(self, user_id: uuid.UUID) -> UserPreference | None:
        result = await self.db.execute(
            select(UserPreference).where(UserPreference.user_id == user_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def default_preferences(user_id: uuid.UUID) -> UserPreference:
        return UserPreference(
            user_id=user_id,
            color_favorites=[],
            color_avoid=[],
            style_profile=StyleProfile().model_dump(),
            default_occasion=DEFAULT_OCCASION,
            temperature_unit=DEFAULT_TEMPERATURE_UNIT,
            temperature_sensitivity=DEFAULT_TEMPERATURE_SENSITIVITY,
            cold_threshold=DEFAULT_COLD_THRESHOLD,
            hot_threshold=DEFAULT_HOT_THRESHOLD,
            layering_preference=DEFAULT_LAYERING_PREFERENCE,
            avoid_repeat_days=DEFAULT_AVOID_REPEAT_DAYS,
            prefer_underused_items=DEFAULT_PREFER_UNDERUSED_ITEMS,
            variety_level=DEFAULT_VARIETY_LEVEL,
            excluded_item_ids=[],
            excluded_combinations=[],
        )

    async def get_or_create_preferences(self, user_id: uuid.UUID) -> UserPreference:
        preferences = await self.get_preferences(user_id)
        if preferences:
            return preferences

        preferences = self.default_preferences(user_id)
        self.db.add(preferences)
        await self.db.commit()
        await self.db.refresh(preferences)
        return preferences

    async def update_preferences(
        self, user_id: uuid.UUID, data: PreferenceUpdate
    ) -> UserPreference:
        preferences = await self.get_or_create_preferences(user_id)

        update_data = data.model_dump(include=data.model_fields_set, exclude_unset=True)
        color_season = update_data.pop("color_season", None)
        style_profile = update_data.pop("style_profile", None)
        if "style_profile" in data.model_fields_set and style_profile is None:
            raise HTTPException(422, "Style profile required")
        preview = update_data.pop("preview_preferences", None)
        if "preview_preferences" in data.model_fields_set:
            if preview is None:
                raise HTTPException(422, "Preview preferences required")
            await self.replace_preview_preferences(user_id, preview)
        identity_types = update_data.pop("outfit_identity_types", None)
        if identity_types is not None and identity_types != stored_outfit_identity_types(
            preferences.outfit_identity_types
        ):
            # Changing them regroups outfits, which only the apply route does.
            raise HTTPException(
                409,
                {
                    "error_code": "OUTFIT_TYPES_NEED_APPLY",
                    "message": "Preview and apply a change to the counting types",
                },
            )
        scope_changes = update_data.pop("color_avoid_scopes", None)
        update_data = self._strip_color_overlaps(update_data, preferences)
        near_face_avoid = None
        if scope_changes is not None or "color_avoid" in update_data:
            avoided = update_data.get("color_avoid", preferences.color_avoid) or []
            near_face_avoid = near_face_after(preferences, avoided, scope_changes or {})

        for field, value in update_data.items():
            if field in (
                "color_favorites",
                "color_avoid",
                "excluded_item_ids",
                "excluded_combinations",
            ):
                setattr(preferences, field, value)
                flag_modified(preferences, field)
            else:
                setattr(preferences, field, value)

        if (
            style_profile is not None
            or near_face_avoid is not None
            or "color_season" in data.model_fields_set
        ):
            merged_profile = func.coalesce(
                func.nullif(UserPreference.style_profile, cast(JSONB.NULL, JSONB)), cast({}, JSONB)
            )
            if "color_season" in data.model_fields_set and color_season is None:
                merged_profile = merged_profile.op("-")("color_season")
            if style_profile is not None:
                merged_profile = merged_profile.op("||")(cast(style_profile, JSONB))
            if "color_season" in data.model_fields_set:
                if color_season is not None:
                    merged_profile = merged_profile.op("||")(
                        cast({"color_season": color_season}, JSONB)
                    )
            if near_face_avoid:
                merged_profile = merged_profile.op("||")(
                    cast({NEAR_FACE_AVOID_KEY: near_face_avoid}, JSONB)
                )
            elif near_face_avoid is not None:
                merged_profile = merged_profile.op("-")(NEAR_FACE_AVOID_KEY)
            await self.db.execute(
                update(UserPreference)
                .where(UserPreference.user_id == user_id)
                .values(style_profile=merged_profile)
                .execution_options(synchronize_session=False)
            )

        await self.db.commit()
        await self.db.refresh(preferences)
        return preferences

    @staticmethod
    def _strip_color_overlaps(update_data: dict, preferences: UserPreference) -> dict:
        has_favorites = "color_favorites" in update_data
        has_avoid = "color_avoid" in update_data

        if has_favorites and has_avoid:
            overlap = set(update_data["color_favorites"]) & set(update_data["color_avoid"])
            if overlap:
                update_data["color_avoid"] = [
                    c for c in update_data["color_avoid"] if c not in overlap
                ]
        elif has_favorites:
            new_favorites = set(update_data["color_favorites"])
            saved_avoid = list(preferences.color_avoid or [])
            stripped = [c for c in saved_avoid if c not in new_favorites]
            if stripped != saved_avoid:
                update_data["color_avoid"] = stripped
        elif has_avoid:
            new_avoid = set(update_data["color_avoid"])
            saved_favorites = list(preferences.color_favorites or [])
            stripped = [c for c in saved_favorites if c not in new_avoid]
            if stripped != saved_favorites:
                update_data["color_favorites"] = stripped

        return update_data

    async def preview_preferences(self, user_id):
        await self.get_or_create_preferences(user_id)
        return await self.db.scalar(
            select(UserPreference.preview_preferences).where(UserPreference.user_id == user_id)
        )

    async def replace_preview_preferences(self, user_id, preview):
        preview = with_preview_defaults(preview)
        stored = await self.lock_preview_preferences(user_id)
        if stored is None or stored.get("rev") != preview["rev"]:
            await self.db.rollback()
            raise HTTPException(409, "Preferences changed")
        learning = learning_after_edit(stored, preview["lines"], preview["tuck"])
        # A client that does not know the pose setting leaves it out, and it stays.
        await self.store_preview_preferences(
            user_id,
            {**saved_pose(stored), **preview, "rev": uuid.uuid4().hex, "learning": learning},
        )

    async def lock_preview_preferences(self, user_id: uuid.UUID) -> dict | None:
        stored = await self.db.scalar(
            select(UserPreference.preview_preferences)
            .where(UserPreference.user_id == user_id)
            .with_for_update()
        )
        return None if stored is None else with_preview_defaults(stored)

    async def store_preview_preferences(self, user_id: uuid.UUID, value: dict) -> None:
        await self.db.execute(
            update(UserPreference)
            .where(UserPreference.user_id == user_id)
            .values(preview_preferences=value)
        )

    async def reset_preferences(self, user_id: uuid.UUID, rev: str | None = None) -> UserPreference:
        from app.schemas.preference import PreferenceCreate

        await self.get_or_create_preferences(user_id)
        stored = await self.lock_preview_preferences(user_id)
        statement = update(UserPreference).where(UserPreference.user_id == user_id)
        now = time.time()
        if rev is not None:
            statement = statement.where(UserPreference.preview_preferences["rev"].astext == rev)
        result = await self.db.execute(
            statement.values(
                **PreferenceCreate().model_dump(exclude={"color_season", "outfit_identity_types"}),
                excluded_item_ids=[],
                excluded_combinations=[],
                preview_preferences={
                    **with_preview_defaults(None),
                    **saved_pose(stored),
                    "rev": uuid.uuid4().hex,
                    "learning": {"edited_at": now, "reset_at": now},
                },
            )
        )
        if result.rowcount != 1:
            await self.db.rollback()
            raise HTTPException(409, "Preferences changed")
        await self.db.commit()
        return await self.get_preferences(user_id)

    async def add_excluded_item(self, user_id: uuid.UUID, item_id: uuid.UUID) -> UserPreference:
        preferences = await self.get_or_create_preferences(user_id)
        if item_id not in preferences.excluded_item_ids:
            preferences.excluded_item_ids = [*preferences.excluded_item_ids, item_id]
            flag_modified(preferences, "excluded_item_ids")
            await self.db.commit()
            await self.db.refresh(preferences)
        return preferences

    async def remove_excluded_item(self, user_id: uuid.UUID, item_id: uuid.UUID) -> UserPreference:
        preferences = await self.get_or_create_preferences(user_id)
        if item_id in preferences.excluded_item_ids:
            preferences.excluded_item_ids = [
                i for i in preferences.excluded_item_ids if i != item_id
            ]
            flag_modified(preferences, "excluded_item_ids")
            await self.db.commit()
            await self.db.refresh(preferences)
        return preferences
