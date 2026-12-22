"""The shared routine that moves references from merged outfits to their survivors."""

import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.database import Base
from app.models.item import ClothingItem, ItemHistory
from app.models.learning import OutfitPerformance
from app.models.notification import Notification
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview, PreviewFeedback
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.services import outfit_repoint
from app.services.outfit_repoint import repoint_outfits
from tests.conftest import migration_environment
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
    table_contents,
    write_file,
)

DAY = date(2026, 3, 10)
EARLY = datetime(2026, 2, 1, tzinfo=UTC)
LATE = EARLY + timedelta(days=1)


async def _group(db_session, count=2, **fields):
    """A survivor and the outfits merged into it, oldest first."""
    user = await seed_user(db_session)
    outfits = [await seed_outfit(db_session, user, day=day, **fields) for day in range(count)]
    return user, *outfits


async def _add(db_session, *rows):
    db_session.add_all(rows)
    await db_session.flush()
    return rows


async def _repoint(db_session, user, survivor, *merged):
    result = await repoint_outfits(db_session, user.id, {old.id: survivor.id for old in merged})
    db_session.expire_all()
    return result


def _comment(user, outfit, previewed=EARLY, **fields):
    fields.setdefault("kind", "comment")
    return PreviewFeedback(
        user_id=user.id, outfit_id=outfit.id, preview_created_at=previewed, note="n", **fields
    )


async def test_every_reference_follows_its_outfit(db_session):
    user, survivor, merged = await _group(db_session)
    member = await seed_user(db_session)
    owner = {"user_id": user.id, "outfit_id": merged.id}
    await _add(
        db_session,
        Notification(**owner, channel="ntfy", payload={}),
        SelfieConfirm(**owner, request_id=uuid4(), payload_hash="h", worn_on=DAY),
        OutfitWear(**owner, local_date=DAY),
        OutfitSuggestion(**owner, suggested_for=DAY, origin="manual"),
        OutfitPhoto(**owner, paths={}),
        InspirationImport(**owner, payload={}),
        PreviewFeedback(**owner, kind="like", note=""),
        OutfitPreview(**owner, paths={}),
        OutfitPerformance(**owner, occasion="casual"),
        FamilyOutfitRating(outfit_id=merged.id, user_id=member.id, rating=4),
    )
    [item] = await _add(db_session, ClothingItem(user_id=user.id, type="shirt", image_path="a.jpg"))
    await _add(db_session, ItemHistory(item_id=item.id, outfit_id=merged.id, worn_at=DAY))
    # A link change alters the outfits table while deferred reference checks are pending.
    pointer = await seed_outfit(db_session, user, replaces_outfit_id=merged.id)
    survivor_id, merged_id, pointer_id = survivor.id, merged.id, pointer.id

    result = await _repoint(db_session, user, survivor, merged)

    for column in outfit_repoint.MOVED_COLUMNS:
        assert list(await db_session.scalars(select(column))) == [survivor_id], column
        assert result.moved[f"{column.class_.__tablename__}.{column.key}"] == 1, column
    link = select(Outfit.replaces_outfit_id).where(Outfit.id == pointer_id)
    assert await db_session.scalar(link) == survivor_id != merged_id
    assert result.dropped == []
    await db_session.commit()


def test_every_foreign_key_to_outfits_is_moved_or_exempt():
    referencing = {
        f"{table.name}.{key.parent.name}"
        for table in Base.metadata.tables.values()
        for key in table.foreign_keys
        if key.column.table.name == "outfits"
    }

    assert referencing == {*outfit_repoint.REPOINTED, *outfit_repoint.EXEMPT}


@pytest.mark.parametrize("survivor_is_newest", [False, True])
async def test_the_newest_performance_and_preview_of_a_group_are_kept(
    db_session, storage_root, survivor_is_newest
):
    user, survivor, merged = await _group(db_session)
    ages = (LATE, EARLY) if survivor_is_newest else (EARLY, LATE)
    for outfit, age, name in zip((survivor, merged), ages, ("first", "second"), strict=True):
        file = write_file(Path(storage_root), f"{user.id}/{name}.jpg")
        await _add(
            db_session,
            OutfitPerformance(outfit_id=outfit.id, user_id=user.id, occasion=name, computed_at=age),
            OutfitPreview(
                outfit_id=outfit.id,
                user_id=user.id,
                created_at=age,
                cache_key=name,
                paths={"front": f"{user.id}/{name}.jpg"},
            ),
        )
    survivor_id, user_id = survivor.id, user.id
    loser_id, loser = (merged.id, "second") if survivor_is_newest else (survivor.id, "first")
    kept = "first" if survivor_is_newest else "second"

    result = await _repoint(db_session, user, survivor, merged)
    await db_session.commit()

    [performance] = await db_session.scalars(select(OutfitPerformance))
    [preview] = await db_session.scalars(select(OutfitPreview))
    assert (performance.outfit_id, performance.occasion) == (survivor_id, kept)
    assert (preview.outfit_id, preview.cache_key) == (survivor_id, kept)
    entry = {"outfit_id": str(loser_id), "survivor_id": str(survivor_id)}
    assert result.dropped == [
        {"table": "outfit_performances", **entry},
        {"table": "outfit_previews", **entry, "paths": [f"{user_id}/{loser}.jpg"]},
    ]
    assert file.is_file()
    assert Path(storage_root, f"{user_id}/{loser}.jpg").is_file()


