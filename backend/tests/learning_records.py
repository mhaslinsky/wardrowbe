"""Seed outfits in both the legacy rows and the new records, and snapshot what learning stores."""

from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import select

from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.learning import ItemPairScore, OutfitPerformance, UserLearningProfile
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitWear
from app.services.learning_service import LearningService

GARMENTS = {
    "navy": "shirt",
    "black": "pants",
    "white": "sneakers",
    "tan": "chinos",
    "red": "sweater",
}


async def seed_items(db_session, user_id, colors=tuple(GARMENTS)) -> dict[str, ClothingItem]:
    items = {
        color: ClothingItem(
            id=uuid4(),
            user_id=user_id,
            type=GARMENTS.get(color, "shirt"),
            image_path=f"test/{uuid4()}.jpg",
            status=ItemStatus.ready,
            primary_color=color,
            style=["casual"] if color in ("navy", "tan") else ["classic"],
        )
        for color in colors
    }
    db_session.add_all(items.values())
    await db_session.flush()
    return items


async def seed_record(
    db_session,
    user_id,
    items,
    *,
    wears=(),
    rating=None,
    occasion="work",
    temperature=20,
) -> Outfit:
    """One outfit; each wear is a dict of OutfitWear fields plus an optional `items` override."""
    outfit = Outfit(
        id=uuid4(),
        user_id=user_id,
        occasion=occasion,
        status=OutfitStatus.accepted if wears else OutfitStatus.pending,
        source=OutfitSource.on_demand,
        weather_data=None
        if temperature is None
        else {"temperature": temperature, "condition": "clear"},
        rating=rating,
        rated_at=datetime.now(UTC) if rating is not None else None,
    )
    db_session.add(outfit)
    await db_session.flush()
    db_session.add_all(
        OutfitItem(outfit_id=outfit.id, item_id=item.id, position=position)
        for position, item in enumerate(items)
    )
    for wear in wears:
        await seed_wear(db_session, outfit, wear.get("items", items), wear)
    latest = max(wears, key=lambda wear: wear["day"], default={})
    if wears or rating is not None:
        db_session.add(
            UserFeedback(
                outfit_id=outfit.id,
                accepted=True if wears else None,
                worn_at=date(2026, 3, latest["day"]) if wears else None,
                worn_with_modifications=latest.get("worn_with_modifications", False),
                comfort_rating=latest.get("comfort_rating"),
                style_rating=latest.get("style_rating"),
                rating=rating,
            )
        )
    await db_session.commit()
    return outfit


async def seed_wear(db_session, outfit, items, wear) -> OutfitWear:
    fields = {key: value for key, value in wear.items() if key not in ("day", "items")}
    row = OutfitWear(
        id=uuid4(),
        outfit_id=outfit.id,
        user_id=outfit.user_id,
        local_date=date(2026, 3, wear["day"]),
        **fields,
    )
    db_session.add(row)
    await db_session.flush()
    db_session.add_all(
        ItemHistory(
            item_id=item.id, outfit_id=outfit.id, outfit_wear_id=row.id, worn_at=row.local_date
        )
        for item in items
    )
    await db_session.flush()
    return row


async def seed_parity(db_session, user_id, *, unworn: bool) -> dict[str, Outfit]:
    """No outfit is duplicated and each worn one has one wear, so both readers see the same facts."""
    items = await seed_items(db_session, user_id)

    async def record(colors, **fields):
        return await seed_record(db_session, user_id, [items[color] for color in colors], **fields)

    outfits = {
        "loved": await record(
            ("navy", "black", "white"),
            wears=[{"day": 1, "comfort_rating": 4, "style_rating": 5}],
            rating=5,
        ),
        "unrated": await record(
            ("navy", "tan"), wears=[{"day": 2}], occasion="casual", temperature=10
        ),
        "disliked": await record(
            ("red", "black"),
            wears=[{"day": 3, "worn_with_modifications": True, "comfort_rating": 2}],
            rating=1,
            occasion="casual",
            temperature=2,
        ),
        "repeat": await record(("navy", "black", "red"), wears=[{"day": 4}], rating=4),
    }
    if unworn:
        outfits["rated_unworn"] = await record(("tan", "red"), rating=2, temperature=27)
    return outfits


async def pair_snapshot(db_session, user_id) -> dict[str, dict]:
    db_session.expire_all()
    colors = dict(
        (
            await db_session.execute(
                select(ClothingItem.id, ClothingItem.primary_color).where(
                    ClothingItem.user_id == user_id
                )
            )
        ).all()
    )
    rows = await db_session.scalars(select(ItemPairScore).where(ItemPairScore.user_id == user_id))
    return {
        "+".join(sorted((colors[row.item1_id], colors[row.item2_id]))): {
            "paired": row.times_paired,
            "accepted": row.times_accepted,
            "rejected": row.times_rejected,
            "rating_sum": row.total_rating_sum,
            "rating_count": row.rating_count,
            "score": float(row.compatibility_score),
            "wear_bonus": float(row.wear_bonus),
            "occasions": row.occasion_performance,
            "weather": row.weather_performance,
        }
        for row in rows
    }


def _number(value) -> float | None:
    return float(value) if value is not None else None


async def profile_snapshot(db_session, user_id) -> dict:
    db_session.expire_all()
    profile = await db_session.scalar(
        select(UserLearningProfile).where(UserLearningProfile.user_id == user_id)
    )

    return {
        "colors": profile.learned_color_scores,
        "styles": profile.learned_style_scores,
        "occasions": profile.learned_occasion_patterns,
        "weather": profile.learned_weather_preferences,
        "feedback_count": profile.feedback_count,
        "outfits_rated": profile.outfits_rated,
        "acceptance": _number(profile.overall_acceptance_rate),
        "rating": _number(profile.average_overall_rating),
        "comfort": _number(profile.average_comfort_rating),
        "style": _number(profile.average_style_rating),
    }


async def performance_snapshot(db_session, outfits) -> dict[str, dict | None]:
    db_session.expire_all()
    snapshot = {}
    for name, outfit_id in outfits.items():
        row = await db_session.get(OutfitPerformance, outfit_id)
        snapshot[name] = row and {
            "score": float(row.performance_score),
            "acceptance": _number(row.acceptance_score),
            "rating": _number(row.rating_score),
            "wear": _number(row.wear_score),
            "occasion": row.occasion,
            "temperature": row.weather_temp,
            "modified": row.was_modified,
        }
    return snapshot


async def learn_parity(db_session, user_id, *, unworn: bool) -> dict:
    outfits = await seed_parity(db_session, user_id, unworn=unworn)
    outfit_ids = {name: outfit.id for name, outfit in outfits.items()}
    service = LearningService(db_session)
    for outfit_id in outfit_ids.values():
        await service.process_feedback(outfit_id, user_id)
    await service.recompute_learning_profile(user_id)
    return {
        "pairs": await pair_snapshot(db_session, user_id),
        "profile": await profile_snapshot(db_session, user_id),
        "performance": await performance_snapshot(db_session, outfit_ids),
    }
