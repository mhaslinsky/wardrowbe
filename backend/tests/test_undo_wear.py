import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from starlette.requests import Request

from app.api.ha import laundry_done
from app.api.outfits import (
    FeedbackRequest,
    OutfitUndoWearRequest,
    submit_feedback,
    undo_outfit_wear,
)
from app.main import app
from app.models.item import ClothingItem, ItemHistory, WashHistory
from app.models.learning import OutfitPerformance
from app.models.outfit import Outfit, OutfitStatus
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.item_service import ItemService
from app.services.undo_wear_service import UndoWearService
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from tests.test_wear_service import source

pytest_plugins = ["tests.test_studio_service"]


async def logged(db, user, items, day):
    chosen = await source(db, user, [item.id for item in items], day=day)
    result = await WearService(db).log_worn(user, chosen, day, caller="test")
    await db.commit()
    for item in items:
        await db.refresh(item)
    return result.outfit


async def wears_of(db, outfit):
    return list(await db.scalars(select(OutfitWear).where(OutfitWear.outfit_id == outfit.id)))


async def state(db, items):
    values = []
    for item in items:
        await db.refresh(item)
        values.append(
            (
                item.wear_count,
                item.last_worn_at,
                item.last_washed_at,
                item.wears_since_wash,
                item.needs_wash,
                item.clean_count,
            )
        )
    return values


async def row_count(db, model, ids):
    return await db.scalar(select(func.count()).select_from(model).where(model.item_id.in_(ids)))


