"""Previewing what a change to the counting clothing types would regroup (WAR-44)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.item import ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.services.outfit_identity import counting_rule
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_regroup_plan import plan_regroup
from app.services.suggestion_service import SuggestionService
from tests.outfit_migration_helpers import seed_user
from tests.test_outfit_merge_service import DAY, closet, outfit, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required

PREVIEW = "/api/v1/users/me/preferences/outfit-types/preview"


async def keyed(db, user, items, **fields):
    """An outfit whose key is what the stored settings give its pieces."""
    outfit_id = await outfit(db, user, items, **fields)
    row = await db.get(Outfit, outfit_id)
    row.identity_key = await SuggestionService(db).identity_key_for_items(
        user.id, [item.id for item in items], outfit_id
    )
    await db.flush()
    return outfit_id


async def set_types(db, user, types):
    db.add(UserPreference(user_id=user.id, outfit_identity_types=types))
    await db.flush()


async def preview(client, auth_headers, types):
    response = await client.post(
        PREVIEW, json={"outfit_identity_types": types}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def ids(*items):
    return sorted(str(item.id) for item in items)


async def stored(db, user_id):
    outfits = await db.execute(
        select(Outfit.id, Outfit.identity_key, Outfit.rating, Outfit.updated_at).where(
            Outfit.user_id == user_id
        )
    )
    links = await db.execute(
        select(OutfitItem.outfit_id, OutfitItem.item_id)
        .join(Outfit, Outfit.id == OutfitItem.outfit_id)
        .where(Outfit.user_id == user_id)
    )
    wears = await db.execute(
        select(OutfitWear.id, OutfitWear.outfit_id).where(OutfitWear.user_id == user_id)
    )
    types = await db.scalar(
        select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
    )
    return sorted(map(tuple, outfits)), sorted(map(tuple, links)), sorted(map(tuple, wears)), types


async def test_counting_belts_splits_the_wear_that_used_another_belt(
    client, auth_headers, db_session, test_user
):
    shirt, pants, brown, black = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt"
    )
    original = await keyed(db_session, test_user, [shirt, pants, brown], rating=5, name="Office")
    await wear(db_session, test_user, original, [shirt, pants, brown])
    other = await wear(
        db_session, test_user, original, [shirt, pants, black], DAY + timedelta(days=1)
    )
    expected = ids(shirt, pants, black)
    other_id = str(other)
    await db_session.commit()

    report = await preview(client, auth_headers, {"belt": True})

    [result] = report["results"]
    assert (result["outfit_id"], result["made_of"], result["rating"]) == (None, [], None)
    assert sorted(result["item_ids"]) == expected
    assert result["wears_moved_in"] == [{"from_outfit_id": str(original), "wear_ids": [other_id]}]


async def test_not_counting_socks_merges_and_names_the_rating_that_goes(
    client, auth_headers, db_session, test_user
):
    shirt, pants, grey, navy = await closet(
        db_session, test_user, "shirt", "pants", "socks", "socks"
    )
    await set_types(db_session, test_user, {"socks": True})
    older = await keyed(db_session, test_user, [shirt, pants, grey], rating=2, day=0)
    newer = await keyed(db_session, test_user, [shirt, pants, navy], rating=5, day=1)
    await db_session.commit()

    report = await preview(client, auth_headers, {"socks": False})

    [result] = report["results"]
    assert [one["id"] for one in result["made_of"]] == [str(older), str(newer)]
    assert (result["outfit_id"], result["rating"], result["wears_moved_in"]) == (str(older), 5, [])
    assert report["lost"]["ratings"] == [{"outfit_id": str(older), "rating": 2}]


async def test_a_preview_writes_nothing(client, auth_headers, db_session, test_user):
    shirt, pants, grey, navy = await closet(
        db_session, test_user, "shirt", "pants", "socks", "socks"
    )
    user_id = test_user.id
    await set_types(db_session, test_user, {"socks": True})
    first = await keyed(db_session, test_user, [shirt, pants, grey])
    await keyed(db_session, test_user, [shirt, pants, navy], day=1)
    await wear(db_session, test_user, first, [shirt, pants, grey])
    await db_session.commit()
    before = await stored(db_session, user_id)

    report = await preview(client, auth_headers, {"socks": False})

    assert report["results"] and report["token"]
    assert await stored(db_session, user_id) == before


async def mark_worn(db, suggestion_id):
    (await db.get(OutfitSuggestion, suggestion_id)).status = "worn"
    await db.flush()


async def sock_pair(db, user, **older):
    """Two outfits that differ only by their socks, while socks count."""
    shirt, pants, grey, navy = await closet(db, user, "shirt", "pants", "socks", "socks")
    await set_types(db, user, {"socks": True})
    first = await keyed(db, user, [shirt, pants, grey], **older)
    second = await keyed(db, user, [shirt, pants, navy], day=1)
    return first, second, [shirt, pants, grey], [shirt, pants, navy]


async def test_a_never_mark_is_lost_only_when_the_merged_outfit_was_worn(db_session, test_user):
    marked = datetime(2026, 3, 1, tzinfo=UTC)
    first, second, _grey, navy = await sock_pair(db_session, test_user, never_at=marked)
    rule = counting_rule({"socks": False})

    unworn = await plan_regroup(db_session, test_user.id, rule)
    await wear(db_session, test_user, second, navy)
    worn = await plan_regroup(db_session, test_user.id, rule)

    assert unworn.lost.never_marks == []
    assert worn.lost.never_marks == [first]


async def test_two_wears_of_one_day_that_would_become_one_are_listed(db_session, test_user):
    first, second, grey, navy = await sock_pair(db_session, test_user)
    await wear(db_session, test_user, first, grey)
    await wear(db_session, test_user, second, navy)

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"socks": False}))

    [shared] = plan.lost.same_day_wears
    assert (shared["outfit_id"], shared["date"]) == (first, DAY)
    assert shared["item_ids"] == plan.results[0].item_ids


async def test_the_token_changes_when_what_the_plan_would_do_changes(db_session, test_user):
    _first, _second, grey, _navy = await sock_pair(db_session, test_user)
    settings = {"socks": False}
    rule = counting_rule(settings)
    before = (await plan_regroup(db_session, test_user.id, rule)).token(settings)
    same = (await plan_regroup(db_session, test_user.id, rule)).token(settings)

    (red,) = await closet(db_session, test_user, "socks")
    await keyed(db_session, test_user, [*grey[:2], red], day=2)
    after = (await plan_regroup(db_session, test_user.id, rule)).token(settings)

    assert before == same != after


async def test_a_worn_suggestion_follows_its_wear_and_another_stays(db_session, test_user):
    shirt, pants, brown, black = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt"
    )
    original = await keyed(db_session, test_user, [shirt, pants, brown])
    worn_one = await suggestion(db_session, test_user, original)
    await suggestion(db_session, test_user, original)
    await mark_worn(db_session, worn_one)
    await wear(db_session, test_user, original, [shirt, pants, black], suggestion_id=worn_one)

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))

    [move] = plan.moves
    assert move.suggestion_ids == [worn_one]
    assert plan.suggestion_moves == []


async def test_only_outfits_that_held_a_listed_item_are_planned(db_session, test_user):
    first, second, grey, _navy = await sock_pair(db_session, test_user)
    plain = await keyed(db_session, test_user, grey[:2], day=3)
    other_shirt, other_pants, red, green = await closet(
        db_session, test_user, "shirt", "pants", "socks", "socks"
    )
    unlisted = [
        await keyed(db_session, test_user, [other_shirt, other_pants, socks], day=day)
        for day, socks in ((4, red), (5, green))
    ]
    rule = counting_rule({"socks": False})

    plan = await plan_regroup(db_session, test_user.id, rule, item_ids=[grey[2].id])

    [result] = plan.results
    # The outfit that already has the key survives, although it is the newest.
    assert result.made_of == [plain, first]
    assert second not in result.made_of
    assert not set(unlisted).intersection(plan.pieces)


async def test_a_suggestion_follows_its_pieces_only_to_a_key_an_outfit_has(db_session, test_user):
    shirt, pants, brown, black, tan = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt", "belt"
    )
    await set_types(db_session, test_user, {"belt": True})
    original = await keyed(db_session, test_user, [shirt, pants, brown])
    other = await keyed(db_session, test_user, [shirt, pants, black], day=1)
    follows = await suggestion(db_session, test_user, original)
    stays = await suggestion(db_session, test_user, original)
    for suggestion_id, belt in ((follows, black), (stays, tan)):
        row = await db_session.get(OutfitSuggestion, suggestion_id)
        row.proposed_items = [
            {"item_id": str(item.id), "layer_type": None, "position": place}
            for place, item in enumerate((shirt, pants, belt))
        ]
    await db_session.flush()

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))

    assert plan.suggestion_moves == [(follows, (await db_session.get(Outfit, other)).identity_key)]


@pytest.mark.parametrize("length", [2, 3], ids=["swap", "chain-of-three"])
async def test_keys_held_by_each_other_give_one_group_each(db_session, test_user, length):
    items = await closet(db_session, test_user, *["shirt"] * (length + 1))
    outfits = [
        await outfit(db_session, test_user, [items[place]], place) for place in range(length)
    ]
    # Each holds the key of the next one's pieces; a swap closes the circle.
    held = [str(items[place + 1].id) for place in range(length)]
    if length == 2:
        held[1] = str(items[0].id)
    for outfit_id, key in zip(outfits, held, strict=True):
        (await db_session.get(Outfit, outfit_id)).identity_key = key
        await db_session.flush()

    plan = await plan_regroup(db_session, test_user.id, counting_rule({}))

    assert {result.key: result.made_of for result in plan.results} == {
        str(items[place].id): [outfit_id] for place, outfit_id in enumerate(outfits)
    }


async def test_the_merge_loses_what_the_preview_named(db_session, test_user):
    user_id = test_user.id
    relative = await seed_user(db_session)
    first, second, grey, navy = await sock_pair(
        db_session,
        test_user,
        rating=2,
        rated_at=datetime(2026, 3, 1, tzinfo=UTC),
        notes="older words",
        never_at=datetime(2026, 3, 2, tzinfo=UTC),
    )
    newer = await db_session.get(Outfit, second)
    newer.rating, newer.rated_at = 5, datetime(2026, 4, 1, tzinfo=UTC)
    newer.notes = "newer words"
    # Edited at the same moment, so the later-made rating wins although its ID sorts first.
    low, high = sorted([uuid4(), uuid4()])
    for rating_id, outfit_id, rating, month in ((high, first, 1, 3), (low, second, 4, 4)):
        db_session.add(
            FamilyOutfitRating(
                id=rating_id,
                outfit_id=outfit_id,
                user_id=relative.id,
                rating=rating,
                created_at=datetime(2026, month, 1, tzinfo=UTC),
                updated_at=datetime(2026, 5, 1, tzinfo=UTC),
            )
        )
    await wear(db_session, test_user, first, grey)
    await wear(db_session, test_user, second, navy)
    plan = await plan_regroup(db_session, user_id, counting_rule({"socks": False}))
    [result] = plan.results
    survivor, *merged = result.made_of

    report = await merge_outfits(
        db_session, user_id, [MergeGroup(survivor, tuple(merged), result.key, "types_changed")]
    )

    losses = report.outfits
    assert plan.lost.ratings == [
        {"outfit_id": entry.outfit_id, "rating": value}
        for entry in losses
        for name, value in entry.values
        if name == "rating"
    ]
    assert [
        (lost["outfit_id"], lost["user_id"], lost["rating"]) for lost in plan.lost.family_ratings
    ] == [
        (entry.outfit_id, rater, rating)
        for entry in losses
        for rater, rating, _comment in entry.family_ratings
    ]
    assert set(plan.lost.never_marks) == {entry.outfit_id for entry in losses if entry.never_mark}
    kept = (
        await db_session.execute(
            select(Outfit.rating, Outfit.notes, Outfit.never_at).where(Outfit.id == survivor)
        )
    ).one()
    assert (kept.rating, kept.never_at) == (5, None)
    assert all(entry["notes"] in kept.notes for entry in plan.lost.notes)
    assert len(plan.lost.notes) == 2
    days = await db_session.scalars(
        select(OutfitWear.local_date).where(OutfitWear.user_id == user_id)
    )
    assert [entry["date"] for entry in plan.lost.same_day_wears] == list(days) == [DAY]


async def test_another_users_outfits_are_not_planned(db_session, test_user):
    stranger = await seed_user(db_session)
    await sock_pair(db_session, stranger)

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"socks": False}))

    assert plan.results == [] and plan.moves == []


async def test_a_rekey_alone_keeps_a_never_mark_even_on_a_worn_outfit(db_session, test_user):
    marked = datetime(2026, 3, 1, tzinfo=UTC)
    shirt, pants, belt = await closet(db_session, test_user, "shirt", "pants", "belt")
    only = await keyed(db_session, test_user, [shirt, pants, belt], never_at=marked, rating=5)
    await wear(db_session, test_user, only, [shirt, pants, belt])

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))

    [result] = plan.results
    assert (result.never_at, plan.lost.never_marks) == (marked, [])


async def test_a_new_outfit_takes_the_newest_wear_of_all_its_sources(db_session, test_user):
    shirt, pants, brown, black, tan, socks = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt", "belt", "socks"
    )
    first = await keyed(db_session, test_user, [shirt, pants, brown])
    second = await outfit(db_session, test_user, [shirt, pants, tan], 1)
    (await db_session.get(Outfit, second)).identity_key = ",".join(ids(shirt, pants, tan))
    await wear(db_session, test_user, second, [shirt, pants, black], DAY)
    newer = await wear(
        db_session, test_user, first, [shirt, pants, black, socks], DAY + timedelta(days=1)
    )
    # A day collapsed earlier leaves two history rows for each piece.
    db_session.add(
        ItemHistory(item_id=socks.id, outfit_id=first, outfit_wear_id=newer, worn_at=DAY)
    )
    await db_session.flush()

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))

    [result] = [one for one in plan.results if one.outfit_id is None]
    assert sorted(map(str, result.item_ids)) == ids(shirt, pants, black, socks)
    assert len(result.item_ids) == 4
    assert plan.moves[result.moves[0]].source_id == first


async def test_a_suggestion_swapped_away_stays_although_its_wear_moves(db_session, test_user):
    shirt, pants, brown, black = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt"
    )
    original = await keyed(db_session, test_user, [shirt, pants, brown])
    swapped = await suggestion(db_session, test_user, original)
    (await db_session.get(OutfitSuggestion, swapped)).status = "swapped"
    await wear(db_session, test_user, original, [shirt, pants, black], suggestion_id=swapped)

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))

    assert plan.moves[0].suggestion_ids == [] and plan.suggestion_moves == []


async def test_a_rating_and_a_mark_the_survivor_gains_are_listed(db_session, test_user):
    marked = datetime(2026, 3, 1, tzinfo=UTC)
    shirt, pants, grey, navy = await closet(
        db_session, test_user, "shirt", "pants", "socks", "socks"
    )
    await set_types(db_session, test_user, {"socks": True})
    plain = await keyed(db_session, test_user, [shirt, pants, grey])
    await keyed(db_session, test_user, [shirt, pants, navy], day=1, rating=2, never_at=marked)

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"socks": False}))

    assert plan.lost.gained_ratings == [{"outfit_id": plain, "rating": 2}]
    assert plan.lost.gained_never_marks == [plain]


async def test_one_note_under_two_dates_is_not_reported_lost(db_session, test_user):
    await sock_pair(db_session, test_user, notes="2026-01-02: itchy")
    for row in await db_session.scalars(select(Outfit).where(Outfit.user_id == test_user.id)):
        row.notes = row.notes or "2026-01-05: itchy"
    await db_session.flush()

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"socks": False}))

    assert plan.lost.notes == []


async def test_an_item_list_leaves_other_outfits_suggestions_alone(db_session, test_user):
    shirt, pants, brown, black, lone = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt", "shirt"
    )
    await set_types(db_session, test_user, {"belt": True})
    original = await keyed(db_session, test_user, [shirt, pants, brown])
    await keyed(db_session, test_user, [shirt, pants, black], day=1)
    proposed = await suggestion(db_session, test_user, original)
    (await db_session.get(OutfitSuggestion, proposed)).proposed_items = [
        {"item_id": str(item.id), "layer_type": None, "position": place}
        for place, item in enumerate((shirt, pants, black))
    ]
    await db_session.flush()

    plan = await plan_regroup(
        db_session, test_user.id, counting_rule({"belt": True}), item_ids=[lone.id]
    )

    assert plan.suggestion_moves == []


async def test_an_edit_that_the_report_does_not_show_still_changes_the_token(db_session, test_user):
    first, _second, _grey, _navy = await sock_pair(db_session, test_user)
    settings = {"socks": False}
    rule = counting_rule(settings)
    tokens = []
    for name, value in (("season", "winter"), ("name", "Office"), ("notes", "itchy")):
        tokens.append((await plan_regroup(db_session, test_user.id, rule)).token(settings))
        setattr(await db_session.get(Outfit, first), name, value)
        await db_session.flush()
    tokens.append((await plan_regroup(db_session, test_user.id, rule)).token(settings))

    assert len(set(tokens)) == 4


async def test_a_new_outfit_keeps_the_source_order_of_its_pieces(db_session, test_user):
    shirt, pants, brown, black, socks = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt", "socks"
    )
    original = await keyed(db_session, test_user, [pants, shirt, brown])
    await wear(db_session, test_user, original, [shirt, black, pants, socks])

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))

    # The pieces the outfit had keep its order; the others follow by ID.
    assert plan.moves[0].item_ids == [pants.id, shirt.id, *sorted([black.id, socks.id])]


async def test_a_wear_taken_from_two_same_day_wears_keeps_the_occasion_wears_shows(
    client, auth_headers, db_session, test_user
):
    shirt, pants, brown, black = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt"
    )
    original = await keyed(db_session, test_user, [shirt, pants, brown])
    wear_id = await wear(db_session, test_user, original, [shirt, pants, black])
    rows = list(
        await db_session.scalars(select(ItemHistory).where(ItemHistory.outfit_wear_id == wear_id))
    )
    # The newest row has the lowest ID, so ordering by ID alone would take the older occasion.
    for place, (row, identity) in enumerate(
        zip(rows, sorted((uuid4() for _ in rows), reverse=True), strict=True)
    ):
        row.id = identity
        row.occasion = "party" if place == len(rows) - 1 else "office"
        row.created_at = datetime(2026, 3, 10, 8 + place, tzinfo=UTC)
    await db_session.flush()

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"belt": True}))
    await db_session.commit()
    listed = (await client.get("/api/v1/wears", headers=auth_headers)).json()["wears"]

    [shown] = [entry for entry in listed if entry["wear_id"] == str(wear_id)]
    assert plan.moves[0].occasion == shown["outfit"]["occasion"] == "party"


async def test_an_edit_to_any_member_changes_the_token(db_session, test_user):
    first, _second, _grey, _navy = await sock_pair(db_session, test_user)
    settings = {"socks": False}
    rule = counting_rule(settings)
    await db_session.commit()
    before = (await plan_regroup(db_session, test_user.id, rule)).token(settings)

    # Not a column the merge copies, but it decides which member is the newest.
    (await db_session.get(Outfit, first)).reasoning = "warm enough"
    await db_session.flush()

    assert (await plan_regroup(db_session, test_user.id, rule)).token(settings) != before


async def test_a_source_left_with_no_wear_is_named_and_the_shared_day_has_its_pieces(
    client, auth_headers, db_session, test_user
):
    shirt, pants, brown, black, tan = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt", "belt"
    )
    first = await keyed(db_session, test_user, [shirt, pants, brown])
    second = await outfit(db_session, test_user, [shirt, pants, tan], 1)
    (await db_session.get(Outfit, second)).identity_key = ",".join(ids(shirt, pants, tan))
    for source in (first, second):
        await wear(db_session, test_user, source, [shirt, pants, black])
    expected = ids(shirt, pants, black)
    await db_session.commit()

    report = await preview(client, auth_headers, {"belt": True})

    [result] = report["results"]
    moved = {one["from_outfit_id"]: len(one["wear_ids"]) for one in result["wears_moved_in"]}
    assert set(moved) == {str(first), str(second)} and sorted(moved.values()) == [0, 1]
    [shared] = report["lost"]["same_day_wears"]
    assert (shared["outfit_id"], sorted(shared["item_ids"])) == (None, expected)


@pytest.mark.parametrize(
    ("marked_at", "rated_at", "kept"),
    [
        (datetime(2030, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC), True),
        (datetime(2030, 1, 1, tzinfo=UTC), datetime(2031, 1, 1, tzinfo=UTC), False),
        (datetime(2026, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC), False),
    ],
    ids=["set-after-wear-and-rating", "set-before-a-high-rating", "set-before-the-wear"],
)
async def test_the_latest_decision_settles_the_never_mark_of_a_combined_outfit(
    db_session, test_user, marked_at, rated_at, kept
):
    first, second, grey, _navy = await sock_pair(db_session, test_user, never_at=marked_at)
    newer = await db_session.get(Outfit, second)
    newer.rating, newer.rated_at = 5, rated_at
    await wear(db_session, test_user, first, grey)

    plan = await plan_regroup(db_session, test_user.id, counting_rule({"socks": False}))

    [result] = plan.results
    assert result.never_at == (marked_at if kept else None)
    assert plan.lost.never_marks == ([] if kept else [first])
