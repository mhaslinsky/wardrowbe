"""merge_outfits: outfits that end up with the same main pieces become one."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import JSON, select, text

from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview
from app.models.trip import Trip
from app.models.user import User
from app.services import outfit_merge_service
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_notes import authored_note_lines
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today
from tests.outfit_migration_helpers import seed_user, write_file

pytestmark = pytest.mark.asyncio

EARLY = datetime(2026, 2, 1, 12, tzinfo=UTC)
DAY = date(2026, 3, 10)
# The shape external_outfit_service.create_suggestion stores.
AUTHORED = {
    "name": None,
    "style_notes": None,
    "season": None,
    "formality": None,
    "palette": None,
    "notes": "agent words",
}


@pytest_asyncio.fixture(autouse=True)
async def keys_required(db_session):
    """The cutover's rule (WAR-8): every outfit has a key, unique per person."""
    # The test database keeps rows from earlier tests, whose keys may be missing or repeated.
    await db_session.execute(text("UPDATE outfits SET identity_key = id::text"))
    await db_session.execute(text("ALTER TABLE outfits ALTER COLUMN identity_key SET NOT NULL"))
    # One commit with the index, so a failed setup leaves no constraint behind.
    await db_session.execute(
        text("CREATE UNIQUE INDEX uq_test_outfit_key ON outfits (user_id, identity_key)")
    )
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(text("DROP INDEX uq_test_outfit_key"))
    await db_session.execute(text("ALTER TABLE outfits ALTER COLUMN identity_key DROP NOT NULL"))
    await db_session.commit()


async def outfit(db, user, items, day=0, **fields):
    """One keyed outfit, the only shape an outfit has after the cutover."""
    row = Outfit(
        user_id=user.id,
        occasion="casual",
        source=fields.pop("source", OutfitSource.manual),
        identity_key=str(uuid4()),
        created_at=EARLY + timedelta(days=day),
        updated_at=EARLY + timedelta(days=day),
        items=[OutfitItem(item_id=item.id, position=place) for place, item in enumerate(items)],
        **fields,
    )
    db.add(row)
    await db.flush()
    return row.id


async def closet(db, user, *kinds):
    items = [
        ClothingItem(user_id=user.id, type=kind, image_path="x.jpg", status=ItemStatus.ready)
        for kind in kinds or ("shirt", "pants")
    ]
    db.add_all(items)
    await db.flush()
    return items


async def wear(db, user, outfit_id, items, day=DAY, **fields):
    row = OutfitWear(outfit_id=outfit_id, user_id=user.id, local_date=day, **fields)
    db.add(row)
    await db.flush()
    db.add_all(
        ItemHistory(item_id=item.id, outfit_id=outfit_id, outfit_wear_id=row.id, worn_at=day)
        for item in items
    )
    await db.flush()
    return row.id


async def suggestion(db, user, outfit_id, day=DAY):
    row = OutfitSuggestion(
        user_id=user.id,
        outfit_id=outfit_id,
        origin="on_demand",
        suggested_for=day,
        occasion="casual",
        proposed_items=[],
    )
    db.add(row)
    await db.flush()
    return row.id


async def rows(db, model, user):
    return list(
        await db.scalars(
            select(model).where(model.user_id == user.id).execution_options(populate_existing=True)
        )
    )


async def merge(db, user, survivor, *merged, root=None, key="final-key", reason="item_deleted"):
    report = await merge_outfits(
        db, user.id, [MergeGroup(survivor, merged, key, reason)], storage_root=root
    )
    db.expire_all()
    await db.refresh(user)
    return report