async def test_no_wash_overlap_and_replacement(db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    shirt, jeans, shoes = wardrobe_items[:3]
    shirt.quantity = 2
    shirt.clean_count = 2
    shirt.wash_interval = 1
    jeans.wash_interval = 1
    await db_session.commit()
    await logged(db_session, studio_user, [shirt, shoes], today - timedelta(days=1))
    before = await state(db_session, [shirt, jeans])
    outfit = await logged(db_session, studio_user, [shirt, jeans], today)
    db_session.add(
        OutfitPerformance(outfit_id=outfit.id, user_id=studio_user.id, occasion="casual")
    )
    outfit.rating = 4
    await db_session.commit()
    await UndoWearService(db_session).undo(studio_user, outfit.id, None)
    await db_session.commit()
    assert await state(db_session, [shirt, jeans]) == before
    assert await row_count(db_session, ItemHistory, [shirt.id, jeans.id, shoes.id]) == 2
    # A rated outfit keeps its metrics without a wear.
    assert await db_session.get(OutfitPerformance, outfit.id) is not None
    assert outfit.rating == 4
    assert outfit.status == OutfitStatus.pending
    replacement = await logged(db_session, studio_user, [jeans, shoes], today)
    assert [wear.local_date for wear in await wears_of(db_session, replacement)] == [today]


async def test_undo_reopens_linked_and_same_day_skipped_suggestions(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    chosen = await source(db_session, studio_user, [wardrobe_items[0].id], day=today)
    rival = await source(db_session, studio_user, [wardrobe_items[1].id], day=today)
    stamp = datetime.now(UTC) - timedelta(days=1)
    linked, skipped = [
        OutfitSuggestion(
            user_id=studio_user.id,
            outfit_id=outfit.id,
            suggested_for=today,
            origin="on_demand",
            sent_at=stamp,
            viewed_at=stamp,
        )
        for outfit in (chosen, rival)
    ]
    db_session.add_all([linked, skipped])
    await db_session.flush()
    result = await WearService(db_session).log_worn(studio_user, chosen, today, caller="test")
    await db_session.commit()
    wear = await db_session.get(OutfitWear, result.wear_id)
    assert wear.suggestion_id == linked.id
    assert (linked.status, skipped.status) == ("worn", "skipped")
    await db_session.refresh(result.outfit, ["wears"])
    assert result.outfit.wears == [wear]
    updated = [suggestion.updated_at for suggestion in (linked, skipped)]

    returned = await UndoWearService(db_session).undo(studio_user, result.outfit.id, None)
    await db_session.commit()
    assert returned.wears == []
    assert (linked.status, skipped.status) == ("suggested", "suggested")
    for suggestion, previous in zip((linked, skipped), updated, strict=True):
        assert suggestion.responded_at is None
        assert suggestion.updated_at > previous
        assert suggestion.sent_at == stamp
        assert suggestion.viewed_at == stamp
    await db_session.refresh(rival)
    assert rival.status == OutfitStatus.pending

    app.dependency_overrides[get_current_user] = lambda: studio_user
    response = await client.get("/api/v1/suggestions", params={"date": str(today)})
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()} == {str(linked.id), str(skipped.id)}
    assert linked.viewed_at > stamp
    assert skipped.viewed_at > stamp


@pytest.mark.parametrize("scenario", ["original", "unlinked", "derived"])
async def test_undo_restores_only_the_linked_original_swap(
    db_session, studio_user, wardrobe_items, scenario
):
    day = get_user_today(studio_user)
    chosen = await source(db_session, studio_user, [wardrobe_items[0].id], day=day)
    original = OutfitSuggestion(
        user_id=studio_user.id,
        outfit_id=chosen.id,
        suggested_for=day,
        origin="on_demand",
    )
    db_session.add(original)
    await db_session.flush()
    stamp = datetime.now(UTC) - timedelta(days=1)
    acted_on = OutfitSuggestion(
        user_id=studio_user.id,
        outfit_id=chosen.id,
        suggested_for=day,
        origin="on_demand",
        sent_at=stamp,
        viewed_at=stamp,
        replaces_suggestion_id=original.id if scenario == "derived" else None,
    )
    db_session.add(acted_on)
    await db_session.flush()
    result = await WearService(db_session).log_worn(
        studio_user,
        chosen,
        day,
        [wardrobe_items[1].id],
        caller="wore_instead",
        source_suggestion_id=acted_on.id,
    )
    wear = await db_session.get(OutfitWear, result.wear_id)
    assert wear.suggestion_id == acted_on.id
    assert acted_on.status == "swapped"
    assert acted_on.responded_at is not None
    previous = acted_on.updated_at
    if scenario == "unlinked":
        wear.suggestion_id = None
    await db_session.commit()

    await UndoWearService(db_session).undo(studio_user, result.outfit.id, None)
    await db_session.commit()
    assert await db_session.get(OutfitWear, result.wear_id) is None
    assert original.status == "suggested"
    assert acted_on.sent_at == stamp
    assert acted_on.viewed_at == stamp
    if scenario == "original":
        assert acted_on.status == "suggested"
        assert acted_on.responded_at is None
        assert acted_on.updated_at > previous
    else:
        assert acted_on.status == "swapped"
        assert acted_on.responded_at is not None
        assert acted_on.updated_at == previous


@pytest.mark.parametrize("scenario", ["unlinked", "derived", "surviving-wear"])
async def test_undo_keeps_ineligible_swap_sources_closed(
    db_session, studio_user, wardrobe_items, scenario
):
    day = get_user_today(studio_user)
    original_outfit = await source(db_session, studio_user, [wardrobe_items[0].id], day=day)
    destination = await source(db_session, studio_user, [wardrobe_items[1].id], day=day)
    parent = OutfitSuggestion(
        user_id=studio_user.id,
        outfit_id=original_outfit.id,
        suggested_for=day,
        origin="on_demand",
    )
    db_session.add(parent)
    await db_session.flush()
    swapped = OutfitSuggestion(
        user_id=studio_user.id,
        outfit_id=original_outfit.id,
        suggested_for=day,
        origin="on_demand",
        status="swapped",
        replaces_suggestion_id=parent.id if scenario == "derived" else None,
        responded_at=datetime.now(UTC),
    )
    db_session.add(swapped)
    await db_session.flush()
    result = await WearService(db_session).log_worn(studio_user, destination, day, caller="test")
    wear = await db_session.get(OutfitWear, result.wear_id)
    if scenario != "unlinked":
        wear.swapped_suggestion_id = swapped.id
    if scenario == "surviving-wear":
        db_session.add(
            OutfitWear(
                user_id=studio_user.id,
                outfit_id=destination.id,
                local_date=day - timedelta(days=1),
                swapped_suggestion_id=swapped.id,
            )
        )
    await db_session.commit()

    await UndoWearService(db_session).undo(studio_user, result.outfit.id, None, day=day)
    await db_session.commit()
    assert await db_session.get(OutfitWear, result.wear_id) is None
    assert swapped.status == "swapped"
    assert swapped.responded_at is not None


@pytest.mark.parametrize("prior_link_status", [None, "expired", "skipped"])
async def test_undo_restores_only_the_stored_wear_day(
    db_session, studio_user, wardrobe_items, prior_link_status
):
    today = get_user_today(studio_user)
    day = today - timedelta(days=1)
    chosen = await source(db_session, studio_user, [wardrobe_items[0].id], day=day)
    rival = await source(db_session, studio_user, [wardrobe_items[1].id], day=day)
    email = f"{uuid4()}@example.com"
    other_user = User(email=email, external_id=email, display_name="Other wardrobe")
    db_session.add(other_user)
    await db_session.flush()
    other_outfit = await source(db_session, other_user, [], day=day)
    db_session.add(OutfitWear(outfit_id=other_outfit.id, user_id=other_user.id, local_date=day))
    restored = [
        OutfitSuggestion(
            user_id=studio_user.id,
            outfit_id=rival.id,
            suggested_for=day,
            origin="on_demand",
            status="suggested",
        )
    ]
    if prior_link_status is not None:
        restored.append(
            OutfitSuggestion(
                user_id=studio_user.id,
                outfit_id=chosen.id,
                suggested_for=day,
                origin="on_demand",
                status=prior_link_status,
            )
        )
    controls = [
        OutfitSuggestion(
            user_id=outfit.user_id,
            outfit_id=outfit.id,
            suggested_for=suggested_for,
            origin="on_demand",
            status=status,
        )
        for outfit, suggested_for, status in (
            (rival, day, "not_today"),
            (rival, day, "expired"),
            (rival, today, "skipped"),
            (other_outfit, day, "skipped"),
        )
    ]
    db_session.add_all([*restored, *controls])
    await db_session.flush()
    result = await WearService(db_session).log_worn(studio_user, chosen, day, caller="test")
    wear = await db_session.get(OutfitWear, result.wear_id)
    expected_link = restored[1].id if prior_link_status is not None else None
    assert wear.suggestion_id == expected_link
    if expected_link is not None:
        assert restored[1].status == "worn"
    await db_session.commit()
    await UndoWearService(db_session).undo(studio_user, chosen.id, None)
    await db_session.commit()
    assert all(suggestion.status == "suggested" for suggestion in restored)
    assert [suggestion.status for suggestion in controls] == [
        "not_today",
        "expired",
        "skipped",
        "skipped",
    ]


async def test_undo_keeps_day_skips_when_it_does_not_delete_the_last_wear(
    db_session, studio_user, wardrobe_items
):
    day = get_user_today(studio_user)
    chosen = await source(db_session, studio_user, [wardrobe_items[0].id], day=day)
    rival = await source(db_session, studio_user, [wardrobe_items[1].id], day=day)
    linked = OutfitSuggestion(
        user_id=studio_user.id, outfit_id=chosen.id, suggested_for=day, origin="on_demand"
    )
    skipped = OutfitSuggestion(
        user_id=studio_user.id, outfit_id=rival.id, suggested_for=day, origin="on_demand"
    )
    db_session.add_all([linked, skipped])
    await db_session.flush()
    result = await WearService(db_session).log_worn(studio_user, chosen, day, caller="test")
    wear = await db_session.get(OutfitWear, result.wear_id)
    assert wear.suggestion_id == linked.id
    db_session.add(
        OutfitWear(
            outfit_id=rival.id, user_id=studio_user.id, local_date=day, suggestion_id=linked.id
        )
    )
    await db_session.commit()

    await UndoWearService(db_session).undo(studio_user, chosen.id, None)
    await db_session.commit()
    assert skipped.status == "skipped"
    assert linked.status == "worn"


async def test_undo_rewear_and_rating(db_session, studio_user, wardrobe_items):
    day = get_user_today(studio_user)
    outfit = await source(db_session, studio_user, [wardrobe_items[0].id], day=day)
    suggestion = OutfitSuggestion(
        user_id=studio_user.id, outfit_id=outfit.id, suggested_for=day, origin="on_demand"
    )
    db_session.add(suggestion)
    await db_session.flush()
    wear = WearService(db_session)
    undo = UndoWearService(db_session)
    first = await wear.log_worn(studio_user, outfit, day, caller="test")
    first.outfit.rating = 4
    await db_session.commit()
    await undo.undo(studio_user, outfit.id, None)
    await db_session.commit()
    assert suggestion.status == "suggested"
    with pytest.raises(HTTPException) as error:
        await undo.undo(studio_user, outfit.id, None)
    assert error.value.detail["error_code"] == "NOT_WORN"
    second = await wear.log_worn(studio_user, outfit, day, caller="test")
    assert second.outfit.id == outfit.id
    assert suggestion.status == "worn"
    assert second.outfit.rating == 4
    with (
        patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock),
        patch("app.api.outfits._run_learning_safely", new_callable=AsyncMock),
    ):
        feedback = await submit_feedback(
            outfit.id, FeedbackRequest(rating=2), db_session, studio_user
        )
    assert feedback.rating == 2
    await undo.undo(studio_user, outfit.id, None)
    await db_session.commit()
    assert suggestion.status == "suggested"
    assert outfit.rating == 2


