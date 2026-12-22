"""What points at an outfit follows the wear or the suggestion that a split moves (WAR-44)."""

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.database import Base
from app.models.notification import Notification
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.services import outfit_repoint
from app.utils.timezone import get_user_today
from tests.outfit_migration_helpers import seed_user, write_file
from tests.test_outfit_merge_service import DAY, closet, outfit, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required
from tests.test_outfit_regroup_apply import apply, belt_history, state
from tests.test_outfit_regroup_preview import keyed, preview, set_types, sock_pair

SENT = datetime.combine(DAY, datetime.min.time(), UTC) + timedelta(hours=12)


def test_every_reference_to_an_outfit_says_what_a_split_does_with_it():
    foreign = {
        f"{table.name}.{key.parent.name}"
        for table in Base.metadata.sorted_tables
        for key in table.foreign_keys
        if key.column.table.name == "outfits"
    }
    named = foreign | set(outfit_repoint.REPOINTED)

    assert named - set(outfit_repoint.ON_SPLIT) == set()
    assert set(outfit_repoint.ON_SPLIT.values()) <= {"wear", "suggestion", "stays"}


def day(outfit_id, suggestion_id=None, on=DAY):
    entry = {"date": on.isoformat(), "outfit_id": str(outfit_id)}
    return entry | ({"suggestion_id": str(suggestion_id)} if suggestion_id else {})


async def trip(db, user, *days):
    row = Trip(
        user_id=user.id,
        destination="Lisbon",
        start_date=DAY,
        end_date=DAY,
        occasions=[],
        days=list(days),
        packing=[],
    )
    db.add(row)
    await db.flush()
    return row.id


async def notification(db, user, outfit_id, suggestion_id=None):
    row = Notification(
        user_id=user.id,
        outfit_id=outfit_id,
        suggestion_id=suggestion_id,
        channel="ntfy",
        payload={},
        created_at=SENT,
    )
    db.add(row)
    await db.flush()
    return row.id


async def test_a_trip_day_and_notifications_follow_the_suggestion_that_moved(
    client, auth_headers, db_session, test_user
):
    original, _other, worn, _pieces = await belt_history(db_session, test_user)
    trip_id = await trip(db_session, test_user, day(original, worn), day(original))
    named = await notification(db_session, test_user, original, worn)
    unnamed = await notification(db_session, test_user, original)
    await db_session.commit()

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    moved_to = await db_session.scalar(
        select(OutfitSuggestion.outfit_id).where(OutfitSuggestion.id == worn)
    )
    days = await db_session.scalar(select(Trip.days).where(Trip.id == trip_id))
    assert [entry["outfit_id"] for entry in days] == [str(moved_to), str(original)]
    for row_id in (named, unnamed):
        assert moved_to == await db_session.scalar(
            select(Notification.outfit_id).where(Notification.id == row_id)
        )


