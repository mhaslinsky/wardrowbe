from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.trip import Trip
from app.services.trip_service import TripService


@pytest.fixture
async def adopted(db_session, test_user):
    first_date = date(2030, 10, 24)
    item = ClothingItem(user_id=test_user.id, type="shirt", image_path="trip-shirt")
    db_session.add(item)
    await db_session.flush()
    key = str(item.id)

    async def dated_outfit(day, **fields):
        outfit = Outfit(
            user_id=test_user.id,
            occasion="casual",
            scheduled_for=day,
            source=OutfitSource.on_demand,
            items=[OutfitItem(item_id=item.id, position=0)],
            **fields,
        )
        db_session.add(outfit)
        await db_session.flush()
        return outfit

    original = await dated_outfit(first_date, identity_key=key)

    async def suggest(day, *, outfit=None, status="suggested"):
        suggestion = OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=(outfit or original).id,
            origin="on_demand",
            suggested_for=day,
            proposed_items=[{"item_id": key, "layer_type": None, "position": 0}],
            status=status,
        )
        db_session.add(suggestion)
        await db_session.flush()
        return suggestion

    async def plan(*suggestions, legacy=None):
        days = [
            {
                "date": suggestion.suggested_for.isoformat(),
                "outfit_id": str(suggestion.outfit_id),
                "suggestion_id": str(suggestion.id),
            }
            for suggestion in suggestions
        ]
        if legacy is not None:
            days[-1]["legacy_outfit_id"] = str(legacy.id)
        trip = Trip(
            user_id=test_user.id,
            destination="Paris",
            start_date=suggestions[0].suggested_for,
            end_date=suggestions[-1].suggested_for,
            occasions=["casual"],
            packing=[],
            days=days,
        )
        db_session.add(trip)
        await db_session.flush()
        return trip

    trip = await plan(await suggest(first_date))

    async def delete_trip(target=trip):
        await db_session.commit()
        assert await TripService(db_session).delete(test_user, target.id)

    return SimpleNamespace(
        first_date=first_date,
        next_date=first_date + timedelta(days=1),
        original=original,
        key=key,
        trip=trip,
        dated_outfit=dated_outfit,
        suggest=suggest,
        plan=plan,
        delete_trip=delete_trip,
    )


@pytest.mark.usefixtures("before_cutover")
async def test_delete_trip_moves_key_along_three_trips(db_session, adopted):
    second = await adopted.dated_outfit(
        adopted.next_date, created_at=datetime(2030, 10, 20, tzinfo=UTC)
    )
    second_trip = await adopted.plan(await adopted.suggest(adopted.next_date), legacy=second)
    third_date = adopted.next_date + timedelta(days=1)
    third = await adopted.dated_outfit(third_date, created_at=datetime(2030, 10, 21, tzinfo=UTC))
    third_trip = await adopted.plan(await adopted.suggest(third_date), legacy=third)

    await adopted.delete_trip()
    await db_session.refresh(second_trip)
    await db_session.refresh(third_trip)
    assert second_trip.days[0]["outfit_id"] == str(second.id)
    assert "legacy_outfit_id" not in second_trip.days[0]
    assert third_trip.days[0]["outfit_id"] == str(second.id)
    assert third_trip.days[0]["legacy_outfit_id"] == str(third.id)

    await adopted.delete_trip(second_trip)
    await db_session.refresh(third_trip)
    assert third_trip.days[0]["outfit_id"] == str(third.id)
    assert "legacy_outfit_id" not in third_trip.days[0]
    await db_session.refresh(third)
    assert third.identity_key == adopted.key
    await adopted.delete_trip(third_trip)
    assert await db_session.get(Outfit, third.id) is None


@pytest.mark.usefixtures("before_cutover")
async def test_delete_trip_skips_its_own_repeated_pieces_row(db_session, adopted):
    repeated = await adopted.dated_outfit(
        adopted.next_date, created_at=datetime(2030, 10, 20, tzinfo=UTC)
    )
    trip_repeat = await adopted.suggest(adopted.next_date)
    adopted.trip.end_date = adopted.next_date
    adopted.trip.days = [
        *adopted.trip.days,
        {
            "date": adopted.next_date.isoformat(),
            "outfit_id": str(adopted.original.id),
            "legacy_outfit_id": str(repeated.id),
            "suggestion_id": str(trip_repeat.id),
        },
    ]
    remaining = await adopted.suggest(adopted.next_date)
    heir = await adopted.dated_outfit(
        adopted.next_date, created_at=datetime(2030, 10, 21, tzinfo=UTC)
    )

    await adopted.delete_trip()

    assert await db_session.get(Outfit, repeated.id) is None
    await db_session.refresh(remaining)
    assert remaining.outfit_id == heir.id


