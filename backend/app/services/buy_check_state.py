import re
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import ItemPurchase, owned_item
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.learning import UserLearningProfile
from app.models.preference import UserPreference
from app.schemas.fit_evidence import FitEvidence
from app.services.color_preferences import buy_check_colors
from app.services.fit_evidence_parser import EvidenceRecord, normalize, parse_item
from app.services.fit_evidence_service import compare
from app.services.learning_service import LearningService, own_color_choices
from app.utils.garment_vocabulary import canonical_color

DIMENSIONS = {
    "fit_and_cut": ("fit", "doesnt"),
    "feel_and_quality": ("fabric_detail", "warmth"),
    "style_and_look": ("style", "color", "works"),
}


def citation(record: EvidenceRecord, source_id: str) -> dict[str, Any]:
    return {
        "source_id": source_id,
        **record.sources[source_id].model_dump(),
        "quote": record.sources[source_id].excerpt,
    }


def reason(kind: str, record: EvidenceRecord, source_ids: list[str]) -> dict[str, Any]:
    return {"kind": kind, "citations": [citation(record, source_id) for source_id in source_ids]}


async def learned_state(db: AsyncSession, user_id: UUID) -> dict[str, Any]:
    """What feedback has taught, without what contradicts the person's own color choices."""
    profile = await db.get(UserLearningProfile, user_id)
    preferences = await db.get(UserPreference, user_id)
    ruled_out, own_favorites = own_color_choices(preferences)
    learned = {
        "color_scores": {
            color: score
            for color, score in profile.color_scores.items()
            if canonical_color(color) not in (ruled_out if score > 0 else own_favorites)
        }
        if profile
        else None,
        "style_scores": profile.style_scores if profile else None,
        "signal_counts": None,
        "weight": "weaker than direct garment experience",
    }
    if insights := await LearningService(db).get_prompt_insights(user_id, preferences):
        learned["insights"] = insights
    return learned


async def build_state(
    db: AsyncSession, user_id: UUID, evidence: FitEvidence
) -> tuple[dict[str, Any], EvidenceRecord, list[dict[str, Any]]]:
    anchor = await db.get(ClothingItem, UUID(evidence.anchor_id))
    purchase = await db.get(ItemPurchase, anchor.id)
    candidate = parse_item(anchor)
    garments = list(
        await db.scalars(
            select(ClothingItem).where(
                ClothingItem.user_id == user_id,
                owned_item(),
                ClothingItem.status == ItemStatus.ready,
                ClothingItem.is_archived.is_(False),
            )
        )
    )
    recent = list(
        await db.execute(
            select(ItemHistory.item_id, ItemHistory.worn_at)
            .join(ClothingItem, ClothingItem.id == ItemHistory.item_id)
            .where(
                ClothingItem.user_id == user_id,
                ItemHistory.worn_at >= date.today() - timedelta(days=90),
            )
        )
    )
    neighbours = []
    for item in garments:
        record = parse_item(item)
        comparisons = [
            compare(candidate, record, field)
            for field in (
                "type",
                "brand",
                "line",
                "fit",
                "style",
                "color",
                "fiber",
                "fabric_detail",
                "warmth",
                "works",
                "doesnt",
            )
        ]
        matches = [row["field"] for row in comparisons if row["status"] == "match"]
        ratings = [
            fact.value["label"] for fact in record.of_kind("rating") if fact.status == "known"
        ]
        notes = {
            source_id: citation(record, source_id)
            for source_id, source in record.sources.items()
            if source.field.startswith("notes.") or source.field == "tags.fit"
        }
        close = "type" in matches and any(field in matches for field in ("brand", "fit", "style"))
        neighbours.append(
            {
                "item_id": str(item.id),
                "name": item.name,
                "rating": ratings[0] if ratings else None,
                "wear_count": item.wear_count,
                "recent_wears": sum(row.item_id == item.id for row in recent),
                "last_worn_at": str(item.last_worn_at) if item.last_worn_at else None,
                "wear_notes": [
                    entry.partition(":")[2].strip()[:300]
                    for entry in re.split(r"[|;\n]", (item.notes or "")[:4096])
                    if normalize(entry.partition(":")[0]) == "wear"
                ],
                "notes": notes,
                "comparisons": comparisons,
                "close": close,
                "record": record,
                "rank": (
                    close,
                    "type" in matches,
                    "fit" in matches,
                    "brand" in matches,
                    "fiber" in matches,
                ),
            }
        )
    neighbours.sort(key=lambda row: (row["rank"], row["wear_count"], row["item_id"]), reverse=True)
    selected = neighbours[:15]
    type_ids = {item.id for item in garments if item.type == anchor.type}
    state = {
        "candidate": {
            "item_id": str(anchor.id),
            "name": anchor.name,
            **{
                field: [fact.model_dump() for fact in candidate.of_kind(field)] or None
                for field in ("type", "brand", "line", "color", "fiber", "size")
            },
            **{
                field: [
                    source.excerpt
                    for source_id, source in candidate.sources.items()
                    if source.field == f"tags.{field}"
                    or source.field.startswith(f"notes.{field.replace('_', ' ')}:")
                    or (
                        field == "fabric_detail"
                        and source.field == "tags.material_detail"
                        and any(
                            fact.kind == "feel" and fact.source_id == source_id
                            for fact in candidate.facts
                        )
                    )
                ]
                or None
                for field in ("fit", "fabric_detail", "warmth", "works", "doesnt", "style")
            },
            "planned_size": purchase.planned_size if purchase is not None else None,
            "cut": (anchor.tags or {}).get("fit"),
            "notes": {
                source_id: source.model_dump()
                for source_id, source in candidate.sources.items()
                if source.field.startswith("notes.")
            },
        },
        "similar_items": [
            {key: value for key, value in row.items() if key not in {"record", "rank", "close"}}
            for row in selected
        ],
        "learned": await learned_state(db, user_id),
        "closet": {
            "owned_type_count": sum(item.type == anchor.type for item in garments),
            "owned_color_count": sum(
                item.primary_color == anchor.primary_color for item in garments
            )
            if anchor.primary_color
            else None,
            "recent_wears_of_type": sum(row.item_id in type_ids for row in recent),
            "outfits_completed": evidence.outfit_ideas_found,
        },
        "evidence": evidence.model_dump(),
    }
    preferences = await db.get(UserPreference, user_id)
    if colors := buy_check_colors(anchor, candidate.values("color"), preferences):
        state["color_preferences"] = colors
    return state, candidate, selected


