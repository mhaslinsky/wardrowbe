import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select

from app import database
from app.main import app
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import Outfit, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.trip import Trip
from app.models.user import User
from app.services.item_service import ItemService
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_image_undo_replace import RED, _jpeg_bytes
from tests.test_outfit_photos import photo
from tests.test_outfit_wear_history import _items
from tests.test_wear_service import source


async def wear_state(db, user_id):
    await db.flush()
    statements = (
        select(Outfit.id, Outfit.identity_key, Outfit.never_at)
        .where(Outfit.user_id == user_id)
        .order_by(Outfit.id),
        select(OutfitWear.__table__).where(OutfitWear.user_id == user_id).order_by(OutfitWear.id),
        select(ItemHistory.__table__)
        .join(ClothingItem)
        .where(ClothingItem.user_id == user_id)
        .order_by(ItemHistory.id),
        select(OutfitSuggestion.__table__)
        .where(OutfitSuggestion.user_id == user_id)
        .order_by(OutfitSuggestion.id),
        select(ClothingItem.id, ClothingItem.wear_count)
        .where(ClothingItem.user_id == user_id)
        .order_by(ClothingItem.id),
    )
    return [list(await db.execute(statement)) for statement in statements]


@pytest.mark.usefixtures("before_cutover")
async def test_wore_retry_and_conflict_leave_wear_state_unchanged(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items[:2], day=today)
    repeat = await source(db_session, test_user, items[:2], day=today)
    rival = await source(db_session, test_user, items[1:], day=today)
    for outfit in (original, repeat, rival):
        outfit.never_at = datetime.now(UTC)
        db_session.add(
            OutfitSuggestion(
                user_id=test_user.id, outfit_id=outfit.id, suggested_for=today, origin="on_demand"
            )
        )
    await db_session.commit()

    async def wore(outfit):
        return await client.post(
            f"/api/v1/outfits/{outfit.id}/wore",
            json={"date": today.isoformat()},
            headers=auth_headers,
        )

    created = await wore(original)
    assert created.status_code == 200, created.text
    assert created.json()["id"] == str(original.id)
    assert created.json()["already_logged"] is False
    baseline = await wear_state(db_session, test_user.id)
    outfits, wears, history, suggestions, laundry = baseline
    assert {row.id: row.identity_key for row in outfits} == {
        original.id: ",".join(sorted(map(str, items[:2]))),
        repeat.id: None,
        rival.id: None,
    }
    assert {row.id: row.never_at for row in outfits} == {
        original.id: None,
        repeat.id: repeat.never_at,
        rival.id: rival.never_at,
    }
    (wear,) = wears
    assert (wear.outfit_id, wear.local_date) == (original.id, today)
    assert len(history) == 2
    assert {(row.item_id, row.outfit_id, row.outfit_wear_id, row.worn_at) for row in history} == {
        (item_id, original.id, wear.id, today) for item_id in items[:2]
    }
    assert {row.outfit_id: row.status for row in suggestions} == {
        original.id: "worn",
        repeat.id: "skipped",
        rival.id: "skipped",
    }
    assert dict(laundry) == {item_id: int(item_id in items[:2]) for item_id in items}

    repeated = await wore(repeat)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["id"] == str(original.id)
    assert repeated.json()["already_logged"] is True
    assert await wear_state(db_session, test_user.id) == baseline

    refused = await wore(rival)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["error_code"] == "DAY_LOGGED"
    assert refused.json()["detail"]["existing_ids"] == [str(original.id)]
    assert await wear_state(db_session, test_user.id) == baseline


async def post_wear(client, headers, outfit, today, items=None):
    body = {"date": today.isoformat()}
    if items is not None:
        body["item_ids"] = list(map(str, items))
    return await client.post(f"/api/v1/outfits/{outfit.id}/wore", json=body, headers=headers)


def suggestion(outfit, day, items, **fields):
    return OutfitSuggestion(
        user_id=outfit.user_id,
        outfit_id=outfit.id,
        suggested_for=day,
        origin="on_demand",
        proposed_items=[
            {"item_id": str(item_id), "position": position, "layer_type": None}
            for position, item_id in enumerate(items)
        ],
        **fields,
    )


