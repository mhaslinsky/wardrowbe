"""GET /wears and worn state read from outfit_wears (WAR-245)."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.auth import create_access_token
from app.models.family import Family
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preview import OutfitPreview
from app.models.user import User
from app.utils.timezone import get_user_today
from tests.identity_helpers import add_users_with_identities
from tests.test_considering import purchase
from tests.test_outfit_read_api import list_records, suggest, wardrobe, wore
from tests.test_wear_undo_feedback import record, worn


async def closet(db, user):
    items = await wardrobe(db, user.id, "t-shirt", "jeans", "sneakers", "boots")
    return [items[name] for name in ("t-shirt", "jeans", "sneakers", "boots")]


async def wears(client, headers, **params):
    response = await client.get("/api/v1/wears", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def get(client, headers, path, **params):
    response = await client.get(f"/api/v1{path}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_two_wears_are_two_entries_with_their_own_pieces_notes_and_photos(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, sneakers, boots = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans, sneakers])
    outfit.rating = 4
    today = get_user_today(test_user)
    earlier = await worn(db_session, outfit, today - timedelta(days=2), [shirt, jeans, sneakers])
    later = await worn(db_session, outfit, today, [shirt, jeans, boots])
    earlier.note, later.note = "first", "second"
    db_session.add(
        OutfitPhoto(
            outfit_id=outfit.id,
            user_id=test_user.id,
            wear_id=earlier.id,
            paths={"image_path": "photos/earlier.jpg"},
        )
    )
    await db_session.commit()

    body = await wears(client, auth_headers)

    first, second = body["wears"]
    assert (body["total"], first["wear_id"], second["wear_id"]) == (
        2,
        str(later.id),
        str(earlier.id),
    )
    for entry, wear in ((first, later), (second, earlier)):
        reply = entry["outfit"]
        assert entry["local_date"] == wear.local_date.isoformat()
        assert reply["id"] == str(outfit.id)
        assert reply["scheduled_for"] == entry["local_date"]
        assert reply["status"] == "accepted"
        assert (reply["replaces_outfit_id"], reply["cloned_from_outfit_id"]) == (None, None)
        assert reply["feedback"]["worn_at"] == entry["local_date"]
        assert (reply["feedback"]["comment"], reply["feedback"]["rating"]) == (wear.note, 4)
    assert {item["id"] for item in first["outfit"]["items"]} == {
        str(shirt.id),
        str(jeans.id),
        str(boots.id),
    }
    assert {item["id"] for item in second["outfit"]["items"]} == {
        str(shirt.id),
        str(jeans.id),
        str(sneakers.id),
    }
    assert first["outfit"]["selfie_photo"] is None
    assert "earlier.jpg" in second["outfit"]["selfie_photo"]["image_url"]


async def test_a_wear_on_an_outfit_with_no_feedback_row_reads_as_worn(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, *_ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    today = get_user_today(test_user)
    wear = await worn(db_session, outfit, today, [shirt, jeans])
    wear.note = "warm enough"
    await db_session.commit()

    reply = await get(client, auth_headers, f"/outfits/{outfit.id}")
    listed = await get(client, auth_headers, "/outfits", worn=True)
    (card,) = (await list_records(client, auth_headers))["outfits"]

    for feedback in (reply["feedback"], listed["outfits"][0]["feedback"], card["feedback"]):
        assert (feedback["worn_at"], feedback["comment"]) == (today.isoformat(), "warm enough")


async def test_two_wears_on_one_day_page_without_a_gap_or_repeat(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, sneakers, _ = await closet(db_session, test_user)
    today = get_user_today(test_user)
    made = []
    for pieces in ([shirt, jeans], [shirt, sneakers]):
        outfit = await record(db_session, test_user, pieces)
        made.append(str((await worn(db_session, outfit, today, pieces)).id))

    pages = [await wears(client, auth_headers, page=page, page_size=1) for page in (1, 2)]

    assert [page["wears"][0]["wear_id"] for page in pages] == sorted(made, reverse=True)
    assert [page["has_more"] for page in pages] == [True, False]


async def test_wears_are_filtered_by_date(client, db_session, test_user, auth_headers):
    shirt, jeans, *_ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    today = get_user_today(test_user)
    days = [today - timedelta(days=back) for back in (3, 2, 1)]
    for day in days:
        await worn(db_session, outfit, day, [shirt, jeans])

    async def dates(**params):
        return [
            entry["local_date"] for entry in (await wears(client, auth_headers, **params))["wears"]
        ]

    assert await dates(date_from=days[1], date_to=days[2]) == [str(days[2]), str(days[1])]
    assert await dates(before=days[1]) == [str(days[0])]


async def test_a_wear_is_counted_once_while_a_copy_exists(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, *_ = await closet(db_session, test_user)
    saved = await client.post(
        "/api/v1/outfits/studio",
        json={"items": [str(shirt.id), str(jeans.id)], "occasion": "casual", "name": "Look"},
        headers=auth_headers,
    )
    outfit_id = saved.json()["id"]
    # An undated outfit is never its own wear, so log_worn writes a copy beside it.
    await wore(client, auth_headers, outfit_id, get_user_today(test_user), [shirt, jeans])

    (entry,) = (await wears(client, auth_headers))["wears"]
    listed = await get(client, auth_headers, "/outfits", worn=True)
    grouped = await get(client, auth_headers, "/outfits", group=True)
    every = await get(client, auth_headers, "/outfits")

    # The copy would show the same wear a second time.
    assert [row["id"] for row in every["outfits"]] == [outfit_id]
    assert entry["outfit"]["id"] == outfit_id
    assert listed["total"] == 1
    assert [row["id"] for row in listed["outfits"]] == [entry["outfit"]["id"]]
    assert sum(row["wear_count"] for row in grouped["outfits"]) == 1


async def test_a_wear_with_no_history_lists_no_pieces(client, db_session, test_user, auth_headers):
    shirt, jeans, *_ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    await worn(db_session, outfit, get_user_today(test_user), [])

    (entry,) = (await wears(client, auth_headers))["wears"]

    assert entry["outfit"]["items"] == []


async def test_a_worn_outfit_is_protected_from_unowned_pieces(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, sneakers, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    outfit.status = "pending"
    await worn(db_session, outfit, get_user_today(test_user), [shirt, jeans])
    considering, _ = await purchase(db_session, test_user)
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{outfit.id}",
        json={"items": [str(shirt.id), str(considering.id)]},
        headers=auth_headers,
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "OUTFIT_WORN_IMMUTABLE"


async def test_the_ai_filter_reads_suggestions_only(client, db_session, test_user, auth_headers):
    shirt, jeans, sneakers, _ = await closet(db_session, test_user)
    day = get_user_today(test_user)
    suggested = await suggest(db_session, test_user, [shirt, jeans], day)
    # Scheduled by its own column, with nothing ever suggested.
    db_session.add(Outfit(user_id=test_user.id, identity_key=str(uuid4()), occasion="casual"))
    await db_session.commit()

    body = await list_records(client, auth_headers, view="all", source="scheduled,on_demand")

    assert [row["id"] for row in body["outfits"]] == [str(suggested.outfit_id)]


async def relative_of(db, user):
    family = Family(name="Home", created_by=user.id, invite_code=uuid4().hex[:8])
    db.add(family)
    await db.flush()
    other = User(
        id=uuid4(),
        external_id=str(uuid4()),
        email=f"{uuid4()}@example.com",
        display_name="Relative",
    )
    (identity,) = await add_users_with_identities(db, other)
    user.family_id = other.family_id = family.id
    await db.commit()
    return other, identity


async def test_a_family_member_sees_the_worn_date_without_the_note_or_wore_instead(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, sneakers, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    outfit.rating = 4
    today = get_user_today(test_user)
    # The family view lists dated outfits only.
    outfit.scheduled_for = today
    wear = await worn(db_session, outfit, today, [shirt, sneakers])
    wear.note, wear.wore_instead_item_ids = "itchy", [str(sneakers.id)]
    relative, identity = await relative_of(db_session, test_user)
    theirs = {"Authorization": f"Bearer {create_access_token(relative.id, identity.id)}"}

    (seen,) = (await get(client, theirs, "/outfits", family_member_id=test_user.id))["outfits"]
    (own,) = (await get(client, auth_headers, "/outfits"))["outfits"]

    assert seen["feedback"] == {
        "rating": 4,
        "comment": None,
        "worn_at": today.isoformat(),
        "actually_worn": True,
        "wore_instead_items": None,
    }
    assert own["feedback"]["comment"] == "itchy"
    assert [item["id"] for item in own["feedback"]["wore_instead_items"]] == [str(sneakers.id)]


async def test_another_persons_wears_are_never_listed(client, db_session, test_user, auth_headers):
    shirt, jeans, *_ = await closet(db_session, test_user)
    today = get_user_today(test_user)
    mine = await record(db_session, test_user, [shirt, jeans])
    wear = await worn(db_session, mine, today, [shirt, jeans])
    relative, _ = await relative_of(db_session, test_user)
    pieces = await closet(db_session, relative)
    theirs = await record(db_session, relative, pieces[:2])
    await worn(db_session, theirs, today, pieces[:2])

    body = await wears(client, auth_headers)

    assert (body["total"], [entry["wear_id"] for entry in body["wears"]]) == (1, [str(wear.id)])


async def test_extra_worn_pieces_sort_after_every_outfit_piece_when_positions_have_gaps(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, boots = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    link = await db_session.scalar(
        select(OutfitItem).where(OutfitItem.outfit_id == outfit.id, OutfitItem.item_id == jeans.id)
    )
    link.position = 5
    await worn(db_session, outfit, get_user_today(test_user), [boots, jeans, shirt])

    (entry,) = (await wears(client, auth_headers))["wears"]

    assert [item["id"] for item in entry["outfit"]["items"]] == [
        str(shirt.id),
        str(jeans.id),
        str(boots.id),
    ]


async def test_outfit_replies_flag_a_replacement_for_its_owner_only(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, sneakers, _ = await closet(db_session, test_user)
    today = get_user_today(test_user)
    swapped = await record(db_session, test_user, [shirt, jeans])
    plain = await record(db_session, test_user, [shirt, sneakers])
    swapped.scheduled_for = plain.scheduled_for = today
    wear = await worn(db_session, swapped, today, [shirt, jeans])
    wear.wore_instead_item_ids = [str(jeans.id)]
    wear.worn_with_modifications = True
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=swapped.id,
        suggested_for=today,
        origin="on_demand",
        status="swapped",
    )
    db_session.add(suggestion)
    await db_session.flush()
    wear.suggestion_id = suggestion.id
    relative, identity = await relative_of(db_session, test_user)
    theirs = {"Authorization": f"Bearer {create_access_token(relative.id, identity.id)}"}

    listed = await get(client, auth_headers, "/outfits")
    single = await get(client, auth_headers, f"/outfits/{swapped.id}")
    (card,) = (await wears(client, auth_headers))["wears"]
    seen = await get(client, theirs, "/outfits", family_member_id=test_user.id)

    flags = {row["id"]: row["is_replacement"] for row in listed["outfits"]}
    assert flags == {str(swapped.id): True, str(plain.id): False}
    assert single["is_replacement"] is True
    assert card["outfit"]["is_replacement"] is True
    assert {row["is_replacement"] for row in seen["outfits"]} == {False}


async def test_a_suggestion_worn_as_shown_is_unmodified_and_named_by_its_wear(
    client, auth_headers, db_session, test_user
):
    today = get_user_today(test_user)
    kit = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    suggestion = await suggest(db_session, test_user, list(kit.values()), today)
    suggestion.status = "skipped"
    await db_session.commit()

    worn = await client.post(f"/api/v1/suggestions/{suggestion.id}/wear", headers=auth_headers)
    listed = await client.get("/api/v1/wears", headers=auth_headers)

    assert worn.status_code == 200, worn.text
    (entry,) = listed.json()["wears"]
    assert (entry["suggestion_id"], entry["swapped_suggestion_id"]) == (str(suggestion.id), None)
    assert not entry["outfit"]["feedback"]["wore_instead_items"]
    stored = await db_session.scalar(select(OutfitWear).where(OutfitWear.user_id == test_user.id))
    assert not stored.worn_with_modifications


def stored_photo(outfit, user, name, wear=None):
    return OutfitPhoto(
        outfit_id=outfit.id,
        user_id=user.id,
        wear_id=wear.id if wear else None,
        paths={"image_path": f"photos/{name}.jpg"},
    )


async def test_a_photo_added_before_the_outfit_was_marked_worn_is_shown(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    outfit.selfie_paths = {"image_path": "photos/before.jpg"}
    db_session.add(stored_photo(outfit, test_user, "before"))
    await worn(db_session, outfit, get_user_today(test_user), [shirt, jeans])
    await db_session.commit()

    reply = (await wears(client, auth_headers))["wears"][0]["outfit"]

    assert "before.jpg" in reply["card_image_url"]
    assert "before.jpg" in reply["selfie_photo"]["image_url"]
    assert reply["other_day_photo_url"] is None


async def test_a_wears_own_photo_comes_before_a_newer_photo_of_no_day(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    wear = await worn(db_session, outfit, get_user_today(test_user), [shirt, jeans])
    db_session.add(stored_photo(outfit, test_user, "own", wear))
    await db_session.commit()
    db_session.add(stored_photo(outfit, test_user, "later"))
    outfit.selfie_paths = {"image_path": "photos/later.jpg"}
    await db_session.commit()

    reply = (await wears(client, auth_headers))["wears"][0]["outfit"]

    assert "own.jpg" in reply["card_image_url"]
    assert reply["other_day_photo_url"] is None


async def test_a_photo_from_another_day_is_given_apart_from_the_days_picture(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    today = get_user_today(test_user)
    earlier = await worn(db_session, outfit, today - timedelta(days=2), [shirt, jeans])
    await worn(db_session, outfit, today, [shirt, jeans])
    db_session.add(stored_photo(outfit, test_user, "earlier", earlier))
    outfit.selfie_paths = {"image_path": "photos/earlier.jpg"}
    await db_session.commit()

    first, second = (await wears(client, auth_headers))["wears"]

    assert (first["outfit"]["card_image_url"], first["outfit"]["selfie_photo"]) == (None, None)
    assert "earlier.jpg" in first["outfit"]["other_day_photo_url"]
    assert "earlier.jpg" in second["outfit"]["card_image_url"]
    assert second["outfit"]["other_day_photo_url"] is None

    # A removed card photo leaves the other days' photos usable.
    outfit.selfie_paths = None
    await db_session.commit()
    first = (await wears(client, auth_headers))["wears"][0]["outfit"]
    assert "earlier.jpg" in first["other_day_photo_url"]


@pytest.mark.parametrize("drawn", [True, False])
async def test_a_chosen_ai_picture_keeps_winning_over_every_photo(
    client, db_session, test_user, auth_headers, drawn
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    outfit.card_image_choice = "preview"
    outfit.selfie_paths = {"image_path": "photos/mine.jpg"}
    db_session.add(stored_photo(outfit, test_user, "mine"))
    if drawn:
        db_session.add(
            OutfitPreview(
                outfit_id=outfit.id,
                user_id=test_user.id,
                paths={"image_path": "photos/drawn.jpg"},
            )
        )
    await worn(db_session, outfit, get_user_today(test_user), [shirt, jeans])
    await db_session.commit()

    reply = (await wears(client, auth_headers))["wears"][0]["outfit"]

    assert reply["other_day_photo_url"] is None
    if drawn:
        assert "drawn.jpg" in reply["card_image_url"]
    else:
        assert reply["card_image_url"] is None


async def test_an_outfit_without_a_photo_has_no_picture(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    await worn(db_session, outfit, get_user_today(test_user), [shirt, jeans])
    await db_session.commit()

    reply = (await wears(client, auth_headers))["wears"][0]["outfit"]

    assert (reply["card_image_url"], reply["other_day_photo_url"]) == (None, None)


async def test_a_photo_of_no_day_stands_only_for_the_day_it_was_added(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    test_user.timezone = "America/New_York"
    # An evening in New York, already the next day in UTC.
    photo = stored_photo(outfit, test_user, "evening")
    photo.created_at = datetime(2026, 10, 2, 2, 0, tzinfo=UTC)
    db_session.add(photo)
    await worn(db_session, outfit, date(2026, 10, 1), [shirt, jeans])
    await worn(db_session, outfit, date(2026, 10, 2), [shirt, jeans])
    await db_session.commit()

    later, added = (await wears(client, auth_headers))["wears"]

    assert "evening.jpg" in added["outfit"]["card_image_url"]
    assert (later["outfit"]["card_image_url"], later["outfit"]["selfie_photo"]) == (None, None)
    assert "evening.jpg" in later["outfit"]["other_day_photo_url"]


async def test_another_persons_photo_of_the_outfit_is_never_shown(
    client, db_session, test_user, auth_headers
):
    shirt, jeans, _, _ = await closet(db_session, test_user)
    outfit = await record(db_session, test_user, [shirt, jeans])
    other, _ = await relative_of(db_session, test_user)
    db_session.add(stored_photo(outfit, other, "theirs"))
    await worn(db_session, outfit, get_user_today(test_user), [shirt, jeans])
    await db_session.commit()

    reply = (await wears(client, auth_headers))["wears"][0]["outfit"]

    assert (reply["card_image_url"], reply["other_day_photo_url"]) == (None, None)