async def test_the_newest_preview_comment_of_each_unique_key_is_kept(db_session):
    user, survivor, merged = await _group(db_session)
    other = await seed_user(db_session)
    old, new, other_preview, other_user, like, second_like = await _add(
        db_session,
        _comment(user, survivor, created_at=EARLY, paths={"front": "old.jpg"}),
        _comment(user, merged, created_at=LATE),
        _comment(user, merged, previewed=LATE, created_at=EARLY),
        _comment(other, merged, created_at=EARLY),
        _comment(user, survivor, kind="like", created_at=EARLY),
        _comment(user, merged, kind="like", created_at=EARLY),
    )
    kept = {row.id for row in (new, other_preview, other_user, like, second_like)}
    old_id, survivor_id = old.id, survivor.id

    result = await _repoint(db_session, user, survivor, merged)

    rows = list(await db_session.scalars(select(PreviewFeedback)))
    assert {row.id for row in rows} == kept
    assert {row.outfit_id for row in rows} == {survivor_id}
    [dropped] = result.dropped
    assert (dropped["id"], dropped["paths"]) == (str(old_id), ["old.jpg"])


@pytest.mark.parametrize("model", [OutfitWear, FamilyOutfitRating])
async def test_a_clash_the_migration_should_have_merged_is_named(db_session, model):
    user, survivor, merged = await _group(db_session)
    fields = (
        {"user_id": user.id, "local_date": DAY}
        if model is OutfitWear
        else {"user_id": user.id, "rating": 3}
    )
    rows = await _add(
        db_session, *(model(outfit_id=outfit.id, **fields) for outfit in (survivor, merged))
    )
    names = sorted(str(row.id) for row in rows)

    with pytest.raises(ValueError, match=model.__tablename__) as clash:
        await _repoint(db_session, user, survivor, merged)

    assert all(name in str(clash.value) for name in names)


async def test_links_move_to_survivors_and_a_survivor_inherits_the_oldest(db_session):
    user, survivor, older, newer = await _group(db_session, 3)
    outside, second_outside = [await seed_outfit(db_session, user) for _ in range(2)]
    pointer = await seed_outfit(
        db_session, user, replaces_outfit_id=older.id, cloned_from_outfit_id=newer.id
    )
    survivor.replaces_outfit_id = newer.id
    older.replaces_outfit_id = outside.id
    newer.replaces_outfit_id = second_outside.id
    older.cloned_from_outfit_id = survivor.id
    newer.cloned_from_outfit_id = second_outside.id
    await db_session.flush()
    survivor_id, outside_id, second_id = survivor.id, outside.id, second_outside.id
    pointer_id, older_id = pointer.id, older.id

    await _repoint(db_session, user, survivor, older, newer)

    links = {
        row.id: (row.replaces_outfit_id, row.cloned_from_outfit_id)
        for row in await db_session.scalars(select(Outfit))
    }
    assert links[pointer_id] == (survivor_id, survivor_id)
    assert links[survivor_id] == (outside_id, second_id)
    assert links[older_id] == (outside_id, survivor_id)


async def test_a_link_that_would_point_at_its_own_row_becomes_null(db_session):
    user, survivor, merged = await _group(db_session)
    survivor.cloned_from_outfit_id = merged.id
    merged.cloned_from_outfit_id = survivor.id
    await db_session.flush()
    survivor_id = survivor.id

    await _repoint(db_session, user, survivor, merged)

    kept = await db_session.scalar(select(Outfit).where(Outfit.id == survivor_id))
    assert kept.cloned_from_outfit_id is None


async def test_trip_days_keep_their_order_and_other_keys(db_session):
    user, survivor, merged = await _group(db_session)
    other = await seed_user(db_session)
    old, new, kept = str(merged.id), str(survivor.id), str(uuid4())
    days = [
        {"date": "2026-03-12", "outfit_id": old, "low": 3, "suggestion_id": "s"},
        "not a day",
        {"outfit_id": new, "legacy_outfit_id": old},
        {"outfit_id": kept, "legacy_outfit_id": old},
        {"outfit_id": kept, "legacy_outfit_id": kept},
    ]
    trips = await _add(
        db_session,
        *(
            Trip(
                user_id=owner.id,
                destination="Oslo",
                start_date=DAY,
                end_date=DAY,
                occasions=[],
                days=days,
                packing=[],
            )
            for owner in (user, other)
        ),
    )
    mine, theirs = [trip.id for trip in trips]

    result = await _repoint(db_session, user, survivor, merged)

    stored = dict((await db_session.execute(select(Trip.id, Trip.days))).tuples().all())
    assert stored[mine] == [
        {"date": "2026-03-12", "outfit_id": new, "low": 3, "suggestion_id": "s"},
        "not a day",
        {"outfit_id": new},
        {"outfit_id": kept, "legacy_outfit_id": new},
        {"outfit_id": kept, "legacy_outfit_id": kept},
    ]
    assert stored[theirs] == days
    assert result.moved["trips.days"] == 3


