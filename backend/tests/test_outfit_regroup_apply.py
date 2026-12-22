"""Changing the counting clothing types regroups outfits from their wear records (WAR-44)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from sqlalchemy import select, text, update

from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitIdMap, OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.services.outfit_migration.rows import keep_updated_at
from tests.outfit_migration_helpers import seed_user
from tests.test_outfit_merge_service import DAY, EARLY, closet, outfit, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required
from tests.test_outfit_regroup_preview import (
    ids,
    keyed,
    mark_worn,
    preview,
    set_types,
    sock_pair,
)

APPLY = "/api/v1/users/me/preferences/outfit-types/apply"
PREFERENCES = "/api/v1/users/me/preferences"


async def apply(client, auth_headers, types, token=None):
    if token is None:
        token = (await preview(client, auth_headers, types))["token"]
    return await client.post(
        APPLY, json={"outfit_identity_types": types, "token": token}, headers=auth_headers
    )


async def state(db, user_id):
    """Every column apply writes, read as it is now."""
    queries = [
        select(Outfit.id, Outfit.identity_key, Outfit.rating, Outfit.updated_at).where(
            Outfit.user_id == user_id
        ),
        select(OutfitItem.outfit_id, OutfitItem.item_id)
        .join(Outfit, Outfit.id == OutfitItem.outfit_id)
        .where(Outfit.user_id == user_id),
        select(OutfitWear.id, OutfitWear.outfit_id, OutfitWear.local_date).where(
            OutfitWear.user_id == user_id
        ),
        select(ItemHistory.id, ItemHistory.outfit_id, ItemHistory.outfit_wear_id)
        .join(OutfitWear, OutfitWear.id == ItemHistory.outfit_wear_id)
        .where(OutfitWear.user_id == user_id),
        select(OutfitPhoto.id, OutfitPhoto.outfit_id, OutfitPhoto.wear_id).where(
            OutfitPhoto.user_id == user_id
        ),
        select(OutfitSuggestion.id, OutfitSuggestion.outfit_id).where(
            OutfitSuggestion.user_id == user_id
        ),
        select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id).where(
            OutfitIdMap.user_id == user_id
        ),
        select(ClothingItem.id, ClothingItem.wear_count, ClothingItem.wears_since_wash).where(
            ClothingItem.user_id == user_id
        ),
    ]
    found = [sorted(map(tuple, await db.execute(query)), key=str) for query in queries]
    types = await db.scalar(
        select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
    )
    return [*found, types]


async def belt_history(db, user):
    """One outfit worn twice with different belts, the second wear with a photo and suggestion."""
    shirt, pants, brown, black = await closet(db, user, "shirt", "pants", "belt", "belt")
    original = await keyed(db, user, [shirt, pants, brown], rating=5, notes="Office")
    await wear(db, user, original, [shirt, pants, brown])
    worn_suggestion = await suggestion(db, user, original)
    await mark_worn(db, worn_suggestion)
    other = await wear(
        db,
        user,
        original,
        [shirt, pants, black],
        DAY + timedelta(days=1),
        suggestion_id=worn_suggestion,
        note="second belt",
    )
    db.add(OutfitPhoto(outfit_id=original, user_id=user.id, wear_id=other, paths={}))
    db.add(OutfitPhoto(outfit_id=original, user_id=user.id, paths={}))
    await db.flush()
    return original, other, worn_suggestion, [shirt, pants, black]


async def test_counting_belts_moves_the_other_wear_and_the_original_keeps_its_rating(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    original, other, worn_suggestion, pieces = await belt_history(db_session, test_user)
    expected = ids(*pieces)
    await db_session.commit()
    counts_before = (await state(db_session, user_id))[7]

    response = await apply(client, auth_headers, {"belt": True})

    assert response.status_code == 200, response.text
    found = {
        row.id: row
        for row in await db_session.execute(
            select(Outfit.__table__).where(Outfit.user_id == user_id)
        )
    }
    [new_id] = set(found) - {original}
    kept, made = found[original], found[new_id]
    assert (kept.rating, kept.notes, made.rating, made.notes) == (5, "Office", None, None)
    assert made.identity_key == ",".join(expected)
    assert made.occasion and made.updated_at >= made.created_at
    held = await db_session.scalars(
        select(OutfitItem.item_id).where(OutfitItem.outfit_id == new_id)
    )
    assert sorted(map(str, held)) == expected
    moved_wear = await db_session.scalar(select(OutfitWear.outfit_id).where(OutfitWear.id == other))
    history = await db_session.scalars(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == other)
    )
    assert moved_wear == new_id and set(history) == {new_id}
    photos = dict(
        (
            await db_session.execute(
                select(OutfitPhoto.wear_id, OutfitPhoto.outfit_id).where(
                    OutfitPhoto.user_id == user_id
                )
            )
        ).all()
    )
    assert photos == {other: new_id, None: original}
    moved_suggestion = await db_session.scalar(
        select(OutfitSuggestion.outfit_id).where(OutfitSuggestion.id == worn_suggestion)
    )
    assert moved_suggestion == new_id
    after = await state(db_session, user_id)
    assert after[6] == [] and after[7] == counts_before
    assert after[8] == {"belt": True}


async def test_not_counting_socks_merges_and_the_newest_rating_wins(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    first, second, grey, navy = await sock_pair(db_session, test_user, rating=2, notes="one")
    row = await db_session.get(Outfit, second)
    row.rating = 5
    await wear(db_session, test_user, first, grey)
    await wear(db_session, test_user, second, navy)
    await db_session.commit()

    response = await apply(client, auth_headers, {"socks": False})

    assert response.status_code == 200, response.text
    [kept] = (
        await db_session.execute(select(Outfit.__table__).where(Outfit.user_id == user_id))
    ).all()
    assert (kept.id, kept.rating) == (first, 5)
    after = await state(db_session, user_id)
    assert [row[1] for row in after[2]] == [first]
    assert after[6] == [(second, first)]


async def test_there_and_back_loses_no_wear_photo_or_note(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    await set_types(db_session, test_user, {})
    await belt_history(db_session, test_user)
    await db_session.commit()

    for types in ({"belt": True}, {"belt": False}):
        assert (await apply(client, auth_headers, types)).status_code == 200

    wears = (
        await db_session.scalars(select(OutfitWear.note).where(OutfitWear.user_id == user_id))
    ).all()
    assert sorted(wears, key=str) == [None, "second belt"]
    after = await state(db_session, user_id)
    assert len(after[0]) == 1 and len(after[4]) == 2 and len(after[3]) == 6
    notes = await db_session.scalar(select(Outfit.notes).where(Outfit.user_id == user_id))
    assert "Office" in notes


async def test_a_stale_token_is_refused_and_changes_nothing(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    await belt_history(db_session, test_user)
    await db_session.commit()
    before = await state(db_session, user_id)

    response = await apply(client, auth_headers, {"belt": True}, token="0" * 64)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "REGROUP_PLAN_CHANGED"
    assert await state(db_session, user_id) == before


async def test_a_failure_in_the_middle_leaves_nothing_behind(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    await belt_history(db_session, test_user)
    await db_session.commit()
    before = await state(db_session, user_id)
    token = (await preview(client, auth_headers, {"belt": True}))["token"]

    with patch(
        "app.services.outfit_regroup_service.merge_outfits", side_effect=RuntimeError("boom")
    ):
        try:
            response = await apply(client, auth_headers, {"belt": True}, token=token)
        except RuntimeError:
            pass
        else:
            assert response.status_code == 500

    db_session.expire_all()
    assert await state(db_session, user_id) == before


async def test_preferences_refuses_to_change_the_counting_types_and_reset_keeps_them(
    client, auth_headers, db_session, test_user
):
    await set_types(db_session, test_user, {"belt": True})
    await db_session.commit()

    changed = await client.patch(
        PREFERENCES, json={"outfit_identity_types": {}}, headers=auth_headers
    )
    same = await client.patch(
        PREFERENCES, json={"outfit_identity_types": {"belt": True}}, headers=auth_headers
    )
    reset = await client.post(f"{PREFERENCES}/reset", headers=auth_headers)

    assert changed.status_code == 409, changed.text
    assert changed.json()["detail"]["error_code"] == "OUTFIT_TYPES_NEED_APPLY"
    assert same.status_code == 200 and reset.status_code == 200
    assert reset.json()["outfit_identity_types"] == {"belt": True}


async def test_two_wears_of_one_day_collapse_and_a_never_mark_does_not_reach_a_worn_outfit(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    first, second, grey, navy = await sock_pair(
        db_session, test_user, never_at=datetime(2026, 3, 1, tzinfo=UTC)
    )
    await wear(db_session, test_user, first, grey, note="morning")
    await wear(db_session, test_user, second, navy, note="evening")
    await db_session.commit()

    assert (await apply(client, auth_headers, {"socks": False})).status_code == 200

    [only] = (
        await db_session.scalars(select(OutfitWear.note).where(OutfitWear.user_id == user_id))
    ).all()
    assert "morning" in only and "evening" in only
    never = await db_session.scalar(select(Outfit.never_at).where(Outfit.user_id == user_id))
    assert never is None


async def test_keys_that_swap_are_written_and_another_user_is_untouched(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    stranger = await seed_user(db_session)
    await sock_pair(db_session, stranger)
    stranger_id = stranger.id
    one, two = await closet(db_session, test_user, "shirt", "shirt")
    first = await outfit(db_session, test_user, [one])
    second = await outfit(db_session, test_user, [two], 1)
    for outfit_id, held in ((first, two), (second, one)):
        (await db_session.get(Outfit, outfit_id)).identity_key = str(held.id)
        await db_session.flush()
    expected = {first: str(one.id), second: str(two.id)}
    await db_session.commit()
    theirs = await state(db_session, stranger_id)

    response = await apply(client, auth_headers, {"socks": False})

    assert response.status_code == 200, response.text
    keys = await db_session.execute(
        select(Outfit.id, Outfit.identity_key).where(Outfit.user_id == user_id)
    )
    assert dict(keys.all()) == expected
    assert await state(db_session, stranger_id) == theirs


async def test_a_suggestion_no_wear_names_follows_its_pieces(
    client, auth_headers, db_session, test_user
):
    original, _other, _worn, pieces = await belt_history(db_session, test_user)
    proposed = await suggestion(db_session, test_user, original)
    row = await db_session.get(OutfitSuggestion, proposed)
    row.proposed_items = [
        {"item_id": str(item.id), "layer_type": None, "position": place}
        for place, item in enumerate(pieces)
    ]
    await db_session.commit()

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    moved = await db_session.scalar(
        select(OutfitSuggestion.outfit_id).where(OutfitSuggestion.id == proposed)
    )
    assert moved != original


async def test_a_split_into_an_existing_outfit_leaves_that_outfit_as_it_was(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    _original, other, _worn, pieces = await belt_history(db_session, test_user)
    existing = await outfit(db_session, test_user, pieces, 1)
    row = await db_session.get(Outfit, existing)
    row.identity_key = ",".join(ids(*pieces))
    row.name, row.season, row.card_image_choice = "Night", "winter", "photo"
    await db_session.flush()
    async with keep_updated_at(db_session):
        await db_session.execute(
            update(Outfit).where(Outfit.id == existing).values(updated_at=EARLY)
        )
    await db_session.commit()
    before = await state(db_session, user_id)

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    kept = (await db_session.execute(select(Outfit.__table__).where(Outfit.id == existing))).one()
    assert (kept.name, kept.season, kept.card_image_choice) == ("Night", "winter", "photo")
    assert kept.updated_at == EARLY
    moved_to = await db_session.scalar(select(OutfitWear.outfit_id).where(OutfitWear.id == other))
    assert moved_to == existing
    after = await state(db_session, user_id)
    # No holding outfit leaves a redirect behind, and none is left over.
    assert after[6] == before[6] and len(after[0]) == len(before[0])


async def test_two_outfits_moving_wears_to_one_new_key_make_one_outfit_from_the_newest(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    shirt, pants, brown, black, tan, socks = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt", "belt", "socks"
    )
    first = await keyed(db_session, test_user, [shirt, pants, brown])
    second = await outfit(db_session, test_user, [shirt, pants, tan], 1)
    (await db_session.get(Outfit, second)).identity_key = ",".join(ids(shirt, pants, tan))
    older = await wear(db_session, test_user, second, [shirt, pants, black], DAY, created_at=EARLY)
    newer = await wear(
        db_session, test_user, first, [shirt, pants, black, socks], DAY + timedelta(days=1)
    )
    await db_session.execute(
        update(ItemHistory).where(ItemHistory.outfit_wear_id == newer).values(occasion="party")
    )
    newest_pieces = ids(shirt, pants, black, socks)
    await db_session.commit()

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    made_ids = set(
        await db_session.scalars(
            select(OutfitWear.outfit_id).where(OutfitWear.id.in_([older, newer]))
        )
    )
    [made_id] = made_ids
    assert made_id not in (first, second)
    made = (await db_session.execute(select(Outfit.__table__).where(Outfit.id == made_id))).one()
    assert (made.occasion, made.source, made.created_at) == ("party", OutfitSource.manual, EARLY)
    assert (made.saved_at, made.rating, made.never_at, made.name) == (None, None, None, None)
    held = await db_session.scalars(
        select(OutfitItem.item_id).where(OutfitItem.outfit_id == made_id)
    )
    assert sorted(map(str, held)) == newest_pieces
    assert len((await state(db_session, user_id))[0]) == 3


async def test_apply_while_another_write_holds_the_lock_is_refused(
    client, auth_headers, db_session, async_engine, test_user
):
    user_id = test_user.id
    await belt_history(db_session, test_user)
    await db_session.commit()
    before = await state(db_session, user_id)
    token = (await preview(client, auth_headers, {"belt": True}))["token"]
    await db_session.commit()

    async with async_engine.connect() as other:
        await other.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{user_id}:wear-entry"},
        )
        with patch("app.services.outfit_regroup_service.LOCK_TIMEOUT", "100ms"):
            response = await apply(client, auth_headers, {"belt": True}, token=token)
        await other.rollback()

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "REGROUP_BUSY"
    assert await state(db_session, user_id) == before