@pytest.mark.parametrize("scenario", ["both", "no-swap", "source-only", "destination-deleted"])
async def test_suggestion_swap_undo_reopens_cards(
    client, db_session, test_user, auth_headers, scenario
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items[:2], kind="manual")
    destination = await source(db_session, test_user, items[::2], day=today)
    original.identity_key = ",".join(sorted(map(str, items[:2])))
    destination.identity_key = ",".join(sorted(map(str, items[::2])))
    original_suggestion = suggestion(original, today, items[:2])
    destination_suggestion = suggestion(destination, today, items[::2])
    db_session.add(original_suggestion)
    if scenario != "source-only":
        db_session.add(destination_suggestion)
    await db_session.commit()

    selected_items = items[:2] if scenario == "no-swap" else items[::2]
    logged = await client.post(
        f"/api/v1/suggestions/{original_suggestion.id}/wear",
        json={"item_ids": list(map(str, selected_items))},
        headers=auth_headers,
    )
    assert logged.status_code == 200, logged.text
    wear = await db_session.get(OutfitWear, UUID(logged.json()["wear_id"]))
    has_both_links = scenario in {"both", "destination-deleted"}
    assert wear.suggestion_id == (
        destination_suggestion.id if has_both_links else original_suggestion.id
    )
    assert wear.swapped_suggestion_id == (original_suggestion.id if has_both_links else None)
    assert original_suggestion.status == ("worn" if scenario == "no-swap" else "swapped")
    if scenario != "source-only":
        assert destination_suggestion.status == ("worn" if has_both_links else "skipped")
    if scenario == "destination-deleted":
        await db_session.delete(destination_suggestion)
        await db_session.commit()
        await db_session.refresh(wear)
        assert wear.suggestion_id is None
        assert wear.swapped_suggestion_id == original_suggestion.id

    worn_outfit_id = await db_session.scalar(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == wear.id).distinct()
    )
    undone = await client.post(
        f"/api/v1/outfits/{worn_outfit_id}/undo-wear",
        json={},
        headers=auth_headers,
    )
    assert undone.status_code == 200, undone.text
    assert original_suggestion.status == "suggested"
    expected_cards = {str(original_suggestion.id)}
    if scenario in {"both", "no-swap"}:
        assert destination_suggestion.status == "suggested"
        expected_cards.add(str(destination_suggestion.id))
    response = await client.get(
        "/api/v1/suggestions", params={"date": str(today)}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()} == expected_cards
    if scenario == "both":
        reopened = next(row for row in response.json() if row["id"] == str(original_suggestion.id))
        assert [piece["item_id"] for piece in reopened["proposed_items"]] == list(
            map(str, items[:2])
        )
        assert "wore_instead_item_ids" not in reopened
        assert original_suggestion.wore_instead_item_ids == [str(items[2])]
        later = await client.post(
            f"/api/v1/suggestions/{original_suggestion.id}/wear", headers=auth_headers
        )
        assert later.status_code == 200, later.text
        later_wear = await db_session.get(OutfitWear, UUID(later.json()["wear_id"]))
        assert later_wear.suggestion_id == original_suggestion.id
        assert later_wear.wore_instead_item_ids is None