@pytest.mark.parametrize("confirmed", [False, True])
async def test_wash_confirmation(db_session, session_maker, studio_user, wardrobe_items, confirmed):
    today = get_user_today(studio_user)
    items = wardrobe_items[:2]
    previous = await logged(db_session, studio_user, items, today - timedelta(days=1))
    before = await state(db_session, items)
    outfit = await source(db_session, studio_user, [item.id for item in items], day=today)
    rival = await source(db_session, studio_user, [wardrobe_items[2].id], day=today)
    linked, skipped = [
        OutfitSuggestion(
            user_id=studio_user.id, outfit_id=choice.id, suggested_for=today, origin="on_demand"
        )
        for choice in (previous, rival)
    ]
    db_session.add_all([linked, skipped])
    await db_session.flush()
    result = await WearService(db_session).log_worn(studio_user, outfit, today, caller="test")
    # The same pieces were worn yesterday, so this wear is on that outfit.
    assert result.outfit.id == previous.id
    outfit = result.outfit
    wear = await db_session.get(OutfitWear, result.wear_id)
    assert wear.suggestion_id == linked.id
    paths = {"original": "test/selfie.jpg"}
    outfit.selfie_paths = paths
    outfit.card_image_choice = "photo"
    outfit.rating = 4
    photo = OutfitPhoto(
        user_id=studio_user.id, outfit_id=outfit.id, wear_id=result.wear_id, paths=paths
    )
    db_session.add(photo)
    await db_session.flush()
    for item in items:
        await db_session.refresh(item)
        await ItemService(db_session).log_wash(item, today)
    await db_session.commit()
    await db_session.refresh(outfit, ["wears", "photos"])
    washed = await state(db_session, items)
    with pytest.raises(HTTPException) as error:
        await UndoWearService(db_session).undo(studio_user, outfit.id, None, day=today)
    assert error.value.status_code == 409
    assert error.value.detail["error_code"] == "WASH_SINCE_WEAR"
    assert {entry["id"] for entry in error.value.detail["items"]} == {
        str(item.id) for item in items
    }
    assert await state(db_session, items) == washed
    assert await row_count(db_session, ItemHistory, [item.id for item in items]) == 4
    assert await row_count(db_session, WashHistory, [item.id for item in items]) == 2
    assert await db_session.get(OutfitWear, result.wear_id) is not None
    assert (linked.status, skipped.status) == ("worn", "skipped")
    assert outfit.rating == 4
    assert photo.wear_id == result.wear_id
    chosen = [items[0].id] if confirmed else []
    returned = await UndoWearService(db_session).undo(studio_user, outfit.id, chosen, day=today)
    await db_session.commit()
    assert [wear.local_date for wear in returned.wears] == [today - timedelta(days=1)]
    assert [row.wear_id for row in returned.photos] == [None]
    assert (linked.status, skipped.status) == ("suggested", "suggested")
    async with session_maker() as reader:
        kept_photo = await reader.get(OutfitPhoto, photo.id)
        kept_outfit = await reader.get(Outfit, outfit.id)
        assert kept_photo.outfit_id == outfit.id
        assert kept_photo.wear_id is None
        assert kept_photo.paths == paths
        assert kept_outfit.selfie_paths == paths
        assert kept_outfit.card_image_choice == "photo"
        assert await reader.get(OutfitWear, result.wear_id) is None
    after = await state(db_session, items)
    assert after[1] == before[1]
    if confirmed:
        assert after[0] == (before[0][0], before[0][1], today, 0, False, items[0].quantity)
    else:
        assert after[0] == before[0]
    assert await row_count(db_session, WashHistory, [item.id for item in items]) == int(confirmed)