def reasons(
    candidate: EvidenceRecord, neighbours: list[dict[str, Any]], probabilities: dict[str, float]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    pluses, minuses, unknowns = [], [], []
    for dimension, fields in DIMENSIONS.items():
        supported = False
        for neighbour in neighbours:
            if not neighbour["close"] or not neighbour["rating"]:
                continue
            for comparison in neighbour["comparisons"]:
                field = comparison["field"]
                if field not in fields or (comparison["status"] != "match" and field != "doesnt"):
                    continue
                probability = probabilities[dimension]
                positive = probability > 0.5
                supported_sign = (
                    (neighbour["rating"] in {"like", "love"} and field != "doesnt")
                    if positive
                    else (neighbour["rating"] in {"dislike", "mixed"} or field == "doesnt")
                )
                if probability == 0.5 or not supported_sign:
                    continue
                record = neighbour["record"]
                source_ids = comparison["reference_source_ids"]
                notes = [
                    source_id
                    for source_id in source_ids
                    if record.sources[source_id].field.startswith("notes.")
                    and isinstance(record.sources[source_id].excerpt, str)
                    and record.sources[source_id].excerpt.strip()
                ]
                if not notes:
                    continue
                rating_ids = [
                    fact.source_id for fact in record.of_kind("rating") if fact.status == "known"
                ]
                evidence_reason = reason(dimension, record, list(dict.fromkeys(notes + rating_ids)))
                evidence_reason["citations"] += [
                    citation(candidate, source_id)
                    for source_id in comparison["candidate_source_ids"]
                    if isinstance(candidate.sources[source_id].excerpt, str)
                    and candidate.sources[source_id].excerpt.strip()
                ]
                (pluses if positive else minuses).append(evidence_reason)
                supported = True
        if not supported:
            source_id = f"{candidate.key}:unknown:{dimension}"
            unknowns.append(
                {
                    "kind": dimension,
                    "citations": [
                        {
                            "source_id": source_id,
                            "item_id": candidate.locator["item_id"],
                            "field": dimension,
                            "quote": None,
                        }
                    ],
                }
            )
    return pluses, minuses, unknowns
