from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import IntegrityError

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.item_review import ItemReview
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion
from app.models.user import User
from tests.migration_helpers import migration_downgrade

PATH = "/api/v1/clear-out"
# Mid-July: summer in the north, winter in the south.
NOW = datetime(2026, 7, 15, 12, tzinfo=UTC)
TODAY = NOW.date()
OLD_ENOUGH = NOW - timedelta(days=28)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    def set_now(instant):
        monkeypatch.setattr(
            "app.services.clear_out_service.get_user_now",
            lambda user: instant.astimezone(ZoneInfo(user.timezone)),
        )

    set_now(NOW)
    return set_now


async def piece(db, user, **changes):
    fields = {
        "type": "shirt",
        "image_path": "test/shirt.jpg",
        "status": ItemStatus.ready,
        "created_at": NOW - timedelta(days=60),
    }
    item = ClothingItem(id=uuid4(), user_id=user.id, **(fields | changes))
    db.add(item)
    await db.commit()
    return item


async def another_user(db):
    user = User(email=f"{uuid4()}@example.com", display_name="Other")
    db.add(user)
    await db.commit()
    return user


async def suggest(db, user, items, *statuses, proposed=None):
    proposed = items if proposed is None else proposed
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        source=OutfitSource.on_demand,
        status=OutfitStatus.pending,
    )
    db.add(outfit)
    await db.flush()
    for position, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=position))
    for status in statuses:
        db.add(
            OutfitSuggestion(
                user_id=user.id,
                outfit_id=outfit.id,
                suggested_for=TODAY,
                origin="on_demand",
                status=status,
                proposed_items=[
                    {"item_id": str(item.id), "layer_type": None, "position": position}
                    for position, item in enumerate(proposed)
                ],
            )
        )
    await db.commit()


@pytest.fixture
def deck(client, auth_headers):
    async def read():
        response = await client.get(PATH, headers=auth_headers)
        assert response.status_code == 200, response.text
        return response.json()

    return read


@pytest.fixture
def offered(deck):
    async def read():
        return [entry["item"]["id"] for entry in (await deck())["pieces"]]

    return read


@pytest.fixture
def answer(client, auth_headers):
    async def send(item, outcome, reason=None, code=200):
        response = await client.put(
            f"{PATH}/{item.id}", headers=auth_headers, json={"outcome": outcome, "reason": reason}
        )
        assert response.status_code == code, response.text
        return response.json()

    return send


@pytest.fixture
def undo(client, auth_headers):
    async def send(item, code=204):
        response = await client.delete(f"{PATH}/{item.id}", headers=auth_headers)
        assert response.status_code == code, response.text

    return send


@pytest.fixture
def item_action(client, auth_headers):
    async def send(item, action, body=None):
        response = await client.post(
            f"/api/v1/items/{item.id}/{action}", headers=auth_headers, json=body
        )
        assert response.status_code == 200, response.text
        return response.json()

    return send


async def stored_answer(db, item):
    return (
        await db.execute(
            select(ItemReview.outcome, ItemReview.reason, ItemReview.ask_again_on).where(
                ItemReview.item_id == item.id
            )
        )
    ).one_or_none()


async def archived_as(db, item):
    row = await db.execute(
        select(
            ClothingItem.is_archived,
            ClothingItem.status,
            ClothingItem.archive_reason,
            ClothingItem.ai_job_id,
        ).where(ClothingItem.id == item.id)
    )
    archived, status, reason, job = row.one()
    assert (status == ItemStatus.archived) == archived
    assert not (archived and job)
    return reason if archived else None


@pytest.mark.parametrize(
    "near_miss,left_out",
    [
        ({}, {"is_archived": True}),
        ({}, {"status": ItemStatus.processing}),
        ({"wear_count": 0}, {"wear_count": 1}),
        ({"created_at": OLD_ENOUGH}, {"created_at": OLD_ENOUGH + timedelta(seconds=1)}),
        ({"season": ["winter", "summer"]}, {"season": ["winter", "spring", "fall"]}),
        ({"season": ["all-season"]}, {"season": ["winter"]}),
        ({"season": []}, {"season": ["fall"]}),
        ({"indoor_only": False}, {"indoor_only": True}),
        ({"type": "tights"}, {"type": "socks"}),
        ({"type": "tie"}, {"type": "belt"}),
        ({"type": "camisole"}, {"type": "underwear"}),
    ],
)
async def test_each_rule_leaves_out_only_its_own_pieces(
    db_session, test_user, deck, near_miss, left_out
):
    offered_piece = await piece(db_session, test_user, **near_miss)
    await piece(db_session, test_user, **left_out)

    answered = await deck()

    assert [entry["item"]["id"] for entry in answered["pieces"]] == [str(offered_piece.id)]
    assert answered["total"] == 1