async def test_three_outfits_merge_and_keep_every_wear_photo_note_and_suggestion(
    db_session, tmp_path
):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    ids = [
        await outfit(db_session, user, items, day, notes=f"note {day}", saved_at=saved)
        for day, saved in enumerate((None, EARLY + timedelta(days=9), EARLY))
    ]
    wears, suggestions = [], []
    for day, outfit_id in enumerate(ids):
        wears.append(await wear(db_session, user, outfit_id, items, DAY + timedelta(days=day)))
        suggestions.append(await suggestion(db_session, user, outfit_id))
        db_session.add(
            OutfitPhoto(
                outfit_id=outfit_id,
                user_id=user.id,
                wear_id=wears[-1],
                paths={"image_path": f"{day}.jpg"},
            )
        )
    await db_session.flush()

    report = await merge(db_session, user, *ids, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert (kept.id, kept.identity_key, kept.saved_at) == (ids[0], "final-key", EARLY)
    assert kept.notes == "2026-02-01: note 0\n2026-02-02: note 1\n2026-02-03: note 2"
    for model, expected in ((OutfitWear, wears), (OutfitSuggestion, suggestions)):
        held = await rows(db_session, model, user)
        assert {row.id for row in held} == set(expected)
        assert {row.outfit_id for row in held} == {ids[0]}
    photos = await rows(db_session, OutfitPhoto, user)
    assert [photo.outfit_id for photo in photos] == [ids[0]] * 3
    mapped = await rows(db_session, OutfitIdMap, user)
    assert {(row.old_outfit_id, row.new_outfit_id, row.reason) for row in mapped} == {
        (merged, ids[0], "item_deleted") for merged in ids[1:]
    }
    assert [(lost.outfit_id, lost.merged) for lost in report.outfits] == [
        (merged, True) for merged in ids[1:]
    ]


async def test_an_existing_map_row_is_updated_and_keeps_its_payload(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    merged = await outfit(db_session, user, items, 1)
    db_session.add(
        OutfitIdMap(
            old_outfit_id=merged,
            new_outfit_id=merged,
            user_id=user.id,
            reason="single",
            merged_payload={"source_payload": AUTHORED},
        )
    )
    await db_session.flush()

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [row] = await rows(db_session, OutfitIdMap, user)
    assert (row.new_outfit_id, row.reason) == (survivor, "item_deleted")
    assert row.merged_payload == {"source_payload": AUTHORED}


@pytest.mark.parametrize("held", [False, True], ids=["only-the-loser", "survivor-holds-it"])
async def test_a_payload_the_survivor_does_not_hold_is_kept(db_session, tmp_path, held):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    payload = AUTHORED
    survivor = await outfit(db_session, user, items, source_payload=payload if held else None)
    merged = await outfit(
        db_session, user, items, 1, source=OutfitSource.external, source_payload=payload
    )

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [row] = await rows(db_session, OutfitIdMap, user)
    assert row.merged_payload == (None if held else {"source_payload": {"notes": "agent words"}})


async def test_a_cleared_newer_rating_does_not_beat_an_older_five(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, rating=None, rated_at=EARLY + timedelta(9))
    merged = await outfit(db_session, user, items, 1, rating=5, rated_at=EARLY)

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert (kept.rating, kept.rated_at) == (5, EARLY)


async def test_the_newest_rating_wins_and_the_other_is_reported(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, rating=2, rated_at=EARLY)
    merged = await outfit(db_session, user, items, 1, rating=4, rated_at=EARLY + timedelta(1))

    report = await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.rating == 4
    assert ("rating", 2) in [value for lost in report.outfits for value in lost.values]


@pytest.mark.parametrize(
    ("reason", "expected"), [("item_deleted", "Mine"), ("types_changed", "Newer")]
)
async def test_display_fields_are_picked_one_by_one(db_session, tmp_path, reason, expected):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, name="Mine")
    merged = await outfit(db_session, user, items, 1, name="Newer", season="winter")

    report = await merge(db_session, user, survivor, merged, root=tmp_path, reason=reason)

    [kept] = await rows(db_session, Outfit, user)
    assert (kept.name, kept.season) == (expected, "winter")
    lost = "Newer" if expected == "Mine" else "Mine"
    assert ("name", lost) in [value for entry in report.outfits for value in entry.values]


@pytest.mark.parametrize("usable", [False, True], ids=["no-files", "with-files"])
async def test_a_preview_choice_survives_only_with_a_usable_preview(db_session, tmp_path, usable):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    merged = await outfit(db_session, user, items, 1, card_image_choice="preview")
    db_session.add(OutfitPreview(outfit_id=merged, user_id=user.id, paths={"front": "preview.jpg"}))
    await db_session.flush()
    if usable:
        write_file(tmp_path, "preview.jpg")

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.card_image_choice == ("preview" if usable else "automatic")


async def test_two_same_day_wears_become_one_and_wear_counts_are_unchanged(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    for item in items:
        item.wear_count = 2
    survivor = await outfit(db_session, user, items)
    merged = await outfit(db_session, user, items, 1)
    first_suggestion = await suggestion(db_session, user, survivor)
    second_suggestion = await suggestion(db_session, user, merged)
    first = await wear(
        db_session,
        user,
        survivor,
        items,
        note="Morning",
        comfort_rating=2,
        suggestion_id=first_suggestion,
        created_at=EARLY,
    )
    second = await wear(
        db_session,
        user,
        merged,
        items,
        note="Evening",
        comfort_rating=5,
        worn_with_modifications=True,
        suggestion_id=second_suggestion,
        created_at=EARLY + timedelta(hours=1),
    )
    db_session.add(
        OutfitPhoto(outfit_id=merged, user_id=user.id, wear_id=second, paths={"image_path": "a"})
    )
    await db_session.flush()
    item_ids = [item.id for item in items]

    report = await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, OutfitWear, user)
    assert (kept.id, kept.note, kept.comfort_rating) == (first, "Morning\nEvening", 5)
    assert kept.worn_with_modifications is True
    assert kept.suggestion_id == second_suggestion
    history = list(
        await db_session.scalars(select(ItemHistory).where(ItemHistory.item_id.in_(item_ids)))
    )
    assert [row.outfit_wear_id for row in history] == [first] * 4
    [photo] = await rows(db_session, OutfitPhoto, user)
    assert photo.wear_id == first
    counts = await db_session.scalars(
        select(ClothingItem.wear_count).where(ClothingItem.user_id == user.id)
    )
    assert list(counts) == [2, 2]
    assert [link for lost in report.outfits for link in lost.suggestion_links] == [first_suggestion]


async def test_two_losers_with_ratings_from_one_family_member_keep_the_newest(db_session, tmp_path):
    user = await seed_user(db_session)
    relative = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    losers = [await outfit(db_session, user, items, day) for day in (1, 2)]
    for day, (outfit_id, rating) in enumerate(zip(losers, (5, 3), strict=True)):
        db_session.add(
            FamilyOutfitRating(
                outfit_id=outfit_id,
                user_id=relative.id,
                rating=rating,
                updated_at=EARLY + timedelta(days=day),
            )
        )
    await db_session.flush()
    relative_id = relative.id

    report = await merge(db_session, user, survivor, *losers, root=tmp_path)

    [kept] = list(
        await db_session.scalars(
            select(FamilyOutfitRating).where(FamilyOutfitRating.user_id == relative_id)
        )
    )
    assert (kept.outfit_id, kept.rating) == (survivor, 3)
    [lost] = [entry for entry in report.outfits if entry.family_ratings]
    assert (lost.outfit_id, lost.family_ratings) == (losers[0], [(relative_id, 5, None)])
    [gone] = report.removed["family_outfit_ratings"].values()
    assert (gone["row"]["user_id"], gone["row"]["rating"]) == (str(relative_id), 5)


@pytest.mark.parametrize("evidence", ["wear", "four", "none"])
async def test_never_suggest_is_dropped_when_the_result_has_a_wear_or_a_good_rating(
    db_session, tmp_path, evidence
):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    fields = {"rating": 4, "rated_at": EARLY} if evidence == "four" else {}
    merged = await outfit(db_session, user, items, 1, never_at=EARLY, **fields)
    if evidence == "wear":
        await wear(db_session, user, survivor, items)

    report = await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.never_at == (EARLY if evidence == "none" else None)
    assert [entry.never_mark for entry in report.outfits] == [evidence != "none"]


# Each case: what the surviving outfit held, what the merged one held, and the day of the mark
# that stays (None when it goes). Days count from EARLY.
NEVER_CASES = {
    "worn-then-never": ({"worn": 1, "never": 2}, {}, 2),
    "never-then-worn": ({"never": 1, "worn": 2}, {}, None),
    "never-then-rated-five": ({"rated": (5, 2)}, {"never": 1}, None),
    "rated-five-then-never": ({"rated": (5, 1)}, {"never": 2}, 2),
    "other-outfit-worn-before-the-mark": ({"worn": 1}, {"never": 2}, 2),
    "other-outfit-worn-after-the-mark": ({"worn": 3}, {"never": 2}, None),
    "one-of-two-wears-after-the-mark": ({"worn": 1}, {"never": 2, "worn": 3}, None),
    "two-marks": ({"never": 2, "worn": 1}, {"never": 3}, 3),
    "a-newer-low-rating-wins": ({"rated": (5, 1)}, {"rated": (3, 4), "never": 2}, 2),
}


@pytest.mark.parametrize(
    ("survivor_held", "merged_held", "kept_day"), NEVER_CASES.values(), ids=NEVER_CASES
)
async def test_never_suggest_stays_when_it_is_the_latest_decision(
    db_session, tmp_path, survivor_held, merged_held, kept_day
):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    ids = []
    for place, held in enumerate((survivor_held, merged_held)):
        fields = {}
        if "never" in held:
            fields["never_at"] = EARLY + timedelta(days=held["never"])
        if "rated" in held:
            rating, day = held["rated"]
            fields.update(rating=rating, rated_at=EARLY + timedelta(days=day))
        ids.append(await outfit(db_session, user, items, place, **fields))
        if "worn" in held:
            # Both wears share a local day, so the merge also collapses them.
            logged = EARLY + timedelta(days=held["worn"])
            await wear(db_session, user, ids[place], items, created_at=logged)

    report = await merge(db_session, user, *ids, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    expected = None if kept_day is None else EARLY + timedelta(days=kept_day)
    assert kept.never_at == expected
    marked = {
        outfit_id
        for outfit_id, held in zip(ids, (survivor_held, merged_held), strict=True)
        if "never" in held
    }
    lost = {entry.outfit_id for entry in report.outfits if entry.never_mark}
    assert lost == (marked if kept_day is None else set())


@pytest.mark.parametrize("kept", [True, False], ids=["never-stays", "never-goes"])
async def test_a_combined_never_outfit_offers_nothing_from_either_side(db_session, tmp_path, kept):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    today = get_user_today(user)
    survivor = await outfit(db_session, user, items)
    marked = await outfit(db_session, user, items, 1, never_at=EARLY + timedelta(days=2))
    logged = EARLY + timedelta(days=1 if kept else 3)
    await wear(db_session, user, survivor, items, created_at=logged)
    open_one = await suggestion(db_session, user, survivor, today)
    db_session.add(
        Trip(
            user_id=user.id,
            destination="Boston",
            start_date=today,
            end_date=today,
            occasions=["casual"],
            days=[
                {
                    "date": today.isoformat(),
                    "outfit_id": str(survivor),
                    "suggestion_id": str(open_one),
                }
            ],
            packing=[],
        )
    )
    await db_session.flush()

    await merge(db_session, user, survivor, marked, root=tmp_path)

    [row] = await rows(db_session, OutfitSuggestion, user)
    [trip] = await rows(db_session, Trip, user)
    assert row.status == ("skipped" if kept else "suggested")
    assert ("outfit_id" in trip.days[0]) is not kept


async def test_a_file_two_outfits_share_is_not_listed_for_removal(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, image_path="shared.jpg")
    merged = await outfit(
        db_session,
        user,
        items,
        1,
        image_path="only-merged.jpg",
        selfie_paths={"image_path": "shared.jpg", "thumbnail_path": "loser-thumb.jpg"},
    )
    db_session.add(OutfitPreview(outfit_id=survivor, user_id=user.id, paths={"front": "new.jpg"}))
    db_session.add(
        OutfitPreview(
            outfit_id=merged,
            user_id=user.id,
            paths={"front": "old.jpg"},
            created_at=EARLY - timedelta(days=9),
        )
    )
    await db_session.flush()

    report = await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.selfie_paths["thumbnail_path"] == "loser-thumb.jpg"
    # The merged row's image path is kept on its map row, so that file is still named.
    assert report.unused_paths == ["old.jpg"]


async def test_an_error_rolls_everything_back(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, notes="mine")
    merged = await outfit(db_session, user, items, 1, notes="theirs")
    await wear(db_session, user, survivor, items)
    await wear(db_session, user, merged, items)
    await db_session.commit()
    user_id = user.id

    with (
        patch.object(
            outfit_merge_service, "delete_merged_outfits", side_effect=RuntimeError("boom")
        ),
        pytest.raises(RuntimeError, match="boom"),
    ):
        await merge_outfits(
            db_session,
            user_id,
            [MergeGroup(survivor, (merged,), "final-key", "item_deleted")],
            storage_root=tmp_path,
        )
    await db_session.rollback()
    db_session.expire_all()

    held = await db_session.execute(
        select(Outfit.id, Outfit.notes).where(Outfit.user_id == user_id)
    )
    assert dict(held.all()) == {survivor: "mine", merged: "theirs"}
    owners = await db_session.scalars(
        select(OutfitWear.outfit_id).where(OutfitWear.user_id == user_id)
    )
    assert sorted(owners, key=str) == sorted([survivor, merged], key=str)
    await db_session.execute(User.__table__.delete().where(User.id == user_id))
    await db_session.commit()


@pytest.mark.parametrize(
    "case",
    ["another-owner", "missing", "twice-in-a-group", "two-groups", "key-taken", "key-twice"],
)
async def test_a_group_that_cannot_merge_is_refused_before_any_write(db_session, tmp_path, case):
    user = await seed_user(db_session)
    stranger = await seed_user(db_session)
    items = await closet(db_session, user)
    first, second, third, fourth = [
        await outfit(db_session, user, items, day, notes=str(day)) for day in range(4)
    ]
    theirs = await outfit(db_session, stranger, await closet(db_session, stranger))
    taken = await db_session.scalar(select(Outfit.identity_key).where(Outfit.id == fourth))
    good = MergeGroup(first, (second,), "final-key", "item_deleted")
    bad = {
        "another-owner": MergeGroup(third, (theirs,), "other", "item_deleted"),
        "missing": MergeGroup(third, (uuid4(),), "other", "item_deleted"),
        "twice-in-a-group": MergeGroup(third, (third,), "other", "item_deleted"),
        "two-groups": MergeGroup(third, (second,), "other", "item_deleted"),
        "key-taken": MergeGroup(third, (), taken, "item_deleted"),
        "key-twice": MergeGroup(third, (), "final-key", "item_deleted"),
    }[case]
    await db_session.flush()
    before = [(row.id, row.notes, row.identity_key) for row in await rows(db_session, Outfit, user)]

    with pytest.raises(ValueError):
        await merge_outfits(db_session, user.id, [good, bad], storage_root=tmp_path)

    after = [(row.id, row.notes, row.identity_key) for row in await rows(db_session, Outfit, user)]
    assert sorted(after, key=str) == sorted(before, key=str)


async def test_two_groups_can_swap_keys(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    first, second = [await outfit(db_session, user, items, day) for day in (0, 1)]
    keys = dict(
        (
            await db_session.execute(
                select(Outfit.id, Outfit.identity_key).where(Outfit.user_id == user.id)
            )
        ).all()
    )

    await merge_outfits(
        db_session,
        user.id,
        [
            MergeGroup(first, (), keys[second], "types_changed"),
            MergeGroup(second, (), keys[first], "types_changed"),
        ],
        storage_root=tmp_path,
    )
    db_session.expire_all()
    await db_session.refresh(user)

    held = {row.id: row.identity_key for row in await rows(db_session, Outfit, user)}
    assert held == {first: keys[second], second: keys[first]}


@pytest.mark.parametrize("twice", [False, True], ids=["one-outfit", "both-outfits"])
async def test_one_distinct_note_stays_exactly_as_written(db_session, tmp_path, twice):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    written = "Runs tight\n\nRuns tight\nroll the sleeves"
    survivor = await outfit(db_session, user, items, notes=written)
    merged = await outfit(db_session, user, items, 1, notes=written if twice else None)

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.notes == written


async def test_notes_are_in_age_order_whatever_order_the_caller_passes(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    ids = [await outfit(db_session, user, items, day, notes=f"note {day}") for day in range(3)]

    await merge(db_session, user, ids[2], ids[1], ids[0], root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.notes == "2026-02-01: note 0\n2026-02-02: note 1\n2026-02-03: note 2"


async def test_the_report_holds_every_removed_row_as_it_was(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    # A dated suggestion row, since a saved template ends the walk that finds loops.
    survivor = await outfit(db_session, user, items, source=OutfitSource.on_demand)
    merged = await outfit(db_session, user, items, 1)
    # A chain through a third outfit, which the merge closes into a loop.
    other = await outfit(
        db_session, user, items, 2, source=OutfitSource.on_demand, replaces_outfit_id=merged
    )
    await db_session.execute(
        Outfit.__table__.update().where(Outfit.id == survivor).values(replaces_outfit_id=other)
    )
    await db_session.execute(
        Outfit.__table__.update().where(Outfit.id == merged).values(occasion="office")
    )
    await wear(db_session, user, survivor, items, created_at=EARLY)
    second = await wear(
        db_session, user, merged, items, note="Gone", created_at=EARLY + timedelta(1)
    )
    db_session.add(OutfitPreview(outfit_id=survivor, user_id=user.id, paths={"front": "new.jpg"}))
    db_session.add(
        OutfitPreview(
            outfit_id=merged,
            user_id=user.id,
            paths={"front": "old.jpg"},
            created_at=EARLY - timedelta(days=9),
        )
    )
    await db_session.flush()

    report = await merge(db_session, user, survivor, merged, root=tmp_path)

    assert report.removed["outfits"][str(merged)]["row"]["occasion"] == "office"
    assert report.removed["outfit_wears"][str(second)]["row"]["note"] == "Gone"
    assert report.removed["outfit_previews"][str(merged)]["row"]["paths"] == {"front": "old.jpg"}
    assert len(report.removed["outfit_items"]) == len(items)
    assert report.cut_links
    assert ("occasion", "office") in [value for lost in report.outfits for value in lost.values]


async def test_a_removed_row_missing_from_the_report_stops_the_merge(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    merged = await outfit(db_session, user, items, 1)

    with (
        patch.object(outfit_merge_service, "removed", return_value={}),
        pytest.raises(RuntimeError, match=f"outfits/{merged}"),
    ):
        await merge(db_session, user, survivor, merged, root=tmp_path)


async def test_the_newest_unlinked_wear_does_not_lose_the_links(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    ids = [await outfit(db_session, user, items, day) for day in range(3)]
    links = [await suggestion(db_session, user, outfit_id) for outfit_id in ids[:2]]
    for day, (outfit_id, link) in enumerate(zip(ids, [*links, None], strict=True)):
        await wear(
            db_session,
            user,
            outfit_id,
            items,
            suggestion_id=link,
            created_at=EARLY + timedelta(hours=day),
        )

    report = await merge(db_session, user, *ids, root=tmp_path)

    [kept] = await rows(db_session, OutfitWear, user)
    assert kept.suggestion_id == links[1]
    assert [link for lost in report.outfits for link in lost.suggestion_links] == [links[0]]


@pytest.mark.parametrize("linked", [False, True], ids=["swap-only", "beside-a-suggestion"])
async def test_a_swap_only_wear_is_not_read_as_a_suggestion(db_session, tmp_path, linked):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    ids = [await outfit(db_session, user, items, day) for day in range(3)]
    worn, swapped, other = [await suggestion(db_session, user, outfit_id) for outfit_id in ids]
    await wear(
        db_session,
        user,
        ids[0],
        items,
        suggestion_id=worn if linked else None,
        created_at=EARLY,
    )
    for hour, (outfit_id, source) in enumerate(zip(ids[1:], (other, swapped), strict=True), 1):
        await wear(
            db_session,
            user,
            outfit_id,
            items,
            swapped_suggestion_id=source,
            created_at=EARLY + timedelta(hours=hour),
        )

    await merge(db_session, user, *ids, root=tmp_path)

    [kept] = await rows(db_session, OutfitWear, user)
    assert (kept.suggestion_id, kept.swapped_suggestion_id) == (worn if linked else None, swapped)


async def test_times_and_ratings_follow_the_last_edit(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    unchanged = await outfit(db_session, user, items)
    key = await db_session.scalar(select(Outfit.identity_key).where(Outfit.id == unchanged))
    survivor = await outfit(db_session, user, items, 1)
    merged = await outfit(db_session, user, items, 2)
    edited = EARLY + timedelta(days=30)
    await wear(
        db_session,
        user,
        survivor,
        items,
        comfort_rating=5,
        created_at=EARLY,
        updated_at=edited,
    )
    await wear(
        db_session,
        user,
        merged,
        items,
        comfort_rating=1,
        created_at=EARLY + timedelta(1),
        updated_at=EARLY + timedelta(1),
    )

    await merge_outfits(
        db_session,
        user.id,
        [
            MergeGroup(unchanged, (), key, "types_changed"),
            MergeGroup(survivor, (merged,), "final-key", "item_deleted"),
        ],
        storage_root=tmp_path,
    )
    db_session.expire_all()
    await db_session.refresh(user)

    stamped = {row.id: row.updated_at for row in await rows(db_session, Outfit, user)}
    assert stamped[unchanged] == EARLY
    assert stamped[survivor] > EARLY + timedelta(days=1)
    [kept] = await rows(db_session, OutfitWear, user)
    assert (kept.comfort_rating, kept.updated_at) == (5, edited)


async def test_an_empty_palette_is_stored_as_sql_null(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, palette=[])
    merged = await outfit(db_session, user, items, 1)

    await merge(db_session, user, survivor, merged, root=tmp_path)

    assert await db_session.scalar(select(Outfit.palette.is_(None)).where(Outfit.id == survivor))


async def test_a_payload_a_moved_suggestion_holds_is_not_kept_twice(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    merged = await outfit(
        db_session, user, items, 1, source=OutfitSource.external, source_payload=AUTHORED
    )
    link = await suggestion(db_session, user, merged)
    await db_session.execute(
        OutfitSuggestion.__table__.update()
        .where(OutfitSuggestion.id == link)
        .values(ai_raw_response=AUTHORED)
    )

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [row] = await rows(db_session, OutfitIdMap, user)
    assert row.merged_payload is None


async def test_a_repeat_import_holds_the_merged_rows_inspiration(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    merged = await outfit(db_session, user, items, 1)
    inspiration = {"title": "Look"}
    await db_session.execute(
        Outfit.__table__.update()
        .where(Outfit.id == merged)
        .values(ai_raw_response={"inspiration": inspiration})
    )
    # A second import of the same look has its own ID and points at the merged outfit.
    db_session.add(InspirationImport(user_id=user.id, outfit_id=merged, payload=inspiration))
    await db_session.flush()

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [row] = await rows(db_session, OutfitIdMap, user)
    assert row.merged_payload is None


async def test_a_stored_json_null_palette_becomes_sql_null_when_the_row_is_written(
    db_session, tmp_path
):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    merged = await outfit(db_session, user, items, 1, name="Taken")
    await db_session.execute(
        Outfit.__table__.update().where(Outfit.id == survivor).values(palette=JSON.NULL)
    )

    await merge(db_session, user, survivor, merged, root=tmp_path)

    assert await db_session.scalar(select(Outfit.palette.is_(None)).where(Outfit.id == survivor))


async def test_a_merged_agent_outfit_keeps_its_notes_marked_as_the_agents(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    inspiration = {"title": "Look"}
    merged = await outfit(
        db_session,
        user,
        items,
        1,
        source=OutfitSource.external,
        notes="Agent tip",
        source_payload={"inspiration": inspiration, **AUTHORED, "notes": "Agent tip"},
    )
    db_session.add(
        InspirationImport(id=merged, user_id=user.id, outfit_id=merged, payload=inspiration)
    )
    await db_session.flush()

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [row] = await rows(db_session, OutfitIdMap, user)
    assert row.merged_payload == {"source_payload": {"notes": "Agent tip"}}
    [kept] = await rows(db_session, Outfit, user)
    assert kept.notes == "Agent tip"
    authored = await authored_note_lines(db_session, user.id, [kept])
    assert authored[kept.id] == {"Agent tip"}


async def test_a_merged_legacy_inspiration_keeps_its_note_as_the_wearers(db_session, tmp_path):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items)
    inspiration = {"title": "Look"}
    merged = await outfit(
        db_session,
        user,
        items,
        1,
        source=OutfitSource.external,
        name="Inspiration",
        notes="Runs warm",
        ai_raw_response={"inspiration": inspiration},
    )
    db_session.add(
        InspirationImport(id=merged, user_id=user.id, outfit_id=merged, payload=inspiration)
    )
    await db_session.flush()

    await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert kept.notes == "Runs warm"
    authored = await authored_note_lines(db_session, user.id, [kept])
    assert authored[kept.id] == set()
    recent = await RecommendationService(db_session)._get_recent_outfit_notes(user)
    assert [note["comment"] for note in recent] == ["Runs warm"]


@pytest.mark.parametrize(("length", "counted"), [(900, 0), (1500, 1)], ids=["short", "long"])
async def test_a_joined_note_past_the_edit_forms_limit_is_counted_not_cut(
    db_session, tmp_path, length, counted
):
    user = await seed_user(db_session)
    items = await closet(db_session, user)
    survivor = await outfit(db_session, user, items, notes="a" * length)
    merged = await outfit(db_session, user, items, 1, notes="b" * length)

    report = await merge(db_session, user, survivor, merged, root=tmp_path)

    [kept] = await rows(db_session, Outfit, user)
    assert len(kept.notes) > 2 * length
    assert report.long_notes == counted


async def test_a_merge_after_a_delete_in_the_same_transaction_works(
    db_session, test_user, tmp_path
):
    items = await closet(db_session, test_user)
    survivor = await outfit(db_session, test_user, items)
    merged = await outfit(db_session, test_user, items[:1], day=1)
    emptied = await outfit(db_session, test_user, [], day=2)
    # A link into the merged outfit makes the re-point rewrite an outfit row.
    linked = await outfit(
        db_session, test_user, items, day=3, replaces_outfit_id=merged, source=OutfitSource.pairing
    )
    await db_session.commit()

    await db_session.delete(await db_session.get(Outfit, emptied))
    await merge(db_session, test_user, survivor, merged, root=tmp_path)
    await db_session.commit()

    kept = {row.id: row for row in await rows(db_session, Outfit, test_user)}
    assert set(kept) == {survivor, linked}
    assert kept[linked].replaces_outfit_id == survivor

    await merge(db_session, test_user, survivor, linked, root=tmp_path, key="next-key")
    assert [row.id for row in await rows(db_session, Outfit, test_user)] == [survivor]