@pytest.mark.parametrize("invalid", ["not_worn", "zero", "unknown_wash"])
async def test_rejected_undo_writes_nothing(db_session, studio_user, wardrobe_items, invalid):
    today = get_user_today(studio_user)
    items = wardrobe_items[:2]
    if invalid == "not_worn":
        outfit = await source(db_session, studio_user, [item.id for item in items], day=today)
    else:
        outfit = await logged(db_session, studio_user, items, today)
    if invalid == "zero":
        await db_session.refresh(items[1])
        items[1].wear_count = 0
    await db_session.commit()
    before = await state(db_session, items)
    count = await row_count(db_session, ItemHistory, [item.id for item in items])
    with pytest.raises(HTTPException) as error:
        await UndoWearService(db_session).undo(
            studio_user, outfit.id, [uuid4()] if invalid == "unknown_wash" else None
        )
    assert error.value.status_code == (422 if invalid == "unknown_wash" else 409)
    if invalid != "unknown_wash":
        assert error.value.detail["error_code"] == (
            "NOT_WORN" if invalid == "not_worn" else "UNDO_INCONSISTENT"
        )
    assert await state(db_session, items) == before
    assert await row_count(db_session, ItemHistory, [item.id for item in items]) == count


@pytest.mark.parametrize("field", ["comfort_rating", "style_rating"])
async def test_rating_requires_wear(db_session, studio_user, wardrobe_items, field):
    outfit = await source(db_session, studio_user, [wardrobe_items[0].id])
    with pytest.raises(HTTPException) as error:
        await submit_feedback(outfit.id, FeedbackRequest(**{field: 4}), db_session, studio_user)
    assert error.value.status_code == 409
    assert error.value.detail["error_code"] == "NOT_WORN"