async def test_a_piece_with_a_wear_in_its_history_is_left_out(db_session, test_user, offered):
    worn, unworn = [await piece(db_session, test_user) for _ in range(2)]
    db_session.add(ItemHistory(item_id=worn.id, worn_at=TODAY))
    await db_session.commit()

    assert await offered() == [str(unworn.id)]


async def test_only_pieces_the_person_owns_are_offered(db_session, test_user, offered):
    bought, considering, passed = [await piece(db_session, test_user) for _ in range(3)]
    for item, state in ((bought, "bought"), (considering, "considering"), (passed, "passed")):
        db_session.add(ItemPurchase(item_id=item.id, state=state, updated_at=OLD_ENOUGH))
    await db_session.commit()
    await piece(db_session, await another_user(db_session))

    assert await offered() == [str(bought.id)]


@pytest.mark.parametrize("latitude,season", [(-33.9, "winter"), (40.7, "summer"), (None, "summer")])
async def test_the_season_follows_the_persons_latitude(
    db_session, test_user, offered, latitude, season
):
    test_user.location_lat = latitude
    pieces = {
        name: await piece(db_session, test_user, season=[name]) for name in ("summer", "winter")
    }

    assert await offered() == [str(pieces[season].id)]


async def test_most_turned_down_comes_first_then_oldest_then_id(db_session, test_user, deck):
    newer = await piece(db_session, test_user, created_at=NOW - timedelta(days=40))
    older = [
        await piece(db_session, test_user, created_at=NOW - timedelta(days=90), suggestion_count=9)
        for _ in range(2)
    ]
    once, thrice = [
        await piece(db_session, test_user, created_at=NOW - timedelta(days=30)) for _ in range(2)
    ]
    await suggest(db_session, test_user, [thrice, once], "not_today")
    await suggest(db_session, test_user, [thrice], "skipped", "swapped", "viewed")
    await suggest(db_session, test_user, [newer], "suggested", "viewed", "worn", "expired")

    pieces = (await deck())["pieces"]

    older_ids = sorted(str(item.id) for item in older)
    assert [(entry["item"]["id"], entry["turned_down"]) for entry in pieces] == [
        (str(thrice.id), 3),
        (str(once.id), 1),
        (older_ids[0], 0),
        (older_ids[1], 0),
        (str(newer.id), 0),
    ]


async def test_a_turned_down_suggestion_counts_for_its_own_pieces(db_session, test_user, deck):
    shirt, old_tie, new_tie = [
        await piece(db_session, test_user, type=kind) for kind in ("shirt", "tie", "tie")
    ]
    await suggest(db_session, test_user, [shirt, old_tie], "not_today", proposed=[shirt, new_tie])
    await suggest(db_session, test_user, [shirt, old_tie], "not_today", proposed=[])
    await suggest(db_session, test_user, [shirt, old_tie], "not_today")
    # The last one is stored as a JSON null rather than a list.
    await db_session.execute(
        text(
            "UPDATE outfit_suggestions SET proposed_items = 'null' "
            "WHERE user_id = :user AND proposed_items @> CAST(:tie AS jsonb)"
        ),
        {"user": test_user.id, "tie": f'[{{"item_id": "{old_tie.id}"}}]'},
    )
    await db_session.commit()

    counts = {entry["item"]["id"]: entry["turned_down"] for entry in (await deck())["pieces"]}
    assert counts == {str(shirt.id): 1, str(new_tie.id): 1, str(old_tie.id): 0}


async def test_a_wishlist_piece_counts_from_the_day_it_was_bought(db_session, test_user, deck):
    added = await piece(db_session, test_user, created_at=NOW - timedelta(days=50))
    long_ago, just_bought = [
        await piece(db_session, test_user, created_at=NOW - timedelta(days=200)) for _ in range(2)
    ]
    for item, bought_at in (
        (long_ago, OLD_ENOUGH),
        (just_bought, OLD_ENOUGH + timedelta(seconds=1)),
    ):
        db_session.add(ItemPurchase(item_id=item.id, state="bought", updated_at=bought_at))
    await db_session.commit()

    pieces = (await deck())["pieces"]
    assert [(entry["item"]["id"], entry["added_on"]) for entry in pieces] == [
        (str(added.id), (NOW - timedelta(days=50)).date().isoformat()),
        (str(long_ago.id), OLD_ENOUGH.date().isoformat()),
    ]