async def test_folding_an_earlier_survivor_moves_its_map_rows(db_session):
    user, survivor, folded = await _group(db_session)
    gone = uuid4()
    payload = {"image_path": "kept.jpg"}
    await _add(
        db_session,
        OutfitIdMap(
            old_outfit_id=gone,
            new_outfit_id=folded.id,
            user_id=user.id,
            merged_payload=payload,
        ),
        OutfitIdMap(old_outfit_id=folded.id, new_outfit_id=folded.id, user_id=user.id),
    )
    survivor_id, folded_id = survivor.id, folded.id

    await _repoint(db_session, user, survivor, folded)

    rows = {row.old_outfit_id: row for row in await db_session.scalars(select(OutfitIdMap))}
    assert {old: row.new_outfit_id for old, row in rows.items()} == {
        gone: survivor_id,
        folded_id: survivor_id,
    }
    assert rows[gone].merged_payload == payload


async def test_no_updated_at_moves_and_the_triggers_stay_on(db_session):
    user, survivor, merged = await _group(db_session, updated_at=EARLY)
    pointer = await seed_outfit(db_session, user, replaces_outfit_id=merged.id, updated_at=EARLY)
    member = await seed_user(db_session)
    notification, rating = await _add(
        db_session,
        Notification(
            user_id=user.id, outfit_id=merged.id, channel="ntfy", payload={}, updated_at=EARLY
        ),
        FamilyOutfitRating(outfit_id=merged.id, user_id=member.id, rating=4, updated_at=EARLY),
    )
    stamps = [
        select(Outfit.updated_at).where(Outfit.id == pointer.id),
        select(Notification.updated_at).where(Notification.id == notification.id),
        select(FamilyOutfitRating.updated_at).where(FamilyOutfitRating.id == rating.id),
    ]

    await _repoint(db_session, user, survivor, merged)

    assert [await db_session.scalar(stamp) for stamp in stamps] == [EARLY] * 3
    disabled = await db_session.scalar(
        text(
            "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'update%updated_at' "
            "AND tgenabled = 'D'"
        )
    )
    assert disabled == 0


async def test_the_routine_leaves_the_commit_to_its_caller(async_engine, db_session):
    user, survivor, merged = await _group(db_session)
    await _add(db_session, OutfitWear(outfit_id=merged.id, user_id=user.id, local_date=DAY))
    await db_session.commit()
    before = await table_contents(async_engine)

    await repoint_outfits(db_session, user.id, {merged.id: survivor.id})

    assert await table_contents(async_engine) == before


async def test_an_outfit_mapped_to_itself_is_not_a_merge(db_session):
    user, survivor, _ = await _group(db_session)

    result = await repoint_outfits(db_session, user.id, {survivor.id: survivor.id})

    assert not any(result.moved.values())


@pytest.mark.parametrize("case", ["another_users", "missing", "chained"])
async def test_a_map_the_routine_cannot_apply_is_refused(db_session, case):
    user, survivor, merged = await _group(db_session)
    other, theirs = await _group(db_session, 1)
    merges = {
        "another_users": {theirs.id: survivor.id},
        "missing": {uuid4(): survivor.id},
        "chained": {merged.id: survivor.id, survivor.id: merged.id},
    }[case]

    with pytest.raises(ValueError):
        await repoint_outfits(db_session, user.id, merges)


def test_a_caller_can_import_the_routine_first():
    completed = subprocess.run(
        [sys.executable, "-c", "from app.services.outfit_repoint import repoint_outfits"],
        env=migration_environment(),
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("empty", [{}, {"front": {}}], ids=["no_paths", "no_files"])
async def test_a_preview_with_files_beats_a_newer_one_without(db_session, empty):
    user, survivor, merged = await _group(db_session)
    await _add(
        db_session,
        OutfitPreview(
            outfit_id=survivor.id,
            user_id=user.id,
            created_at=EARLY,
            cache_key="drawn",
            paths={"front": "drawn.jpg"},
        ),
        OutfitPreview(
            outfit_id=merged.id, user_id=user.id, created_at=LATE, cache_key="empty", paths=empty
        ),
    )
    survivor_id = survivor.id

    await _repoint(db_session, user, survivor, merged)

    [preview] = await db_session.scalars(select(OutfitPreview))
    assert (preview.outfit_id, preview.cache_key) == (survivor_id, "drawn")