@pytest.mark.parametrize("fail_learning", [False, True])
async def test_route_commits_before_best_effort_learning(
    db_session, studio_user, wardrobe_items, fail_learning
):
    outfit = await logged(db_session, studio_user, wardrobe_items[:2], get_user_today(studio_user))

    async def rebuild(user_id):
        assert not db_session.in_transaction()
        assert user_id == studio_user.id
        if fail_learning:
            raise RuntimeError("Learning unavailable")

    with (
        patch("app.api.outfits.LearningService.recompute_learning_profile", side_effect=rebuild),
        patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock) as clear,
    ):
        response = await undo_outfit_wear(
            outfit.id, db_session, studio_user, OutfitUndoWearRequest()
        )
    assert response.learning_stale is fail_learning
    assert response.status == "pending"
    clear.assert_awaited_once()
    assert await row_count(db_session, ItemHistory, [item.id for item in wardrobe_items[:2]]) == 0


async def test_laundry_locks_in_item_order():
    db = AsyncMock()
    from unittest.mock import MagicMock

    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    db.execute.return_value = result
    user = MagicMock()
    with (
        patch("app.api.ha._token_ok", return_value=True),
        patch("app.api.ha._ha_user", new_callable=AsyncMock, return_value=user),
        patch("app.api.ha.get_user_today"),
    ):
        await laundry_done(Request({"type": "http"}), db)
    statement = db.execute.call_args.args[0]
    sql = str(statement)
    assert "ORDER BY clothing_items.id FOR UPDATE" in sql


