from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today
from tests.test_wear_service import source

SUGGESTIONS = "/api/v1/suggestions"


async def closet(db, user):
    """Shirt, jeans and two pairs each of shoes and socks, keyed by name."""
    types = {
        "shirt": "t-shirt",
        "jeans": "jeans",
        "sneakers": "sneakers",
        "boots": "boots",
        "white_socks": "socks",
        "grey_socks": "socks",
    }
    items = {
        name: ClothingItem(
            id=uuid4(),
            user_id=user.id,
            type=item_type,
            image_path=f"test/{name}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
        )
        for name, item_type in types.items()
    }
    db.add_all(items.values())
    await db.flush()
    return items


async def suggest(db, user, items, names, day=None):
    proposed = [
        {"item_id": str(items[name].id), "layer_type": None, "position": position}
        for position, name in enumerate(names)
    ]
    suggestion = await SuggestionService(db).record(
        user,
        proposed,
        "on_demand",
        day or get_user_today(user),
        None,
        "casual",
        None,
        None,
    )
    await db.commit()
    return suggestion


async def reload(db, model, row_id):
    return await db.scalar(
        select(model).where(model.id == row_id).execution_options(populate_existing=True)
    )


async def test_not_today_leaves_the_outfit_eligible(client, db_session, test_user, auth_headers):
    items = await closet(db_session, test_user)
    dismissed = await suggest(db_session, test_user, items, ["shirt", "jeans", "sneakers"])
    other = await suggest(db_session, test_user, items, ["shirt", "jeans", "boots"])

    response = await client.post(
        f"{SUGGESTIONS}/{dismissed.id}/not-today",
        json={"comment": "Too warm for this"},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "not_today"
    row = await reload(db_session, OutfitSuggestion, dismissed.id)
    assert (row.status, row.dismiss_comment) == ("not_today", "Too warm for this")
    assert row.responded_at is not None
    outfit = await reload(db_session, Outfit, dismissed.outfit_id)
    assert outfit.never_at is None
    assert (await reload(db_session, OutfitSuggestion, other.id)).status == "suggested"

    repeat = await client.post(f"{SUGGESTIONS}/{dismissed.id}/not-today", headers=auth_headers)
    assert repeat.status_code == 409
    assert repeat.json()["detail"]["error_code"] == "SUGGESTION_CLOSED"


async def test_a_dismiss_note_reaches_the_ai(client, db_session, test_user, auth_headers):
    items = await closet(db_session, test_user)
    dismissed = await suggest(db_session, test_user, items, ["shirt", "jeans", "sneakers"])

    response = await client.post(
        f"{SUGGESTIONS}/{dismissed.id}/never",
        json={"comment": "  The jeans are too baggy  "},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    notes = await RecommendationService(db_session)._get_recent_outfit_notes(test_user)
    assert [note["comment"] for note in notes] == ["The jeans are too baggy"]


async def test_never_excludes_the_outfit_until_it_is_worn(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    banned = await suggest(db_session, test_user, items, ["shirt", "jeans", "sneakers"], tomorrow)
    again = await suggest(db_session, test_user, items, ["shirt", "jeans", "sneakers"])
    assert again.outfit_id == banned.outfit_id

    response = await client.post(f"{SUGGESTIONS}/{banned.id}/never", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert (await reload(db_session, OutfitSuggestion, banned.id)).status == "not_today"
    assert (await reload(db_session, Outfit, banned.outfit_id)).never_at is not None

    worn = await client.post(f"{SUGGESTIONS}/{again.id}/wear", headers=auth_headers)

    assert worn.status_code == 200, worn.text
    assert (await reload(db_session, Outfit, banned.outfit_id)).never_at is None


async def test_a_one_star_rating_does_not_set_never(client, db_session, test_user, auth_headers):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, ["shirt", "jeans", "sneakers"])
    worn = await client.post(f"{SUGGESTIONS}/{suggestion.id}/wear", headers=auth_headers)
    assert worn.status_code == 200, worn.text
    wear = await reload(db_session, OutfitWear, worn.json()["wear_id"])
    legacy_id = await db_session.scalar(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == wear.id).limit(1)
    )

    rated = await client.post(
        f"/api/v1/outfits/{legacy_id}/feedback", json={"rating": 1}, headers=auth_headers
    )

    assert rated.status_code == 200, rated.text
    feedback = await db_session.scalar(
        select(UserFeedback)
        .where(UserFeedback.outfit_id == legacy_id)
        .execution_options(populate_existing=True)
    )
    assert feedback.rating == 1
    outfit_ids = {wear.outfit_id, legacy_id}
    never = await db_session.scalars(
        select(Outfit.never_at)
        .where(Outfit.id.in_(outfit_ids))
        .execution_options(populate_existing=True)
    )
    assert list(never) == [None] * len(outfit_ids)


async def test_a_shoe_swap_marks_the_suggestion_swapped_and_wears_the_other_outfit(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(
        db_session, test_user, items, ["shirt", "jeans", "sneakers", "white_socks"]
    )
    with_boots = await suggest(
        db_session,
        test_user,
        items,
        ["shirt", "jeans", "boots"],
        get_user_today(test_user) + timedelta(days=1),
    )
    worn_ids = [str(items[name].id) for name in ("shirt", "jeans", "boots", "white_socks")]

    response = await client.post(
        f"{SUGGESTIONS}/{suggestion.id}/wear", json={"item_ids": worn_ids}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outfit_id"] == str(with_boots.outfit_id)
    assert body["suggestion"]["status"] == "swapped"
    wear = await reload(db_session, OutfitWear, body["wear_id"])
    assert (wear.outfit_id, wear.suggestion_id) == (with_boots.outfit_id, suggestion.id)
    row = await reload(db_session, OutfitSuggestion, suggestion.id)
    assert row.status == "swapped"
    assert row.wore_instead_item_ids == [str(items["boots"].id)]
    worn_items = await db_session.scalars(
        select(ItemHistory.item_id).where(ItemHistory.outfit_wear_id == wear.id)
    )
    assert {str(item_id) for item_id in worn_items} == set(worn_ids)


async def test_a_sock_swap_keeps_the_outfit(client, db_session, test_user, auth_headers):
    items = await closet(db_session, test_user)
    suggestion = await suggest(
        db_session, test_user, items, ["shirt", "jeans", "sneakers", "white_socks"]
    )
    worn_ids = [str(items[name].id) for name in ("shirt", "jeans", "sneakers", "grey_socks")]

    response = await client.post(
        f"{SUGGESTIONS}/{suggestion.id}/wear", json={"item_ids": worn_ids}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outfit_id"] == str(suggestion.outfit_id)
    assert body["suggestion"]["status"] == "worn"
    wear = await reload(db_session, OutfitWear, body["wear_id"])
    assert (wear.outfit_id, wear.suggestion_id) == (suggestion.outfit_id, suggestion.id)
    worn_items = await db_session.scalars(
        select(ItemHistory.item_id).where(ItemHistory.outfit_wear_id == wear.id)
    )
    assert {str(item_id) for item_id in worn_items} == set(worn_ids)


@pytest.mark.usefixtures("before_cutover")
async def test_rejecting_a_dated_outfit_marks_its_suggestion_not_today(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    today = get_user_today(test_user)
    names = ["shirt", "jeans", "sneakers"]
    kept = await suggest(db_session, test_user, items, names)
    legacy = await source(db_session, test_user, [items[name].id for name in names], day=today)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/outfits/{legacy.id}/reject",
        json={"comment": "Not with these shoes"},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    row = await reload(db_session, OutfitSuggestion, kept.id)
    assert (row.status, row.dismiss_comment) == ("not_today", "Not with these shoes")
    assert (await reload(db_session, Outfit, kept.outfit_id)).never_at is None


@pytest.mark.parametrize("open_suggestion", [True, False], ids=["suggested", "unsuggested"])
@pytest.mark.usefixtures("before_cutover")
async def test_a_legacy_reject_note_reaches_the_ai_once(
    client, db_session, test_user, auth_headers, open_suggestion
):
    items = await closet(db_session, test_user)
    today = get_user_today(test_user)
    if open_suggestion:
        suggestion = await suggest(db_session, test_user, items, SOCKED)
    legacy = await source(db_session, test_user, [items[name].id for name in SOCKED], day=today)
    await db_session.commit()

    for _attempt in range(2):
        rejected = await client.post(
            f"/api/v1/outfits/{legacy.id}/reject",
            json={"comment": "Not with these shoes"},
            headers=auth_headers,
        )
        assert rejected.status_code == 200, rejected.text

    notes = await RecommendationService(db_session)._get_recent_outfit_notes(test_user)
    assert [note["comment"] for note in notes] == ["Not with these shoes"]
    outfit_notes = (await reload(db_session, Outfit, legacy.id)).notes
    if open_suggestion:
        row = await reload(db_session, OutfitSuggestion, suggestion.id)
        assert row.dismiss_comment == "Not with these shoes"
        assert outfit_notes is None
    else:
        assert outfit_notes == "Not with these shoes"


@pytest.mark.parametrize("open_suggestion", [True, False], ids=["suggested", "unsuggested"])
@pytest.mark.usefixtures("before_cutover")
async def test_a_reject_without_a_note_changes_no_notes(
    client, db_session, test_user, auth_headers, open_suggestion
):
    items = await closet(db_session, test_user)
    today = get_user_today(test_user)
    if open_suggestion:
        suggestion = await suggest(db_session, test_user, items, SOCKED)
        suggestion.dismiss_comment = "Said earlier"
    legacy = await source(db_session, test_user, [items[name].id for name in SOCKED], day=today)
    legacy.notes = "Kept"
    await db_session.commit()

    rejected = await client.post(f"/api/v1/outfits/{legacy.id}/reject", headers=auth_headers)

    assert rejected.status_code == 200, rejected.text
    assert (await reload(db_session, Outfit, legacy.id)).notes == "Kept"
    if open_suggestion:
        row = await reload(db_session, OutfitSuggestion, suggestion.id)
        assert (row.status, row.dismiss_comment) == ("not_today", "Said earlier")


async def test_dismissing_another_users_suggestion_is_not_found(
    client, db_session, test_user, auth_headers
):
    other_user = User(email=f"{uuid4()}@example.com", display_name="Other user")
    db_session.add(other_user)
    await db_session.flush()
    items = await closet(db_session, other_user)
    theirs = await suggest(db_session, other_user, items, ["shirt", "jeans", "sneakers"])

    response = await client.post(f"{SUGGESTIONS}/{theirs.id}/never", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["detail"]["error_code"] == "SUGGESTION_NOT_FOUND"
    assert (await reload(db_session, OutfitSuggestion, theirs.id)).status == "suggested"
    assert (await reload(db_session, Outfit, theirs.outfit_id)).never_at is None


SOCKED = ["shirt", "jeans", "sneakers"]


async def sock_variants(db, user, items):
    """Two open cards that share one outfit; the grey one sorts first by created_at."""
    white = await suggest(db, user, items, [*SOCKED, "white_socks"])
    grey = await suggest(db, user, items, [*SOCKED, "grey_socks"])
    assert grey.outfit_id == white.outfit_id
    grey.created_at = white.created_at - timedelta(minutes=1)
    await db.commit()
    return white, grey


async def test_dismissing_a_past_day_suggestion_is_closed(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    yesterday = get_user_today(test_user) - timedelta(days=1)
    stale = await suggest(db_session, test_user, items, SOCKED, yesterday)

    response = await client.post(f"{SUGGESTIONS}/{stale.id}/not-today", headers=auth_headers)

    assert response.status_code == 409
    assert response.json()["detail"]["error_code"] == "SUGGESTION_CLOSED"
    assert (await reload(db_session, OutfitSuggestion, stale.id)).status == "suggested"


async def test_a_not_today_note_leaves_the_outfit_feedback_alone(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    dismissed = await suggest(db_session, test_user, items, SOCKED)
    db_session.add(
        UserFeedback(outfit_id=dismissed.outfit_id, accepted=True, comment="Great with a jacket")
    )
    await db_session.commit()

    response = await client.post(
        f"{SUGGESTIONS}/{dismissed.id}/not-today",
        json={"comment": "Too warm today"},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    feedback = await db_session.scalar(
        select(UserFeedback)
        .where(UserFeedback.outfit_id == dismissed.outfit_id)
        .execution_options(populate_existing=True)
    )
    assert (feedback.accepted, feedback.comment) == (True, "Great with a jacket")
    notes = await RecommendationService(db_session)._get_recent_outfit_notes(test_user)
    [dismiss_note] = notes
    assert dismiss_note["comment"] == "Too warm today"
    assert [item["type"] for item in dismiss_note["items"]] == ["t-shirt", "jeans", "sneakers"]


async def test_a_counting_swap_marks_the_acted_on_card_swapped_and_its_sibling_skipped(
    db_session, test_user
):
    items = await closet(db_session, test_user)
    white, grey = await sock_variants(db_session, test_user, items)
    canonical = await WearService(db_session)._load(test_user.id, white.outfit_id)
    worn_ids = [items[name].id for name in ("shirt", "jeans", "boots", "white_socks")]

    await WearService(db_session).log_worn(
        test_user, canonical, get_user_today(test_user), worn_ids, caller="wore_instead"
    )
    await db_session.commit()

    assert (await reload(db_session, OutfitSuggestion, white.id)).status == "swapped"
    assert (await reload(db_session, OutfitSuggestion, grey.id)).status == "skipped"


async def test_rejecting_one_sock_variant_leaves_the_other_open(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    today = get_user_today(test_user)
    legacy = await source(
        db_session, test_user, [items[name].id for name in [*SOCKED, "white_socks"]], day=today
    )
    proposed = [
        {"item_id": str(items[name].id), "layer_type": None, "position": position}
        for position, name in enumerate([*SOCKED, "white_socks"])
    ]
    service = SuggestionService(db_session)
    white = await service.record(
        test_user, proposed, "on_demand", today, None, "casual", None, None, adopt_outfit=legacy
    )
    await db_session.commit()
    grey = await suggest(db_session, test_user, items, [*SOCKED, "grey_socks"])
    assert grey.outfit_id == white.outfit_id == legacy.id
    grey.created_at = white.created_at - timedelta(minutes=1)
    await db_session.commit()

    response = await client.post(f"/api/v1/outfits/{legacy.id}/reject", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert (await reload(db_session, OutfitSuggestion, white.id)).status == "not_today"
    assert (await reload(db_session, OutfitSuggestion, grey.id)).status == "suggested"


async def test_a_once_rejected_outfit_can_still_be_worn_from_its_suggestion(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    outfit = await reload(db_session, Outfit, suggestion.outfit_id)
    outfit.status = OutfitStatus.rejected
    await db_session.commit()

    response = await client.post(f"{SUGGESTIONS}/{suggestion.id}/wear", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["suggestion"]["status"] == "worn"


async def test_wearing_the_second_sock_variant_as_proposed_is_unmodified(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    white, grey = await sock_variants(db_session, test_user, items)

    response = await client.post(f"{SUGGESTIONS}/{grey.id}/wear", headers=auth_headers)

    assert response.status_code == 200, response.text
    wear = await reload(db_session, OutfitWear, response.json()["wear_id"])
    assert (wear.suggestion_id, wear.worn_with_modifications) == (grey.id, False)
    assert (await reload(db_session, OutfitSuggestion, white.id)).status == "skipped"


async def test_wearing_a_not_today_suggestion_marks_it_worn(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    dismissed = await client.post(f"{SUGGESTIONS}/{suggestion.id}/not-today", headers=auth_headers)
    assert dismissed.status_code == 200, dismissed.text

    response = await client.post(f"{SUGGESTIONS}/{suggestion.id}/wear", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["suggestion"]["status"] == "worn"
    wear = await reload(db_session, OutfitWear, response.json()["wear_id"])
    assert wear.suggestion_id == suggestion.id