@pytest.mark.usefixtures("before_cutover")
@pytest.mark.parametrize("lineage", ["cloned_from_outfit_id", "replaces_outfit_id"])
async def test_delete_trip_skips_edited_candidate(db_session, adopted, lineage):
    other = await adopted.dated_outfit(adopted.first_date - timedelta(days=1))
    edited = await adopted.dated_outfit(
        adopted.next_date,
        created_at=datetime(2030, 10, 20, tzinfo=UTC),
        **{lineage: other.id},
    )
    heir = await adopted.dated_outfit(
        adopted.next_date, created_at=datetime(2030, 10, 21, tzinfo=UTC)
    )
    remaining = await adopted.suggest(adopted.next_date)

    await adopted.delete_trip()

    await db_session.refresh(edited)
    await db_session.refresh(remaining)
    assert edited.identity_key is None
    assert remaining.outfit_id == heir.id


@pytest.mark.usefixtures("before_cutover")
@pytest.mark.parametrize("status", ["not_today", "expired"])
async def test_delete_trip_repoints_closed_suggestion(db_session, adopted, status):
    heir = await adopted.dated_outfit(adopted.next_date, reasoning="Other day's forecast")
    remaining = await adopted.suggest(adopted.next_date, status=status)

    await adopted.delete_trip()

    await db_session.refresh(remaining)
    await db_session.refresh(heir)
    assert remaining.outfit_id == heir.id
    assert remaining.status == status
    assert heir.scheduled_for == adopted.next_date
    assert heir.reasoning == "Other day's forecast"


@pytest.mark.usefixtures("before_cutover")
async def test_delete_trip_uses_oldest_heir_across_two_remaining_dates(db_session, adopted):
    later_date = adopted.next_date + timedelta(days=1)
    created_at = datetime(2030, 10, 20, tzinfo=UTC)
    earliest_date = await adopted.dated_outfit(
        adopted.next_date, created_at=created_at + timedelta(days=1)
    )
    lower_id, higher_id = sorted((uuid4(), uuid4()))
    later_id = await adopted.dated_outfit(later_date, created_at=created_at, id=higher_id)
    heir = await adopted.dated_outfit(later_date, created_at=created_at, id=lower_id)
    first = await adopted.suggest(adopted.next_date)
    second = await adopted.suggest(later_date)

    await adopted.delete_trip()

    for suggestion in (first, second):
        await db_session.refresh(suggestion)
        assert suggestion.outfit_id == heir.id
    for outfit in (earliest_date, later_id):
        await db_session.refresh(outfit)
        assert outfit.identity_key is None


@pytest.mark.parametrize("candidate", ["missing", "different_pieces", "foreign"])
async def test_delete_trip_keeps_key_when_no_heir_matches(db_session, adopted, candidate):
    remaining = await adopted.suggest(adopted.next_date)
    if candidate != "missing":
        heir = await adopted.dated_outfit(adopted.next_date)
        if candidate == "different_pieces":
            other_item = ClothingItem(user_id=heir.user_id, type="shirt", image_path="other-shirt")
            db_session.add(other_item)
            await db_session.flush()
            heir.items[0].item_id = other_item.id
        else:
            from app.models.user import User

            other = User(email=f"{uuid4()}@example.com", display_name="Other")
            db_session.add(other)
            await db_session.flush()
            heir.user_id = other.id

    await adopted.delete_trip()

    await db_session.refresh(remaining)
    await db_session.refresh(adopted.original)
    assert remaining.outfit_id == adopted.original.id
    assert adopted.original.identity_key == adopted.key
    assert adopted.original.scheduled_for == adopted.first_date


@pytest.mark.usefixtures("before_cutover")
@pytest.mark.parametrize(
    "reason",
    ["wear", "same_date_suggestion", "rating", "self_id", "dated_reference", "legacy_reference"],
)
async def test_delete_trip_keeps_original_when_move_is_blocked(db_session, adopted, reason):
    heir = await adopted.dated_outfit(adopted.next_date)
    remaining = await adopted.suggest(adopted.next_date)
    kept_key = adopted.key
    if reason == "wear":
        db_session.add(
            OutfitWear(
                user_id=adopted.original.user_id,
                outfit_id=adopted.original.id,
                local_date=adopted.first_date,
            )
        )
    elif reason == "same_date_suggestion":
        await adopted.suggest(adopted.first_date, status="expired")
    elif reason == "rating":
        adopted.original.rating = 4
    elif reason == "self_id":
        kept_key = str(adopted.original.id)
        adopted.original.identity_key = kept_key
    elif reason == "dated_reference":
        dated_suggestion = await adopted.suggest(adopted.first_date)
        other_trip = await adopted.plan(dated_suggestion)
        other_trip.days = [
            {"date": adopted.first_date.isoformat(), "outfit_id": str(adopted.original.id)}
        ]
        await db_session.delete(dated_suggestion)
    else:
        await adopted.plan(
            await adopted.suggest(adopted.next_date, outfit=heir), legacy=adopted.original
        )

    await adopted.delete_trip()

    await db_session.refresh(heir)
    await db_session.refresh(remaining)
    assert await db_session.get(Outfit, adopted.original.id) is not None
    await db_session.refresh(adopted.original)
    assert heir.identity_key is None
    assert remaining.outfit_id == adopted.original.id
    assert adopted.original.identity_key == kept_key
    assert adopted.original.scheduled_for == adopted.first_date