async def test_wear_and_wash_in_one_transaction(db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    item = wardrobe_items[0]
    outfit = await source(db_session, studio_user, [item.id], day=today)
    outfit = (
        await WearService(db_session).log_worn(studio_user, outfit, today, caller="test")
    ).outfit
    await db_session.refresh(item)
    wash = await ItemService(db_session).log_wash(item, today)
    history = await db_session.scalar(select(ItemHistory).where(ItemHistory.outfit_id == outfit.id))
    assert history.created_at < wash.created_at
    with pytest.raises(HTTPException) as error:
        await UndoWearService(db_session).undo(studio_user, outfit.id, None)
    assert error.value.detail["error_code"] == "WASH_SINCE_WEAR"
    await db_session.rollback()


@pytest.mark.parametrize("undo_next_day", [False, True])
async def test_wear_transaction_starts_before_wash_but_inserts_after(
    db_session, session_maker, studio_user, wardrobe_items, undo_next_day
):
    today = get_user_today(studio_user)
    item = wardrobe_items[0]
    item.wash_interval = 1
    await db_session.commit()
    await logged(db_session, studio_user, [item], today - timedelta(days=2))
    chosen = await source(db_session, studio_user, [item.id], day=today - timedelta(days=1))
    chosen_id, item_id, user_id = chosen.id, item.id, studio_user.id
    await db_session.commit()
    started, washed = asyncio.Event(), asyncio.Event()

    async def delayed_wear():
        async with session_maker() as session:
            await session.execute(text("SELECT now()"))
            started.set()
            await washed.wait()
            wear = WearService(session)
            loaded = await wear._load(user_id, chosen_id)
            result = await wear.log_worn(
                studio_user, loaded, today - timedelta(days=1), caller="test"
            )
            await session.commit()
            return result.outfit.id

    async def intervening_wash():
        await started.wait()
        async with session_maker() as session:
            current = await session.get(ClothingItem, item_id, with_for_update=True)
            wash = await ItemService(session).log_wash(current, today - timedelta(days=2))
            await session.commit()
            washed.set()
            return wash.created_at

    async with asyncio.timeout(15):
        outfit_id, washed_at = await asyncio.gather(delayed_wear(), intervening_wash())
    history = await db_session.scalar(
        select(ItemHistory).where(
            ItemHistory.outfit_id == outfit_id, ItemHistory.worn_at == today - timedelta(days=1)
        )
    )
    assert history.created_at > washed_at
    if undo_next_day:
        await logged(db_session, studio_user, [item], today)
    await UndoWearService(db_session).undo(
        studio_user, outfit_id, None, day=today - timedelta(days=1)
    )
    await db_session.commit()
    await db_session.refresh(item)
    expected = int(undo_next_day)
    assert item.wears_since_wash == expected
    assert item.needs_wash is undo_next_day
    assert item.last_washed_at == today - timedelta(days=2)


@pytest.mark.parametrize("ordering", ["wash_then_wears", "backdated_wash", "backdated_wear"])
async def test_recount_keeps_prior_wash(db_session, studio_user, wardrobe_items, ordering):
    today = get_user_today(studio_user)
    item = wardrobe_items[0]
    item.wash_interval = 1
    await db_session.commit()
    if ordering == "backdated_wash":
        await logged(db_session, studio_user, [item], today - timedelta(days=1))
    wash_date = today - timedelta(days=2)
    await ItemService(db_session).log_wash(item, wash_date)
    await db_session.commit()
    if ordering != "backdated_wash":
        first_day = today - timedelta(days=3 if ordering == "backdated_wear" else 1)
        await logged(db_session, studio_user, [item], first_day)
    last = await logged(db_session, studio_user, [item], today)
    await UndoWearService(db_session).undo(studio_user, last.id, None, day=today)
    await db_session.commit()
    await db_session.refresh(item)
    expected = int(ordering == "wash_then_wears")
    assert item.wears_since_wash == expected
    assert item.last_washed_at == wash_date
    assert item.needs_wash is bool(expected)
    assert await row_count(db_session, WashHistory, [item.id]) == 1


@pytest.mark.parametrize("scenario", ["undo", "not_worn", "rating"])
async def test_undo_http(client, db_session, studio_user, wardrobe_items, scenario):
    app.dependency_overrides[get_current_user] = lambda: studio_user
    today = get_user_today(studio_user)
    ids = [item.id for item in wardrobe_items[:2]]
    outfit = await source(db_session, studio_user, ids, day=today)
    if scenario == "undo":
        outfit = (
            await WearService(db_session).log_worn(studio_user, outfit, today, caller="test")
        ).outfit
        outfit.rating = 4
    await db_session.commit()
    with (
        patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock),
        patch("app.api.outfits._run_learning_safely", new_callable=AsyncMock),
        patch("app.api.outfits.LearningService.recompute_learning_profile", new_callable=AsyncMock),
    ):
        suffix = "feedback" if scenario == "rating" else "undo-wear"
        body = {"comfort_rating": 4} if scenario == "rating" else None
        response = await client.post(f"/api/v1/outfits/{outfit.id}/{suffix}", json=body)
    assert response.status_code == (200 if scenario == "undo" else 409), response.text
    if scenario == "undo":
        assert response.json()["status"] == "pending"
        await db_session.refresh(outfit)
        assert outfit.rating == 4
        assert response.json()["learning_stale"] is False
        replacement = await source(db_session, studio_user, ids, day=today)
        await db_session.commit()
        with (
            patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock),
            patch("app.api.outfits._run_learning_safely", new_callable=AsyncMock),
            patch("app.api.outfits.rate_limit_by_user", new_callable=AsyncMock),
        ):
            response = await client.post(
                f"/api/v1/outfits/{replacement.id}/wore", json={"date": str(today)}
            )
        assert response.status_code == 200, response.text
    else:
        assert response.json()["detail"]["error_code"] == "NOT_WORN"