@pytest.mark.parametrize("scenario", ["ride-along", "counting", "counting-with-suggestion"])
async def test_swap_records_exact_items_and_links_the_worn_key(
    client, db_session, test_user, auth_headers, scenario
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    riding = scenario == "ride-along"
    if riding:
        for item_id in items[1:]:
            (await db_session.get(ClothingItem, item_id)).type = "socks"
    original = await source(db_session, test_user, items[:2], day=today)
    original.identity_key = str(items[0]) if riding else ",".join(sorted(map(str, items[:2])))
    original_suggestion = suggestion(
        original, today, items[:2], status="skipped" if riding else "viewed"
    )
    future = suggestion(original, today + timedelta(days=1), items[:2])
    db_session.add_all([original_suggestion, future])
    other_user = User(email=f"{uuid4()}@example.com", display_name="Other user")
    db_session.add(other_user)
    await db_session.flush()
    other_outfit = await source(db_session, other_user, [], day=today)
    other_suggestion = suggestion(other_outfit, today, [])
    db_session.add(other_suggestion)
    target = None
    exact = None
    if scenario == "counting-with-suggestion":
        target = await source(db_session, test_user, items[::2], day=today)
        target.identity_key = ",".join(sorted(map(str, items[::2])))
        exact = suggestion(target, today, items[::2])
        db_session.add(exact)
    elif riding:
        exact = suggestion(original, today, items[::2], status="expired")
        db_session.add(exact)
    await db_session.commit()

    logged = await post_wear(client, auth_headers, original, today, items[::2])
    assert logged.status_code == 200, logged.text
    legacy_id = UUID(logged.json()["id"])
    feedback = await client.post(
        f"/api/v1/outfits/{legacy_id}/feedback",
        headers=auth_headers,
        json={"comfort_rating": 4, "style_rating": 5, "modification_notes": "Different shoes"},
    )
    assert feedback.status_code == 200, feedback.text
    _, (wear,), history, statuses, laundry = await wear_state(db_session, test_user.id)
    assert (wear.outfit_id, wear.local_date) == (
        original.id if riding else target.id if target is not None else legacy_id,
        today,
    )
    assert wear.suggestion_id == (exact.id if exact is not None else original_suggestion.id)
    assert wear.swapped_suggestion_id == (
        original_suggestion.id if scenario == "counting-with-suggestion" else None
    )
    assert (wear.worn_with_modifications, wear.wore_instead_item_ids) == (True, [str(items[2])])
    assert (wear.comfort_rating, wear.style_rating, wear.modification_notes) == (
        4,
        5,
        "Different shoes",
    )
    assert {(row.item_id, row.outfit_id, row.outfit_wear_id, row.worn_at) for row in history} == {
        (item_id, legacy_id, wear.id, today) for item_id in items[::2]
    }
    assert dict(laundry) == {items[0]: 1, items[1]: 0, items[2]: 1}
    by_id = {row.id: row for row in statuses}
    assert by_id[original_suggestion.id].status == ("skipped" if riding else "swapped")
    if not riding:
        assert by_id[original_suggestion.id].wore_instead_item_ids == [str(items[2])]
    assert by_id[future.id].status == "suggested"
    assert by_id[future.id].responded_at is None
    await db_session.refresh(other_suggestion)
    assert (other_suggestion.status, other_suggestion.responded_at) == ("suggested", None)
    if exact is not None:
        assert by_id[exact.id].status == "worn"
        assert by_id[exact.id].responded_at == by_id[exact.id].updated_at
    if scenario == "counting-with-suggestion":
        undone = await client.post(
            f"/api/v1/outfits/{legacy_id}/undo-wear", json={}, headers=auth_headers
        )
        assert undone.status_code == 200, undone.text
        assert (original_suggestion.status, exact.status) == ("suggested", "suggested")


@pytest.mark.parametrize("store", ["legacy", "legacy-two", "wear-only"])
async def test_guard_reads_existing_days_from_either_store(
    client, db_session, test_user, auth_headers, store
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items[:2], day=today)
    rival = await source(db_session, test_user, items[1:], day=today)
    expected = [original.id]
    if store == "wear-only":
        original.identity_key = ",".join(sorted(map(str, items[:2])))
        row = OutfitWear(user_id=test_user.id, outfit_id=original.id, local_date=today)
        db_session.add(row)
        await db_session.flush()
        db_session.add_all(
            ItemHistory(item_id=item_id, outfit_wear_id=row.id, worn_at=today)
            for item_id in items[:2]
        )
    else:
        db_session.add(UserFeedback(outfit_id=original.id, worn_at=today, actually_worn=True))
        if store == "legacy-two":
            extra = await source(db_session, test_user, items[::2], day=today)
            db_session.add(UserFeedback(outfit_id=extra.id, worn_at=today, actually_worn=True))
            expected.append(extra.id)
    await db_session.commit()
    before = await wear_state(db_session, test_user.id)
    repeat = await post_wear(client, auth_headers, original, today)
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["id"] == str(original.id)
    assert repeat.json()["already_logged"] is True
    refused = await post_wear(client, auth_headers, rival, today)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["existing_ids"] == list(map(str, sorted(expected)))
    assert await wear_state(db_session, test_user.id) == before
    if store == "wear-only":
        instead = await client.post(
            f"/api/v1/outfits/{original.id}/wore-instead",
            json={"items": list(map(str, items[:2])), "rating": 3, "comment": "Wore this"},
            headers=auth_headers,
        )
        assert instead.status_code == 200, instead.text
        assert instead.json()["id"] == str(original.id)
        assert instead.json()["feedback"]["rating"] == 3
        assert (await wear_state(db_session, test_user.id))[1][0].note == "Wore this"
        mirrored = await client.post(
            f"/api/v1/outfits/{original.id}/feedback",
            json={"worn": True, "rating": 4, "style_rating": 5},
            headers=auth_headers,
        )
        assert mirrored.status_code == 200, mirrored.text
        assert mirrored.json()["rating"] == 4
        assert (await wear_state(db_session, test_user.id))[1][0].style_rating == 5


async def test_wear_and_laundry_rollback_after_flush(
    client, db_session, session_maker, test_user, auth_headers, monkeypatch
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items[:2], day=today)
    original.never_at = datetime.now(UTC)
    db_session.add(suggestion(original, today, items[:2]))
    await db_session.commit()
    before = await wear_state(db_session, test_user.id)
    record = ItemService.record_wears

    async def fail_after_flush(service, *args, **kwargs):
        await record(service, *args, **kwargs)
        _, wears, history, _, laundry = await wear_state(service.db, test_user.id)
        assert len(wears) == 1 and len(history) == 2 and sum(dict(laundry).values()) == 2
        raise RuntimeError("Failed after flushing wear and laundry")

    monkeypatch.setattr(ItemService, "record_wears", fail_after_flush)
    monkeypatch.setattr(database, "async_session_maker", session_maker)
    monkeypatch.delitem(app.dependency_overrides, database.get_db)
    with pytest.raises(RuntimeError, match="Failed after flushing wear and laundry"):
        await post_wear(client, auth_headers, original, today)
    assert await wear_state(db_session, test_user.id) == before
    assert (
        await db_session.scalar(
            select(UserFeedback.id).where(UserFeedback.outfit_id == original.id)
        )
        is None
    )


@pytest.mark.parametrize("replace", [False, True])
async def test_undo_removes_the_wear_before_logging_again(
    client, db_session, test_user, auth_headers, replace
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items[:2], day=today)
    next_outfit = await source(db_session, test_user, items[1:], day=today) if replace else original
    shirt = await db_session.get(ClothingItem, items[0])
    shirt.wash_interval = 1
    await db_session.commit()
    first = await post_wear(client, auth_headers, original, today)
    assert first.status_code == 200, first.text
    await db_session.refresh(shirt)
    assert (shirt.wear_count, shirt.needs_wash) == (1, True)
    first_wear = (await wear_state(db_session, test_user.id))[1][0]

    undone = await client.post(
        f"/api/v1/outfits/{original.id}/undo-wear", headers=auth_headers, json={}
    )
    assert undone.status_code == 200, undone.text
    assert (await wear_state(db_session, test_user.id))[1:3] == [[], []]
    await db_session.refresh(shirt)
    assert (shirt.wear_count, shirt.needs_wash) == (0, False)

    logged = await post_wear(client, auth_headers, next_outfit, today)
    assert logged.status_code == 200, logged.text
    assert logged.json()["already_logged"] is False
    _, (wear,), history, _, laundry = await wear_state(db_session, test_user.id)
    assert wear.id != first_wear.id
    assert (wear.outfit_id, wear.local_date) == (next_outfit.id, today)
    expected_items = items[1:] if replace else items[:2]
    assert {(row.item_id, row.outfit_id, row.outfit_wear_id) for row in history} == {
        (item_id, next_outfit.id, wear.id) for item_id in expected_items
    }
    assert dict(laundry) == {item_id: int(item_id in expected_items) for item_id in items}


async def test_selfie_confirms_the_existing_wear(client, db_session, test_user, auth_headers):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items, day=today)
    await db_session.commit()
    response = await post_wear(client, auth_headers, original, today)
    assert response.status_code == 200, response.text
    before = await wear_state(db_session, test_user.id)
    body = {"request_id": str(uuid4()), "item_ids": list(map(str, items))}
    for _attempt in range(2):
        confirmed = await client.post("/api/v1/selfie/confirm", headers=auth_headers, json=body)
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["id"] == str(original.id)
        assert await wear_state(db_session, test_user.id) == before


