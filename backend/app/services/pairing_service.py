import json
import logging
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item, owned_outfit
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import (
    PAIRING_OCCASION,
    PAIRING_SOURCE_CLAUSE,
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)
from app.models.outfit_record import OutfitSuggestion
from app.models.trip import Trip
from app.models.user import User
from app.services.ai_service import AIResponseTruncatedError, AIService, require_internal_ai
from app.services.ai_telemetry_service import CallContext
from app.services.outfit_references import (
    OUTFIT_REFERENCES,
    SUGGESTION_REFERENCES,
    is_referenced,
    trip_day_ids,
)
from app.services.outfit_service import outfits_using_item
from app.services.outfit_text import own_text
from app.services.suggestion_service import SuggestionService, proposed_ids
from app.services.wear_service import WearService
from app.utils.clothing import covered_body_slots, deduplicate_by_body_slot, repair_top_layers
from app.utils.garment_vocabulary import (
    is_outfit_type,
    is_suggestion_type,
    render_outfit_prompt,
    suggestion_rejection_message,
)
from app.utils.prompts import load_prompt
from app.utils.timezone import get_user_today

logger = logging.getLogger(__name__)

PAIRING_PROMPT_TEMPLATE = render_outfit_prompt(load_prompt("item_pairing"))


class PairingService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_source_item(
        self, user_id: UUID, item_id: UUID, *, owned_only: bool = True
    ) -> ClothingItem | None:
        query = select(ClothingItem).where(
            and_(
                ClothingItem.id == item_id,
                ClothingItem.user_id == user_id,
                ClothingItem.status == ItemStatus.ready,
                ClothingItem.is_archived.is_(False),
            )
        )
        if owned_only:
            query = query.where(owned_item())
        result = await self.db.execute(query)
        item = result.scalar_one_or_none()
        if item is None or not is_outfit_type(item.type):
            return None
        if not is_suggestion_type(item.type):
            raise HTTPException(422, suggestion_rejection_message([item.type]))
        return item

    async def record_suggestion(
        self,
        user: User,
        outfit: Outfit,
        links: list[OutfitItem],
        ai_raw_response: dict | None,
    ) -> None:
        """Link the pairing to the outfit with these pieces; the caller commits."""
        suggestions = SuggestionService(self.db)
        key = await suggestions.identity_key_for_items(
            user.id, [link.item_id for link in links], outfit.id
        )
        match = await suggestions.find_keyed_outfit(user.id, key)
        # A Never outfit must not come back as an open suggestion.
        if match is not None and match.never_at is not None:
            return
        suggestion = await suggestions.record(
            user,
            [
                {"item_id": str(link.item_id), "layer_type": None, "position": link.position}
                for link in links
            ],
            origin="pairing",
            suggested_for=outfit.scheduled_for,
            weather=None,
            occasion=outfit.occasion,
            reasoning=own_text(outfit).reasoning,
            ai_raw_response=ai_raw_response,
            adopt_outfit=outfit,
            identity_key=key,
            # Deletion finds the suggestion by the pairing row's own id.
            suggestion_id=outfit.id,
        )
        suggestion.source_item_id = outfit.source_item_id
        # On a match the pairing's own row stays unkeyed; the pairings pages still read it.
        await self.db.flush()

    async def delete_pairing(self, pairing: Outfit) -> None:
        """Remove the pairing and its suggestion, losing nothing the person did.

        The caller holds the wear-entry lock and commits.
        """
        suggestion = await self.db.scalar(
            select(OutfitSuggestion)
            .where(OutfitSuggestion.id == pairing.id, OutfitSuggestion.user_id == pairing.user_id)
            .with_for_update()
        )
        trip_days = [
            day
            for days in await self.db.scalars(
                select(Trip.days).where(Trip.user_id == pairing.user_id)
            )
            if isinstance(days, list)
            for day in days
        ]
        pieces = set(
            await self.db.scalars(
                select(OutfitItem.item_id).where(OutfitItem.outfit_id == pairing.id)
            )
        )
        edited = False
        if suggestion is not None:
            # A proposed piece that was hard-deleted since is not an edit.
            proposed = await self.db.scalars(
                select(ClothingItem.id).where(
                    ClothingItem.id.in_([UUID(item_id) for item_id in proposed_ids(suggestion)])
                )
            )
            edited = pieces != set(proposed)
        if suggestion is not None:
            await self._remove_suggestion(suggestion, trip_days)
        await self.db.flush()

        if edited or await self._is_used(pairing, trip_days):
            # Keep the outfit, and drop what PAIRING_SOURCE_CLAUSE matches.
            pairing.source = OutfitSource.manual
            pairing.source_item_id = None
            await self.db.execute(
                update(Outfit)
                .where(
                    Outfit.user_id == pairing.user_id,
                    or_(
                        Outfit.replaces_outfit_id == pairing.id,
                        Outfit.cloned_from_outfit_id == pairing.id,
                    ),
                )
                .values(source_item_id=None)
            )
        else:
            await SuggestionService(self.db).delete_outfit(pairing)

    async def _remove_suggestion(self, suggestion: OutfitSuggestion, trip_days: list) -> None:
        """Delete an unanswered suggestion; one the person acted on stays as a manual one."""
        if (
            suggestion.status in ("suggested", "viewed", "expired", "skipped")
            and not suggestion.dismiss_comment
            and suggestion.id not in trip_day_ids(trip_days, "suggestion_id")
            and not await is_referenced(self.db, SUGGESTION_REFERENCES, suggestion.id)
        ):
            await self.db.delete(suggestion)
        else:
            suggestion.origin = "manual"
            suggestion.source_item_id = None

    async def _is_used(self, outfit: Outfit, trip_days: list) -> bool:
        if (
            outfit.status in (OutfitStatus.accepted, OutfitStatus.rejected)
            or outfit.card_image_choice != "automatic"
            or any(
                value is not None
                for value in (
                    outfit.never_at,
                    outfit.saved_at,
                    outfit.rating,
                    outfit.rated_at,
                    outfit.responded_at,
                )
            )
            or outfit.name
            or outfit.notes
            or outfit.image_path
            or outfit.selfie_paths
            or outfit.id in trip_day_ids(trip_days, "outfit_id", "legacy_outfit_id")
        ):
            return True
        return await is_referenced(
            self.db,
            OUTFIT_REFERENCES,
            outfit.id,
            select(OutfitSuggestion.id).where(OutfitSuggestion.outfit_id == outfit.id),
            select(UserFeedback.id).where(UserFeedback.outfit_id == outfit.id),
        )

    async def get_available_items(self, user: User, exclude_item_id: UUID) -> list[ClothingItem]:
        query = select(ClothingItem).where(
            and_(
                ClothingItem.user_id == user.id,
                ClothingItem.status == ItemStatus.ready,
                owned_item(),
                ClothingItem.is_archived.is_(False),
                ClothingItem.id != exclude_item_id,
            )
        )
        result = await self.db.execute(query)
        return [item for item in result.scalars().all() if is_suggestion_type(item.type)]

    def _format_item_description(self, item: ClothingItem) -> str:
        parts = []

        # Type and subtype
        item_type = item.type or "item"
        if item.subtype:
            parts.append(f"{item.subtype} ({item_type})")
        else:
            parts.append(item_type)

        # Colors
        if item.colors and len(item.colors) > 1:
            parts.append(f"colors: {', '.join(item.colors)}")
        elif item.primary_color:
            parts.append(item.primary_color)

        # Pattern
        if item.pattern and item.pattern != "solid":
            parts.append(item.pattern)

        # Material
        if item.material:
            parts.append(item.material)

        # Formality
        if item.formality:
            parts.append(item.formality)

        # Name if set
        if item.name:
            parts.insert(0, f'"{item.name}"')

        return " | ".join(parts)

    def _format_items_for_prompt(
        self, source_item: ClothingItem, items: list[ClothingItem]
    ) -> tuple[str, str, int, dict[int, UUID]]:
        # Source item is always number 1
        source_number = 1
        source_description = self._format_item_description(source_item)

        number_map: dict[int, UUID] = {source_number: source_item.id}
        lines = []

        for i, item in enumerate(items, 2):
            number_map[i] = item.id
            desc = self._format_item_description(item)
            lines.append(f"[{i}] {desc}")

        items_text = "\n".join(lines)
        return source_description, items_text, source_number, number_map

    def _parse_ai_response(self, content: str) -> list[dict]:
        def strip_comments(json_str: str) -> str:
            json_str = re.sub(r"//[^\n]*", "", json_str)
            json_str = re.sub(r"/\*[\s\S]*?\*/", "", json_str)
            return json_str

        # Try direct JSON parse
        try:
            result = json.loads(content.strip())
            if isinstance(result, list):
                return result
            # If it's a dict with pairings array
            if isinstance(result, dict) and "pairings" in result:
                return result["pairings"]
            return [result]
        except json.JSONDecodeError:
            pass

        # Try with comments stripped
        try:
            result = json.loads(strip_comments(content.strip()))
            if isinstance(result, list):
                return result
            return [result]
        except json.JSONDecodeError:
            pass

        # Try extracting JSON from markdown code block
        json_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", content)
        if json_match:
            extracted = json_match.group(1)
            try:
                result = json.loads(extracted)
                if isinstance(result, list):
                    return result
                return [result]
            except json.JSONDecodeError:
                pass

        # Try finding JSON array with balanced brackets
        start_idx = content.find("[")
        if start_idx != -1:
            bracket_count = 0
            for i, char in enumerate(content[start_idx:], start_idx):
                if char == "[":
                    bracket_count += 1
                elif char == "]":
                    bracket_count -= 1
                    if bracket_count == 0:
                        json_str = content[start_idx : i + 1]
                        try:
                            result = json.loads(json_str)
                            if isinstance(result, list):
                                return result
                        except json.JSONDecodeError:
                            break

        raise ValueError(f"Could not parse AI response as JSON: {content[:200]}")

    async def generate_pairings(
        self,
        user: User,
        source_item_id: UUID,
        num_pairings: int = 3,
    ) -> list[Outfit]:
        # Guard first so deferral is unconditional, before any item lookup.
        require_internal_ai("text")

        num_pairings = max(1, min(5, num_pairings))

        # Get source item
        source_item = await self.get_source_item(user.id, source_item_id)
        if not source_item:
            raise ValueError("Source item not found or not available")

        # Get available items
        available_items = await self.get_available_items(user, source_item_id)
        if len(available_items) < 2:
            raise InsufficientItemsError(
                "Not enough items in wardrobe for pairing. Add more items."
            )

        # Get user preferences for AI endpoints
        preferences = user.preferences
        ai_endpoints = None
        if preferences and preferences.ai_endpoints:
            ai_endpoints = preferences.ai_endpoints
        call_context = CallContext(user.id, "pairing", "item", source_item_id)
        ai_service = AIService(endpoints=ai_endpoints, telemetry=call_context)

        # Format items for prompt
        source_desc, items_text, source_num, number_map = self._format_items_for_prompt(
            source_item, available_items
        )

        # Build prompt
        prompt = PAIRING_PROMPT_TEMPLATE.format(
            source_number=source_num,
            source_description=source_desc,
            items_text=items_text,
            num_pairings=num_pairings,
        )

        logger.info(
            f"Generating {num_pairings} pairings for user {user.id}, "
            f"source item: {source_item_id}, available items: {len(available_items)}"
        )

        # Call AI
        try:
            result = await ai_service.generate_text(prompt, return_metadata=True)
            call_id = str(call_context.last_call_id) if call_context.last_call_id else None
            logger.info(f"AI pairings generated (model: {result.model})")
            logger.debug(f"AI raw response: {result.content[:500]}")
            pairings_data = self._parse_ai_response(result.content)
        except AIResponseTruncatedError as e:
            # Preserve the specific, actionable cause: the endpoint responded
            # successfully but produced no content (see AIResponseTruncatedError).
            logger.error(f"AI pairing generation failed: {e}")
            raise AIGenerationError(str(e)) from e
        except Exception as e:
            logger.error(f"AI pairing generation failed: {e}")
            raise AIGenerationError(
                "AI service is not available. Check your AI endpoint configuration."
            ) from e

        await WearService(self.db).begin(user)
        created_outfits = []
        user_today = get_user_today(user)

        # Build type map for body-slot validation
        item_type_map: dict[UUID, str] = {source_item.id: (source_item.type or "").lower()}
        for item in available_items:
            item_type_map[item.id] = (item.type or "").lower()
        item_subtype_map = {
            item.id: (item.subtype or "").lower() for item in [source_item, *available_items]
        }

        for pairing in pairings_data[:num_pairings]:
            # Get item numbers from the pairing
            selected_numbers = pairing.get("items", [])
            valid_ids = []

            for num in selected_numbers:
                try:
                    num_int = int(num)
                    if num_int in number_map:
                        valid_ids.append(number_map[num_int])
                    else:
                        logger.warning(f"AI selected invalid item number: {num}")
                except (ValueError, TypeError):
                    logger.warning(f"AI returned non-numeric item: {num}")

            # Ensure source item is included
            if source_item.id not in valid_ids:
                valid_ids.insert(0, source_item.id)

            picked_slots = covered_body_slots(valid_ids, item_type_map)
            valid_ids = deduplicate_by_body_slot(
                valid_ids, item_type_map, mandatory_item_ids={source_item.id}
            )
            if covered_body_slots(valid_ids, item_type_map) != picked_slots:
                logger.warning("Pairing silhouette does not fit the source item, skipping")
                continue
            valid_ids = repair_top_layers(
                valid_ids,
                list(number_map.values()),
                item_type_map,
                item_subtype_map,
                mandatory_item_ids={source_item.id},
            )
            if source_item.id not in valid_ids or not picked_slots <= covered_body_slots(
                valid_ids, item_type_map
            ):
                logger.warning("Pairing silhouette does not fit the source item, skipping")
                continue

            if len(valid_ids) < 2:
                logger.warning("Pairing has too few valid items, skipping")
                continue

            ai_raw_response = {**pairing, "_ai_call_id": call_id}
            outfit = Outfit(
                user_id=user.id,
                occasion=PAIRING_OCCASION,
                scheduled_for=user_today,
                source=OutfitSource.pairing,
                source_item_id=source_item_id,
                status=OutfitStatus.pending,
                reasoning=pairing.get("headline"),
                style_notes=pairing.get("styling_tip"),
                ai_raw_response=ai_raw_response,
            )
            self.db.add(outfit)
            await self.db.flush()

            # Add outfit items
            links = [
                OutfitItem(outfit_id=outfit.id, item_id=item_id, position=position)
                for position, item_id in enumerate(valid_ids)
            ]
            for link in links:
                self.db.add(link)
            await self.record_suggestion(user, outfit, links, ai_raw_response)

            created_outfits.append(outfit)

        await self.db.commit()

        # Reload with relationships
        loaded_outfits = []
        for outfit in created_outfits:
            result = await self.db.execute(
                select(Outfit)
                .where(Outfit.id == outfit.id)
                .options(
                    selectinload(Outfit.items).selectinload(OutfitItem.item),
                    selectinload(Outfit.feedback),
                    selectinload(Outfit.source_item),
                    selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
                )
            )
            loaded_outfits.append(result.scalar_one())

        logger.info(f"Created {len(loaded_outfits)} pairings for item {source_item_id}")
        return loaded_outfits

    async def get_pairings_for_item(
        self,
        user_id: UUID,
        source_item_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Outfit], int]:
        # Base query
        base_query = select(Outfit).where(
            and_(
                Outfit.user_id == user_id,
                PAIRING_SOURCE_CLAUSE,
                owned_outfit(),
                Outfit.source_item_id == source_item_id,
            )
        )

        # Count
        count_result = await self.db.execute(
            select(Outfit.id).where(
                and_(
                    Outfit.user_id == user_id,
                    PAIRING_SOURCE_CLAUSE,
                    owned_outfit(),
                    Outfit.source_item_id == source_item_id,
                )
            )
        )
        total = len(count_result.all())

        # Fetch with pagination
        query = (
            base_query.options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.source_item),
                selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
            )
            .order_by(Outfit.created_at.desc(), Outfit.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        result = await self.db.execute(query)
        outfits = list(result.scalars().all())

        return outfits, total

    async def get_all_pairings(
        self,
        user_id: UUID,
        page: int = 1,
        page_size: int = 20,
        source_type: str | None = None,
        item_id: UUID | None = None,
    ) -> tuple[list[Outfit], int]:
        # Base conditions
        conditions = [
            Outfit.user_id == user_id,
            PAIRING_SOURCE_CLAUSE,
            owned_outfit(),
        ]

        # Filter by source item type if specified
        if source_type:
            conditions.append(Outfit.source_item.has(ClothingItem.type == source_type))

        if item_id is not None:
            conditions.append(await outfits_using_item(self.db, user_id, item_id))

        # Count
        count_query = select(Outfit.id).where(and_(*conditions))
        count_result = await self.db.execute(count_query)
        total = len(count_result.all())

        # Fetch with pagination
        query = (
            select(Outfit)
            .where(and_(*conditions))
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.source_item),
                selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
            )
            .order_by(Outfit.created_at.desc(), Outfit.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        result = await self.db.execute(query)
        outfits = list(result.scalars().all())

        return outfits, total


class InsufficientItemsError(Exception):
    pass


class AIGenerationError(Exception):
    pass
