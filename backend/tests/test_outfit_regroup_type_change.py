"""A type change that splits an outfit leaves each side with what the outfit had."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.item import ClothingItem
from app.models.outfit import FamilyOutfitRating, Outfit, UserFeedback
from app.models.outfit_record import OutfitSuggestion
from app.services.outfit_rating_service import OutfitRatingService
from app.services.outfit_regroup_service import regroup_items
from app.utils.timezone import get_user_today
from tests.outfit_migration_helpers import seed_user
from tests.test_outfit_merge_service import DAY, closet, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required
from tests.test_outfit_regroup_preview import keyed

RATED = datetime(2026, 2, 20, tzinfo=UTC)
MARKED = datetime(2030, 1, 1, tzinfo=UTC)


async def worn_with_two_sock_pairs(db, user, **fields):
    """One outfit worn once with each pair of socks."""
    shirt, pants, grey, navy = await closet(db, user, "shirt", "pants", "socks", "socks")
    original = await keyed(db, user, [shirt, pants, grey], **fields)
    await wear(db, user, original, [shirt, pants, grey])
    await wear(db, user, original, [shirt, pants, navy], DAY + timedelta(days=1))
    return original, shirt, pants, grey, navy


async def change_type(db, user, item, kind, **options):
    (await db.get(ClothingItem, item.id)).type = kind
    await db.flush()
    options.setdefault("split_keeps_values", True)
    await regroup_items(db, user, [item.id], **options)
    await db.flush()


async def outfits(db, user) -> dict:
    rows = await db.scalars(
        select(Outfit).where(Outfit.user_id == user.id).execution_options(populate_existing=True)
    )
    return {row.id: row for row in rows}


async def family(db, outfit_id) -> list:
    rows = await db.execute(
        select(
            FamilyOutfitRating.user_id,
            FamilyOutfitRating.rating,
            FamilyOutfitRating.comment,
            FamilyOutfitRating.created_at,
        ).where(FamilyOutfitRating.outfit_id == outfit_id)
    )
    return [tuple(row) for row in rows]


async def rated_marked_and_noted(db, user):
    original, *pieces = await worn_with_two_sock_pairs(
        db, user, rating=2, rated_at=RATED, never_at=MARKED, notes="Too warm for June"
    )
    relative = await seed_user(db)
    db.add(
        FamilyOutfitRating(
            outfit_id=original,
            user_id=relative.id,
            rating=4,
            comment="Smart",
            created_at=RATED,
            updated_at=RATED,
        )
    )
    await db.flush()
    return original, pieces


async def test_both_sides_of_a_split_keep_rating_notes_family_ratings_and_never(
    db_session, test_user
):
    original, (_shirt, _pants, _grey, navy) = await rated_marked_and_noted(db_session, test_user)
    offered = await suggestion(db_session, test_user, original, get_user_today(test_user))
    before = await family(db_session, original)

    await change_type(db_session, test_user, navy, "shoes")

    found = await outfits(db_session, test_user)
    assert len(found) == 2
    for outfit_id, row in found.items():
        assert (row.rating, row.rated_at, row.never_at, row.notes) == (
            2,
            RATED,
            MARKED,
            "Too warm for June",
        )
        assert await family(db_session, outfit_id) == before
    [made] = set(found) - {original}
    assert (
        await db_session.scalar(select(UserFeedback.rating).where(UserFeedback.outfit_id == made))
        == 2
    )
    status = await db_session.scalar(
        select(OutfitSuggestion.status).where(OutfitSuggestion.id == offered)
    )
    assert status == "skipped"


async def test_changing_the_type_back_gives_one_outfit_with_each_note_once(db_session, test_user):
    original, (_shirt, _pants, _grey, navy) = await rated_marked_and_noted(db_session, test_user)
    await change_type(db_session, test_user, navy, "shoes")
    assert len(await outfits(db_session, test_user)) == 2

    await change_type(db_session, test_user, navy, "socks")

    [(outfit_id, row)] = (await outfits(db_session, test_user)).items()
    assert (outfit_id, row.rating, row.never_at, row.notes) == (
        original,
        2,
        MARKED,
        "Too warm for June",
    )
    assert len(await family(db_session, original)) == 1


async def test_moved_wears_joining_a_rated_outfit_follow_the_merge_rules(db_session, test_user):
    original, shirt, pants, _grey, navy = await worn_with_two_sock_pairs(
        db_session, test_user, rating=5, rated_at=RATED + timedelta(days=1), notes="From the first"
    )
    (await db_session.get(ClothingItem, navy.id)).type = "shoes"
    existing = await keyed(
        db_session, test_user, [shirt, pants, navy], day=1, rating=3, rated_at=RATED, notes="Own"
    )

    await change_type(db_session, test_user, navy, "shoes")

    found = await outfits(db_session, test_user)
    assert set(found) == {original, existing}
    assert found[existing].rating == 5
    assert "Own" in found[existing].notes and "From the first" in found[existing].notes


async def test_an_agents_note_is_not_copied_as_the_persons(db_session, test_user):
    original, _shirt, _pants, _grey, navy = await worn_with_two_sock_pairs(
        db_session,
        test_user,
        notes="Agent tip\nMine",
        source_payload={"notes": "Agent tip"},
    )

    await change_type(db_session, test_user, navy, "shoes")

    found = await outfits(db_session, test_user)
    [made] = set(found) - {original}
    assert (found[original].notes, found[made].notes) == ("Agent tip\nMine", "Mine")


async def test_losing_the_only_counting_piece_splits_by_socks_and_both_sides_stay_rated(
    db_session, test_user
):
    shirt, grey, navy = await closet(db_session, test_user, "shirt", "socks", "socks")
    original = await keyed(db_session, test_user, [shirt, grey], rating=4, rated_at=RATED)
    await wear(db_session, test_user, original, [shirt, grey])
    await wear(db_session, test_user, original, [shirt, navy], DAY + timedelta(days=1))

    await change_type(db_session, test_user, shirt, "accessories")

    found = await outfits(db_session, test_user)
    assert [row.rating for row in found.values()] == [4, 4]


async def test_a_change_that_is_not_a_type_change_still_starts_unrated(db_session, test_user):
    original, (_shirt, _pants, _grey, navy) = await rated_marked_and_noted(db_session, test_user)

    await change_type(db_session, test_user, navy, "shoes", split_keeps_values=False)

    found = await outfits(db_session, test_user)
    [made] = set(found) - {original}
    row = found[made]
    assert (row.rating, row.never_at, row.notes) == (None, None, None)
    assert await family(db_session, made) == []


@pytest.mark.parametrize(
    "notes",
    [
        "Agent tip\nFirst paragraph\n\nSecond paragraph",
        "Agent tip\n2026-01-05: First paragraph\n\nStill the first",
    ],
    ids=["undated", "dated"],
)
async def test_a_change_and_back_keeps_each_paragraph_once(db_session, test_user, notes):
    original, _shirt, _pants, _grey, navy = await worn_with_two_sock_pairs(
        db_session, test_user, notes=notes, source_payload={"notes": "Agent tip"}
    )
    await change_type(db_session, test_user, navy, "shoes")
    found = await outfits(db_session, test_user)
    [made] = set(found) - {original}
    assert found[made].notes == notes.removeprefix("Agent tip\n")

    await change_type(db_session, test_user, navy, "socks")

    [row] = (await outfits(db_session, test_user)).values()
    assert row.notes == notes


@pytest.mark.parametrize("cleared_sides", [1, 2], ids=["one-side-cleared", "both-cleared"])
async def test_feedback_follows_the_rating_when_the_type_changes_back(
    db_session, test_user, cleared_sides
):
    original, _shirt, _pants, _grey, navy = await worn_with_two_sock_pairs(db_session, test_user)
    ratings = OutfitRatingService(db_session)
    await ratings.set_rating(await db_session.get(Outfit, original), 2)
    await change_type(db_session, test_user, navy, "shoes")
    sides = [original, *(set(await outfits(db_session, test_user)) - {original})]
    for outfit_id in sides[:cleared_sides]:
        await ratings.set_rating(await db_session.get(Outfit, outfit_id), None)

    await change_type(db_session, test_user, navy, "socks")

    [row] = (await outfits(db_session, test_user)).values()
    stored = await db_session.scalar(
        select(UserFeedback.rating).where(UserFeedback.outfit_id == row.id)
    )
    assert (row.rating, stored) == ((2, 2) if cleared_sides == 1 else (None, None))