async def test_five_pieces_are_offered_and_all_are_counted(
    client, db_session, test_user, auth_headers
):
    statements = []

    def observe(_connection, _cursor, statement, *_rest):
        statements.append(statement)

    async def read():
        db_session.expunge_all()
        statements.clear()
        engine = db_session.bind.sync_engine
        event.listen(engine, "before_cursor_execute", observe)
        try:
            response = await client.get(PATH, headers=auth_headers)
        finally:
            event.remove(engine, "before_cursor_execute", observe)
        return response.json(), len(statements)

    await piece(db_session, test_user)
    one, queries_for_one = await read()
    for _ in range(6):
        await piece(db_session, test_user)
    seven, queries_for_seven = await read()

    assert (len(one["pieces"]), one["total"]) == (1, 1)
    assert (len(seven["pieces"]), seven["total"]) == (5, 7)
    assert queries_for_one == queries_for_seven


async def test_an_empty_closet_and_the_wear_log(db_session, test_user, deck):
    assert await deck() == {"pieces": [], "total": 0, "log_since": None, "days_logged": 0}
    worn = [await piece(db_session, test_user, wear_count=2) for _ in range(2)]
    theirs = await piece(db_session, await another_user(db_session))
    for item, day in (
        (worn[0], date(2026, 6, 1)),
        (worn[1], date(2026, 6, 1)),
        (worn[1], date(2026, 6, 9)),
        (theirs, date(2026, 5, 1)),
    ):
        db_session.add(ItemHistory(item_id=item.id, worn_at=day))
    await db_session.commit()

    answered = await deck()
    assert (answered["log_since"], answered["days_logged"]) == ("2026-06-01", 2)


@pytest.mark.parametrize(
    "outcome,days", [("keep", 90), ("not_logged", 90), ("saving", 180), ("wear_more", 30)]
)
async def test_an_answer_that_keeps_the_piece_hides_it_until_its_day(
    db_session, test_user, offered, answer, clock, outcome, days
):
    item = await piece(db_session, test_user, created_at=NOW - timedelta(days=400))
    ask_again_on = TODAY + timedelta(days=days)

    saved = await answer(item, outcome)

    assert saved == {
        "item_id": str(item.id),
        "outcome": outcome,
        "reason": None,
        "ask_again_on": ask_again_on.isoformat(),
    }
    assert await archived_as(db_session, item) is None
    clock(NOW + timedelta(days=days - 1))
    assert await offered() == []
    clock(NOW + timedelta(days=days))
    assert await offered() == [str(item.id)]


async def test_days_are_counted_in_the_persons_time_zone(
    db_session, test_user, deck, offered, answer, clock
):
    test_user.timezone = "Pacific/Auckland"
    item = await piece(db_session, test_user, created_at=datetime(2026, 5, 1, 13, tzinfo=UTC))
    assert (await deck())["pieces"][0]["added_on"] == "2026-05-02"
    # July 15 at noon UTC is already July 16 in Auckland.
    assert (await answer(item, "wear_more"))["ask_again_on"] == "2026-08-15"

    midnight = datetime(2026, 8, 15, tzinfo=ZoneInfo("Pacific/Auckland"))
    clock(midnight - timedelta(seconds=1))
    assert await offered() == []
    clock(midnight)
    assert await offered() == [str(item.id)]


@pytest.mark.parametrize("outcome", ["sell", "donate"])
async def test_selling_or_donating_archives_and_undo_restores(
    db_session, test_user, offered, answer, undo, outcome
):
    item = await piece(db_session, test_user, ai_job_id="job")

    saved = await answer(item, outcome, "doesnt_fit")

    assert (saved["reason"], saved["ask_again_on"]) == ("doesnt_fit", None)
    assert await archived_as(db_session, item) == outcome
    assert await offered() == []

    for _ in range(2):
        await undo(item)
        assert await archived_as(db_session, item) is None
        assert await stored_answer(db_session, item) is None
        assert await offered() == [str(item.id)]