@pytest.mark.parametrize("unknown", [False, True])
async def test_undo_http_wash_list(client, db_session, studio_user, wardrobe_items, unknown):
    from uuid import uuid4

    from app.services.item_service import ItemService

    app.dependency_overrides[get_current_user] = lambda: studio_user
    today = get_user_today(studio_user)
    item = wardrobe_items[0]
    outfit = await source(db_session, studio_user, [item.id], day=today)
    outfit = (
        await WearService(db_session).log_worn(studio_user, outfit, today, caller="test")
    ).outfit
    await db_session.refresh(item)
    await ItemService(db_session).log_wash(item, today)
    await db_session.commit()
    with (
        patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock),
        patch("app.api.outfits.LearningService.recompute_learning_profile", new_callable=AsyncMock),
    ):
        response = await client.post(
            f"/api/v1/outfits/{outfit.id}/undo-wear",
            json={"washed_item_ids": [str(uuid4())] if unknown else []},
        )
    assert response.status_code == (422 if unknown else 200), response.text
    await db_session.refresh(item)
    assert item.wear_count == int(unknown)
    assert item.last_washed_at == (today if unknown else None)


async def test_delete_with_undo_removes_every_wear_and_keeps_laundry(
    client, db_session, studio_user, wardrobe_items
):
    app.dependency_overrides[get_current_user] = lambda: studio_user
    today = get_user_today(studio_user)
    shirt, jeans, shoes = wardrobe_items[:3]
    kept = await logged(db_session, studio_user, [shirt, shoes], today - timedelta(days=3))
    doomed = await logged(db_session, studio_user, [shirt, jeans], today - timedelta(days=2))
    again = await WearService(db_session).log_worn(studio_user, doomed, today, caller="test")
    await db_session.commit()
    assert again.outfit.id == doomed.id
    await db_session.refresh(jeans)
    await ItemService(db_session).log_wash(jeans, today)
    await db_session.commit()

    refused = await client.delete(f"/api/v1/outfits/{doomed.id}")
    assert refused.status_code == 409, refused.text
    assert len(await wears_of(db_session, doomed)) == 2

    with patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock) as cleared:
        response = await client.delete(f"/api/v1/outfits/{doomed.id}", params={"undo_wears": True})

    assert response.status_code == 204, response.text
    cleared.assert_awaited_once_with(studio_user.id, "casual")
    ids = set(await db_session.scalars(select(Outfit.id).where(Outfit.user_id == studio_user.id)))
    assert kept.id in ids
    assert doomed.id not in ids
    assert await wears_of(db_session, doomed) == []
    assert [wear.local_date for wear in await wears_of(db_session, kept)] == [
        today - timedelta(days=3)
    ]
    (shirt_after, jeans_after, shoes_after) = await state(db_session, [shirt, jeans, shoes])
    assert shirt_after[:2] == (1, today - timedelta(days=3))
    assert jeans_after[:3] == (0, None, today)
    assert shoes_after[0] == 1
    assert await row_count(db_session, WashHistory, [jeans.id]) == 1
    assert await row_count(db_session, ItemHistory, [jeans.id]) == 0


