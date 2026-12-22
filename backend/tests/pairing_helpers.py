from uuid import uuid4

from app.models.outfit import Outfit, OutfitSource
from app.models.outfit_record import OutfitSuggestion


def suggest_pairing(outfit: Outfit) -> Outfit:
    """Give a hand-built pairing outfit the suggestion the Pairings pages read."""
    outfit.id = outfit.id or uuid4()
    generated = outfit.source == OutfitSource.pairing
    outfit.suggestions.append(
        OutfitSuggestion(
            id=outfit.id,
            user_id=outfit.user_id,
            origin="pairing",
            suggested_for=outfit.scheduled_for,
            proposed_items=[
                {"item_id": str(piece.item_id), "layer_type": None, "position": piece.position}
                for piece in outfit.items
            ],
            occasion=outfit.occasion,
            reasoning=outfit.reasoning,
            source_item_id=outfit.source_item_id,
            ai_raw_response={"headline": outfit.reasoning} if generated else None,
        )
    )
    return outfit