async def test_answering_again_replaces_the_answer(db_session, test_user, answer):
    item = await piece(db_session, test_user)

    for outcome, reason, archive_reason in (
        ("keep", "not_my_style", None),
        ("sell", "doesnt_fit", "sell"),
        ("donate", "not_my_style", "donate"),
        ("saving", None, None),
    ):
        await answer(item, outcome, reason)
        assert (await stored_answer(db_session, item))[:2] == (outcome, reason)
        assert await archived_as(db_session, item) == archive_reason


@pytest.mark.parametrize(
    "outcome,reason",
    [
        ("not_logged", "doesnt_fit"),
        ("saving", "not_my_style"),
        ("wear_more", "doesnt_fit"),
        ("keep", "too_old"),
        ("burn", None),
    ],
)
async def test_an_answer_outside_the_rules_is_refused(
    db_session, test_user, answer, outcome, reason
):
    item = await piece(db_session, test_user)
    await answer(item, outcome, reason, code=422)
    assert await stored_answer(db_session, item) is None


async def test_undo_leaves_a_piece_archived_elsewhere(
    db_session, test_user, answer, undo, item_action
):
    kept, never_answered, sold = [await piece(db_session, test_user) for _ in range(3)]
    await answer(kept, "keep")
    await answer(sold, "sell")
    for item in (kept, never_answered, sold):
        await item_action(item, "archive", {"reason": "sell"})

    for item in (kept, never_answered, sold):
        await answer(item, "keep", code=409)
        await undo(item)
        assert await archived_as(db_session, item) == "sell"
        assert await stored_answer(db_session, item) is None


async def test_the_normal_restore_clears_only_an_answer_that_archived(
    db_session, test_user, offered, answer, item_action
):
    sold, kept = [await piece(db_session, test_user) for _ in range(2)]
    await answer(sold, "sell")
    await answer(kept, "keep")
    await item_action(kept, "archive", {})

    for item in (sold, kept):
        assert (await item_action(item, "restore"))["is_archived"] is False

    assert await stored_answer(db_session, sold) is None
    assert (await stored_answer(db_session, kept)).outcome == "keep"
    assert await offered() == [str(sold.id)]


async def test_another_persons_piece_is_not_found(db_session, test_user, answer, undo):
    theirs = await piece(db_session, await another_user(db_session))
    considering = await piece(db_session, test_user)
    db_session.add(ItemPurchase(item_id=considering.id, state="considering"))
    await db_session.commit()

    for item in (theirs, considering):
        await answer(item, "sell", code=404)
        await undo(item, code=404)
        assert await archived_as(db_session, item) is None


@pytest.mark.parametrize(
    "outcome,reason,ask_again_on",
    [
        ("burn", None, TODAY),
        ("keep", "too_old", TODAY),
        ("saving", "doesnt_fit", TODAY),
        ("keep", None, None),
        ("sell", None, TODAY),
    ],
)
async def test_the_table_refuses_a_bad_answer(db_session, test_user, outcome, reason, ask_again_on):
    item = await piece(db_session, test_user)
    db_session.add(
        ItemReview(
            item_id=item.id,
            user_id=test_user.id,
            outcome=outcome,
            reason=reason,
            ask_again_on=ask_again_on,
            answered_at=NOW,
        )
    )
    with pytest.raises(IntegrityError, match="ck_item_reviews"):
        await db_session.flush()
    await db_session.rollback()


async def test_the_migration_goes_down_and_up_with_answers_stored(db_session, test_user, answer):
    kept, sold = [await piece(db_session, test_user) for _ in range(2)]
    await answer(kept, "keep")
    await answer(sold, "sell")
    stored = select(func.to_jsonb(text("clothing_items"))).where(
        ClothingItem.id.in_([kept.id, sold.id])
    )
    stored = stored.select_from(ClothingItem).order_by(ClothingItem.id)
    before = list(await db_session.scalars(stored))

    async with migration_downgrade(db_session, "ac1070000003"):
        assert await db_session.scalar(text("SELECT to_regclass('item_reviews')")) is None
        assert list(await db_session.scalars(stored)) == before

    assert await db_session.scalar(select(func.count()).select_from(ItemReview)) == 0
    await db_session.refresh(kept)
    await answer(kept, "keep")
    await db_session.delete(await db_session.get(ClothingItem, kept.id))
    await db_session.commit()
    assert await stored_answer(db_session, kept) is None