async def test_delete_with_undo_reopens_the_plan_of_another_outfit(
    client, db_session, studio_user, wardrobe_items
):
    app.dependency_overrides[get_current_user] = lambda: studio_user
    today = get_user_today(studio_user)
    doomed, planned = [
        await source(db_session, studio_user, [item.id], kind="manual")
        for item in wardrobe_items[:2]
    ]
    own, other = [
        OutfitSuggestion(
            user_id=studio_user.id, outfit_id=outfit.id, suggested_for=today, origin="manual"
        )
        for outfit in (doomed, planned)
    ]
    db_session.add_all([own, other])
    await db_session.flush()
    result = await WearService(db_session).log_worn(studio_user, doomed, today, caller="test")
    await db_session.commit()
    await db_session.refresh(other)
    assert (result.outfit.id, other.status) == (doomed.id, "skipped")

    response = await client.delete(f"/api/v1/outfits/{doomed.id}", params={"undo_wears": True})

    assert response.status_code == 204, response.text
    await db_session.refresh(other)
    assert other.status == "suggested"
    left = select(OutfitSuggestion.id).where(OutfitSuggestion.user_id == studio_user.id)
    assert list(await db_session.scalars(left)) == [other.id]


async def test_delete_with_undo_changes_nothing_when_a_wear_cannot_be_undone(
    client, db_session, studio_user, wardrobe_items
):
    app.dependency_overrides[get_current_user] = lambda: studio_user
    today = get_user_today(studio_user)
    shirt, jeans = wardrobe_items[:2]
    outfit = await logged(db_session, studio_user, [shirt, jeans], today - timedelta(days=1))
    await WearService(db_session).log_worn(studio_user, outfit, today, caller="test")
    shirt.wear_count = 1
    await db_session.commit()
    outfit_id, item_ids = outfit.id, [shirt.id, jeans.id]

    response = await client.delete(f"/api/v1/outfits/{outfit_id}", params={"undo_wears": True})

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "UNDO_INCONSISTENT"
    await db_session.rollback()
    left = await db_session.scalars(select(OutfitWear).where(OutfitWear.outfit_id == outfit_id))
    assert len(list(left)) == 2
    assert await row_count(db_session, ItemHistory, item_ids) == 4


@pytest.mark.parametrize("wears", [1, 2], ids=["one-wear", "two-wears"])
async def test_undo_leaves_a_passed_over_suggestion_skipped(
    client, db_session, studio_user, wardrobe_items, wears
):
    today = get_user_today(studio_user)
    outfits = [
        await source(db_session, studio_user, [wardrobe_items[number].id], day=today)
        for number in range(4)
    ]
    rows = [
        OutfitSuggestion(
            user_id=studio_user.id, outfit_id=outfit.id, suggested_for=today, origin="on_demand"
        )
        for outfit in outfits
    ]
    db_session.add_all(rows)
    await db_session.commit()
    passed, offered, *chosen = rows
    app.dependency_overrides[get_current_user] = lambda: studio_user
    response = await client.post(f"/api/v1/suggestions/{passed.id}/skip")
    assert response.status_code == 200, response.text

    result = await WearService(db_session).log_worn(studio_user, outfits[2], today, caller="test")
    await db_session.commit()
    logged_outfits = [result.outfit.id]
    if wears == 2:
        # A day logged twice exists only in older data, so the second row is added directly.
        db_session.add(
            OutfitWear(user_id=studio_user.id, outfit_id=outfits[3].id, local_date=today)
        )
        await db_session.commit()
        logged_outfits.append(outfits[3].id)
    for outfit_id in logged_outfits:
        await UndoWearService(db_session).undo(studio_user, outfit_id, None)
        await db_session.commit()

    for row in rows:
        await db_session.refresh(row)
    assert [row.status for row in (passed, offered, *chosen)] == [
        "skipped",
        "suggested",
        "suggested",
        "suggested",
    ]