async def test_a_replayed_selfie_confirm_answers_with_the_outfit_that_now_holds_the_wear(
    client, auth_headers, db_session, test_user
):
    original, other, _worn, pieces = await belt_history(db_session, test_user)
    request_id = uuid4()
    item_ids = sorted(str(item.id) for item in pieces)
    db_session.add(
        SelfieConfirm(
            user_id=test_user.id,
            request_id=request_id,
            payload_hash=hashlib.sha256(",".join(item_ids).encode()).hexdigest(),
            worn_on=DAY + timedelta(days=1),
            outfit_id=original,
        )
    )
    await db_session.commit()
    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    response = await client.post(
        "/api/v1/selfie/confirm",
        json={"request_id": str(request_id), "item_ids": item_ids},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["wear_id"] == str(other)
    assert response.json()["id"] != str(original)


async def test_each_side_of_a_split_shows_its_own_newest_photo(
    client, auth_headers, db_session, test_user
):
    original, other, _worn, _pieces = await belt_history(db_session, test_user)
    photos = list(
        await db_session.scalars(select(OutfitPhoto).where(OutfitPhoto.outfit_id == original))
    )
    moved_photo = next(photo for photo in photos if photo.wear_id == other)
    kept_photo = next(photo for photo in photos if photo.wear_id is None)
    for photo, name, hours in ((kept_photo, "kept", 1), (moved_photo, "moved", 2)):
        photo.paths = {"image_path": f"{test_user.id}/{name}.jpg"}
        photo.created_at = SENT + timedelta(hours=hours)
    row = await db_session.get(Outfit, original)
    row.selfie_paths, row.card_image_choice = moved_photo.paths, "photo"
    write_file(Path(get_settings().storage_path), moved_photo.paths["image_path"])
    await db_session.commit()

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    shown = {
        row.id: (row.selfie_paths, row.card_image_choice)
        for row in await db_session.execute(
            select(Outfit.__table__).where(Outfit.user_id == test_user.id)
        )
    }
    [made] = set(shown) - {original}
    assert shown[original] == (kept_photo.paths, "photo")
    assert shown[made][0] == moved_photo.paths
    # The requests share this session; a live one would read the rows afresh.
    db_session.expire_all()
    await db_session.refresh(test_user)
    for outfit_id, name in ((original, "kept"), (made, "moved")):
        record = await client.get(f"/api/v1/outfit-records/{outfit_id}", headers=auth_headers)
        assert f"{name}.jpg" in record.json()["card_image_url"]
    wears = (await client.get("/api/v1/wears", headers=auth_headers)).json()
    assert "moved.jpg" in str(wears)


async def test_a_photo_choice_with_no_photo_left_becomes_automatic(
    client, auth_headers, db_session, test_user
):
    original, _other, _worn, _pieces = await belt_history(db_session, test_user)
    for photo in await db_session.scalars(
        select(OutfitPhoto).where(OutfitPhoto.outfit_id == original, OutfitPhoto.wear_id.is_(None))
    ):
        await db_session.delete(photo)
    row = await db_session.get(Outfit, original)
    row.selfie_paths, row.card_image_choice = {"image_path": "moved.jpg"}, "photo"
    await db_session.commit()

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    kept = (await db_session.execute(select(Outfit.__table__).where(Outfit.id == original))).one()
    assert (kept.selfie_paths, kept.card_image_choice) == (None, "automatic")


async def test_the_reply_names_the_new_outfit_and_learning_is_rebuilt(
    client, auth_headers, db_session, test_user
):
    original, *_rest = await belt_history(db_session, test_user)
    await db_session.commit()

    with patch("app.api.preferences.LearningService.relearn") as relearn:
        response = await apply(client, auth_headers, {"belt": True})

    [result] = response.json()["results"]
    made = await db_session.scalar(
        select(Outfit.id).where(Outfit.user_id == test_user.id, Outfit.id != original)
    )
    assert result["outfit_id"] == str(made)
    [(user_id, pairs), _keywords] = relearn.call_args
    assert user_id == test_user.id and pairs


async def test_the_preview_file_a_merge_drops_is_removed(
    client, auth_headers, db_session, test_user
):
    first, second, _grey, _navy = await sock_pair(db_session, test_user)
    root = Path(get_settings().storage_path)
    files = []
    for place, outfit_id in enumerate((first, second)):
        name = f"{test_user.id}/preview-{uuid4()}.png"
        files.append(write_file(root, name))
        db_session.add(
            OutfitPreview(
                outfit_id=outfit_id,
                user_id=test_user.id,
                paths={"image_path": name},
                created_at=SENT + timedelta(hours=place),
            )
        )
    await db_session.commit()

    assert (await apply(client, auth_headers, {"socks": False})).status_code == 200

    assert [file.exists() for file in files] == [False, True]


async def test_a_refused_apply_leaves_no_preferences_row(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    await belt_history(db_session, test_user)
    await db_session.commit()

    response = await apply(client, auth_headers, {"belt": True}, token="0" * 64)

    assert response.status_code == 409
    found = await db_session.scalar(
        select(UserPreference.user_id).where(UserPreference.user_id == user_id)
    )
    assert found is None


async def held_row(client, auth_headers, db, engine, table, row_id, types):
    """Apply while another transaction holds a lock on one row."""
    token = (await preview(client, auth_headers, types))["token"]
    await db.commit()
    async with engine.connect() as other:
        await other.execute(
            text(f"SELECT 1 FROM {table} WHERE id = :id FOR UPDATE"), {"id": row_id}
        )
        with patch("app.services.outfit_regroup_service.LOCK_TIMEOUT", "100ms"):
            response = await apply(client, auth_headers, types, token=token)
        await other.rollback()
    return response


async def test_apply_waits_for_a_rating_being_written_on_any_of_the_outfits(
    client, auth_headers, db_session, async_engine, test_user
):
    user_id = test_user.id
    await set_types(db_session, test_user, {})
    await belt_history(db_session, test_user)
    (shirt,) = await closet(db_session, test_user, "shirt")
    elsewhere = await keyed(db_session, test_user, [shirt])
    await db_session.commit()
    before = await state(db_session, user_id)

    response = await held_row(
        client, auth_headers, db_session, async_engine, "outfits", elsewhere, {"belt": True}
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "error_code": "REGROUP_BUSY",
        "message": "Try again in a moment",
    }
    assert await state(db_session, user_id) == before


async def test_apply_waits_for_a_family_rating_being_edited(
    client, auth_headers, db_session, async_engine, test_user
):
    relative = await seed_user(db_session)
    await set_types(db_session, test_user, {})
    await belt_history(db_session, test_user)
    (shirt,) = await closet(db_session, test_user, "shirt")
    elsewhere = await outfit(db_session, test_user, [shirt])
    rating = FamilyOutfitRating(outfit_id=elsewhere, user_id=relative.id, rating=3)
    db_session.add(rating)
    await db_session.commit()

    response = await held_row(
        client,
        auth_headers,
        db_session,
        async_engine,
        "family_outfit_ratings",
        rating.id,
        {"belt": True},
    )

    assert response.status_code == 409, response.text


async def until_one_waits(connection):
    """Return once the database shows a session waiting for a lock."""
    query = text("SELECT count(*) FROM pg_locks WHERE NOT granted")
    async with asyncio.timeout(10):
        while not await connection.scalar(query):
            await asyncio.sleep(0.01)


async def test_apply_locks_the_user_row_before_any_outfit(
    client, auth_headers, db_session, async_engine, test_user
):
    user_id = test_user.id
    await set_types(db_session, test_user, {})
    original, *_rest = await belt_history(db_session, test_user)
    await db_session.commit()
    token = (await preview(client, auth_headers, {"belt": True}))["token"]
    await db_session.commit()

    async with async_engine.connect() as other:
        await other.execute(
            text("SELECT 1 FROM users WHERE id = :id FOR NO KEY UPDATE"), {"id": user_id}
        )
        applying = asyncio.create_task(apply(client, auth_headers, {"belt": True}, token=token))
        await until_one_waits(other)
        # Refused at once if apply already held the outfit.
        await other.execute(
            text("SELECT 1 FROM outfits WHERE id = :id FOR UPDATE NOWAIT"), {"id": original}
        )
        await other.rollback()
        response = await applying

    assert response.status_code == 200, response.text


@pytest.mark.parametrize(("sqlstate", "busy"), [("40P01", True), ("23505", False)])
async def test_only_a_lock_failure_answers_busy(
    client, auth_headers, db_session, test_user, sqlstate, busy
):
    await belt_history(db_session, test_user)
    await db_session.commit()
    token = (await preview(client, auth_headers, {"belt": True}))["token"]
    original_error = Exception("from the database")
    original_error.sqlstate = sqlstate
    failure = DBAPIError("SELECT", {}, original_error)

    with patch("app.services.outfit_regroup_service._lock_rows", side_effect=failure):
        try:
            response = await apply(client, auth_headers, {"belt": True}, token=token)
        except DBAPIError:
            assert not busy
            return

    if busy:
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["error_code"] == "REGROUP_BUSY"
    else:
        assert response.status_code == 500, response.text


async def test_learning_is_rebuilt_for_both_outfits_of_a_moved_suggestion(
    client, auth_headers, db_session, test_user
):
    shirt, pants, brown, black = await closet(
        db_session, test_user, "shirt", "pants", "belt", "belt"
    )
    await set_types(db_session, test_user, {"belt": True})
    lost = await keyed(db_session, test_user, [shirt, pants, brown])
    await keyed(db_session, test_user, [shirt, pants, black], day=1)
    proposed = await suggestion(db_session, test_user, lost)
    (await db_session.get(OutfitSuggestion, proposed)).proposed_items = [
        {"item_id": str(item.id), "layer_type": None, "position": place}
        for place, item in enumerate((shirt, pants, black))
    ]
    pairs = {
        tuple(sorted((one.id, two.id)))
        for belt in (brown, black)
        for one, two in ((shirt, pants), (shirt, belt), (pants, belt))
    }
    await db_session.commit()

    with patch("app.api.preferences.LearningService.relearn") as relearn:
        assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    assert {tuple(sorted(pair)) for pair in relearn.call_args.args[1]} == pairs


async def open_today(db, user, outfit_id, pieces=()):
    """An option still on offer, proposing these pieces."""
    row = await db.get(OutfitSuggestion, await suggestion(db, user, outfit_id))
    row.suggested_for = get_user_today(user)
    row.proposed_items = [
        {"item_id": str(item.id), "layer_type": None, "position": place}
        for place, item in enumerate(pieces)
    ]
    await db.flush()
    return row.id


@pytest.mark.parametrize("worn", [False, True], ids=["outside-any-group", "mark-put-back"])
async def test_a_suggestion_moved_onto_a_never_outfit_is_closed(
    client, auth_headers, db_session, test_user, worn
):
    shirt, pants, shorts, brown, black = await closet(
        db_session, test_user, "shirt", "pants", "shorts", "belt", "belt"
    )
    marked_at = datetime(2026, 3, 1, tzinfo=UTC)
    # Belts count already, or start counting now so that the marked outfit takes a new key.
    await set_types(db_session, test_user, {} if worn else {"belt": True})
    # Where the suggestion sits now; other trousers, so its key never meets the other one.
    lost = await keyed(db_session, test_user, [shirt, shorts, brown])
    never = await keyed(db_session, test_user, [shirt, pants, black], day=1, never_at=marked_at)
    if worn:
        # Logged after the mark, which a merge would clear and apply puts back.
        await wear(db_session, test_user, never, [shirt, pants, black])
    moved = await open_today(db_session, test_user, lost, [shirt, pants, black])
    await db_session.commit()

    assert (await apply(client, auth_headers, {"belt": True})).status_code == 200

    row = (
        await db_session.execute(
            select(OutfitSuggestion.outfit_id, OutfitSuggestion.status).where(
                OutfitSuggestion.id == moved
            )
        )
    ).one()
    assert tuple(row) == (never, "skipped")
    assert await db_session.scalar(select(Outfit.never_at).where(Outfit.id == never)) == marked_at