async def test_referenced_outfit_cannot_be_deleted_by_single_bulk_or_trip(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    keyed = await source(db_session, test_user, items[:2], kind="manual")
    keyed.identity_key = ",".join(sorted(map(str, items[:2])))
    original = await source(db_session, test_user, items[:2], day=today)
    other = await source(db_session, test_user, items[1:], day=today)
    trip = Trip(
        user_id=test_user.id,
        destination="Boston",
        start_date=today,
        end_date=today,
        occasions=["casual"],
        days=[{"outfit_id": str(outfit.id)} for outfit in (keyed, other)],
        packing=[],
    )
    db_session.add(trip)
    await db_session.commit()

    logged = await post_wear(client, auth_headers, original, today)
    assert logged.status_code == 200, logged.text
    before = await wear_state(db_session, test_user.id)
    assert before[1][0].outfit_id == keyed.id
    assert {row.outfit_id for row in before[2]} == {original.id}
    single = await client.delete(f"/api/v1/outfits/{keyed.id}", headers=auth_headers)
    bulk = await client.post(
        "/api/v1/outfits/bulk/delete", headers=auth_headers, json={"outfit_ids": [str(keyed.id)]}
    )
    assert single.status_code == 409, single.text
    assert single.json()["detail"]["error_code"] == "OUTFIT_HAS_WEARS"
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["refused_ids"] == [str(keyed.id)]
    assert bulk.json()["deleted_ids"] == []
    assert await wear_state(db_session, test_user.id) == before

    removed = await client.delete(f"/api/v1/trips/{trip.id}", headers=auth_headers)
    assert removed.status_code == 204, removed.text
    after = await wear_state(db_session, test_user.id)
    assert {row.id for row in after[0]} == {keyed.id, original.id}
    assert after[1:] == before[1:]


async def test_item_wear_still_writes_unlinked_history(client, db_session, test_user, auth_headers):
    item_id, *_other_items = await _items(db_session, test_user.id)
    response = await client.post(f"/api/v1/items/{item_id}/wear", headers=auth_headers, json={})
    assert response.status_code == 200, response.text
    _, wears, (history,), _, laundry = await wear_state(db_session, test_user.id)
    assert wears == []
    assert (history.outfit_id, history.outfit_wear_id, history.worn_at) == (
        None,
        None,
        get_user_today(test_user),
    )
    assert dict(laundry)[UUID(item_id)] == 1


async def test_stale_suggestion_key_is_restamped_before_wear(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    sock = await db_session.get(ClothingItem, items[1])
    sock.type = "socks"
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, items[:2], day=today)
    proposed = suggestion(outfit, today, items[:2]).proposed_items
    await SuggestionService(db_session).record(
        test_user, proposed, "on_demand", today, None, "casual", None, None, adopt_outfit=outfit
    )
    assert outfit.identity_key == str(items[0])
    db_session.add(UserPreference(user_id=test_user.id, outfit_identity_types={"socks": True}))
    await db_session.commit()

    logged = await post_wear(client, auth_headers, outfit, today)
    assert logged.status_code == 200, logged.text
    assert logged.json()["id"] == str(outfit.id)
    await db_session.refresh(outfit)
    assert outfit.identity_key == ",".join(sorted(map(str, items[:2])))
    _, (wear,), _, _, _ = await wear_state(db_session, test_user.id)
    assert wear.outfit_id == outfit.id
    retry = await post_wear(client, auth_headers, outfit, today)
    assert retry.status_code == 200 and retry.json()["already_logged"] is True
    assert retry.json()["id"] == str(outfit.id)


async def test_linked_lookbook_worn_copy_cannot_be_deleted(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, items[:2], kind="manual")
    await db_session.commit()

    logged = await post_wear(client, auth_headers, outfit, today)
    assert logged.status_code == 200, logged.text
    worn_id = logged.json()["id"]
    assert worn_id != str(outfit.id)
    _, (wear,), links, _, _ = await wear_state(db_session, test_user.id)
    assert wear.outfit_id == outfit.id
    assert {link.outfit_id for link in links} == {UUID(worn_id)}
    deleted = await client.delete(f"/api/v1/outfits/{worn_id}", headers=auth_headers)
    assert deleted.status_code == 409, deleted.text
    assert deleted.json()["detail"]["error_code"] == "OUTFIT_HAS_WEARS"
    undone = await client.post(
        f"/api/v1/outfits/{worn_id}/undo-wear", headers=auth_headers, json={}
    )
    assert undone.status_code == 200, undone.text
    assert (await wear_state(db_session, test_user.id))[1:3] == [[], []]


async def test_new_selfie_photo_confirm_preserves_photo_on_existing_wear(
    client, db_session, test_user, auth_headers, storage_root
):
    items = await _items(db_session, test_user.id)
    url = "/api/v1/selfie/confirm-photo"
    data = {"request_id": str(uuid4()), "item_ids": json.dumps(items)}
    first = await client.post(url, headers=auth_headers, data=data, files=photo())
    assert first.status_code == 200, first.text
    outfit_id = UUID(first.json()["id"])
    outfit = await db_session.get(Outfit, outfit_id)
    saved_paths = dict(outfit.selfie_paths)
    saved_files = {path: (Path(storage_root) / path).read_bytes() for path in saved_paths.values()}

    queued_paths = []

    def capture_cleanup(session):
        queued_paths.append(list(session.info.get("preview_cleanup", {})))

    event.listen(db_session.sync_session, "before_commit", capture_cleanup)
    try:
        replaced = await client.post(
            url,
            headers=auth_headers,
            data={**data, "request_id": str(uuid4())},
            files=photo(_jpeg_bytes(RED)),
        )
    finally:
        event.remove(db_session.sync_session, "before_commit", capture_cleanup)
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["id"] == str(outfit_id)
    await db_session.refresh(outfit)
    assert outfit.selfie_paths == saved_paths
    assert {path: (Path(storage_root) / path).read_bytes() for path in saved_files} == saved_files
    assert queued_paths and not any(queued_paths)


async def test_open_suggestion_wins_over_older_skipped_suggestion(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, items[:2], day=today)
    older = suggestion(
        outfit,
        today,
        items[:2],
        status="skipped",
        created_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    opened = suggestion(outfit, today, items[:2], status="viewed")
    db_session.add_all([older, opened])
    await db_session.commit()

    logged = await post_wear(client, auth_headers, outfit, today)
    assert logged.status_code == 200, logged.text
    _, (wear,), _, rows, _ = await wear_state(db_session, test_user.id)
    assert wear.suggestion_id == opened.id
    assert {row.id: row.status for row in rows} == {older.id: "skipped", opened.id: "worn"}


async def test_ride_along_retry_compares_history_instead_of_keyed_pieces(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    for item_id in items[1:]:
        (await db_session.get(ClothingItem, item_id)).type = "socks"
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, items[:2], day=today)
    await db_session.commit()

    first = await post_wear(client, auth_headers, outfit, today, items[::2])
    assert first.status_code == 200, first.text
    before = await wear_state(db_session, test_user.id)
    assert before[1][0].outfit_id == outfit.id
    assert {row.item_id for row in before[2]} == set(items[::2])
    retry = await post_wear(client, auth_headers, outfit, today, items[::2])
    assert retry.status_code == 200, retry.text
    assert retry.json()["already_logged"] is True
    assert retry.json()["id"] == first.json()["id"]
    conflict = await post_wear(client, auth_headers, outfit, today)
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"]["error_code"] == "DAY_LOGGED"
    assert await wear_state(db_session, test_user.id) == before
