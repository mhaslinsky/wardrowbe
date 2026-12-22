"""Step 4.2b of the one-outfit data migration: wears, their item history and photos."""

import json
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, text

from app.models.item import ItemHistory
from app.models.outfit import OutfitSource, UserFeedback
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitPhoto, OutfitWear
from app.services.outfit_migration import STEPS, run_migration
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_user,
    table_contents,
)
from tests.test_outfit_migration_suggestions import DAY, LATER, NOW, Wardrobe

SELFIE = {"image_path": "u/previews/a.jpg", "medium_path": "u/previews/a_medium.jpg"}
OTHER_SELFIE = {"image_path": "u/previews/b.jpg", "medium_path": "u/previews/b_medium.jpg"}


async def _wardrobe(db_session) -> Wardrobe:
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    await wardrobe.row("template", source=OutfitSource.manual, scheduled_for=None)
    return wardrobe


async def _history(db_session, outfit, items, worn_at=DAY, **fields) -> list:
    rows = [
        ItemHistory(
            item_id=item.id, outfit_id=outfit.id if outfit else None, worn_at=worn_at, **fields
        )
        for item in items
    ]
    db_session.add_all(rows)
    await db_session.flush()
    return [row.id for row in rows]


async def _migrate(async_engine, db_session, *, apply=True) -> dict:
    await db_session.commit()
    report = await run_migration(async_engine, apply=apply, steps=STEPS[:3], now=NOW)
    db_session.expire_all()
    return report


async def _wears(db_session) -> dict:
    return {wear.id: wear for wear in await db_session.scalars(select(OutfitWear))}


async def _item_history(db_session) -> dict[str, dict]:
    rows = await db_session.scalars(text("SELECT to_jsonb(entry) FROM item_history AS entry"))
    return {row["id"]: row for row in rows}


def _ids(*rows) -> list[str]:
    return [str(row.id) for row in rows]


async def test_two_same_day_copies_become_one_wear_keeping_every_history_row(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    first = await wardrobe.copy("first", "template", DAY, pieces)
    second = await wardrobe.copy("second", "template", DAY, pieces)
    seeded = await _history(db_session, first, pieces) + await _history(db_session, second, pieces)
    first_id, member_ids = first.id, _ids(first, second)

    report = await _migrate(async_engine, db_session)

    [wear] = (await _wears(db_session)).values()
    assert (wear.id, wear.local_date) == (first_id, DAY)
    linked = await db_session.execute(select(ItemHistory.id, ItemHistory.outfit_wear_id))
    assert dict(linked.tuples().all()) == dict.fromkeys(seeded, first_id)
    [collapse] = report["wears"]["collapsed"]
    assert (collapse["wear_id"], collapse["member_ids"]) == (str(first_id), member_ids)


async def test_collapsed_copies_join_their_feedback(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    extra, other = str((await wardrobe.item()).id), str((await wardrobe.item()).id)
    stamp = datetime(2026, 2, 1, tzinfo=UTC)
    feedback = (
        {"comment": "Warm", "modification_notes": "Rolled", "comfort_rating": 2},
        {"comment": "Warm", "modification_notes": "Tucked", "comfort_rating": 4},
        {"comment": "Itchy", "style_rating": 3, "worn_with_modifications": True},
    )
    lists = ([extra], [extra, other], None)
    rows = []
    for age, (fields, instead) in enumerate(zip(feedback, lists, strict=True)):
        row = await wardrobe.copy(
            f"copy_{age}", "template", DAY, pieces, updated_at=CREATED + timedelta(days=30 + age)
        )
        for name, value in {**fields, "wore_instead_items": instead}.items():
            setattr(row.feedback, name, value)
        row.feedback.created_at = stamp + timedelta(hours=age)
        rows.append(row)
    first_id, created, updated = rows[0].id, rows[0].created_at, rows[2].updated_at

    await _migrate(async_engine, db_session)

    wear = (await _wears(db_session))[first_id]
    assert (wear.note, wear.modification_notes) == ("Warm\nItchy", "Rolled\nTucked")
    assert wear.wore_instead_item_ids == [extra, other]
    assert (wear.comfort_rating, wear.style_rating, wear.worn_with_modifications) == (4, 3, True)
    assert (wear.created_at, wear.updated_at) == (created, updated)


async def test_an_out_of_range_rating_is_dropped_before_the_newest_is_picked(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    values = {"first": (2, 3, 1), "second": (6, 0, 2), "third": (5, 4, 0)}
    copies = {}
    for name, (comfort, style, age) in values.items():
        row = await wardrobe.copy(name, "template", DAY, pieces)
        row.feedback.comfort_rating, row.feedback.style_rating = comfort, style
        row.feedback.created_at = CREATED + timedelta(days=age)
        copies[name] = row
    alone = await wardrobe.copy("alone", "template", LATER, pieces)
    alone.feedback.comfort_rating, alone.feedback.style_rating = 0, 6
    first_id, alone_id = copies["first"].id, alone.id

    report = await _migrate(async_engine, db_session)

    wears = await _wears(db_session)
    assert (wears[first_id].comfort_rating, wears[first_id].style_rating) == (2, 3)
    assert (wears[alone_id].comfort_rating, wears[alone_id].style_rating) == (None, None)
    dropped = [(entry["field"], entry["value"]) for entry in report["wears"]["rating_out_of_range"]]
    assert sorted(dropped) == [
        ("comfort_rating", 0),
        ("comfort_rating", 6),
        ("style_rating", 0),
        ("style_rating", 6),
    ]


async def test_a_collapse_joining_a_worn_suggestion_and_a_swap_links_both(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    swapped = await wardrobe.row("swapped", scheduled_for=DAY)
    chosen = await wardrobe.row(
        "chosen", pieces, scheduled_for=DAY, feedback=UserFeedback(worn_at=DAY)
    )
    await wardrobe.copy("instead", "swapped", DAY, pieces)
    chosen_id, swapped_id = chosen.id, swapped.id

    report = await _migrate(async_engine, db_session)

    wear = (await _wears(db_session))[chosen_id]
    assert (wear.suggestion_id, wear.swapped_suggestion_id) == (chosen_id, swapped_id)
    assert report["wears"]["dropped_links"] == []


async def test_each_wear_links_as_the_live_writer_does(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    await wardrobe.row("source", scheduled_for=DAY)
    only_swap = await wardrobe.copy("only_swap", "source", DAY)

    same = [await wardrobe.item()]
    await wardrobe.row("kept", same, scheduled_for=DAY)
    same_outfit = await wardrobe.copy("same_outfit", "kept", DAY, same)

    await wardrobe.row("other_day", scheduled_for=DAY)
    late = await wardrobe.copy("late", "other_day", LATER)

    await wardrobe.row("was_worn", scheduled_for=DAY, feedback=UserFeedback(worn_at=DAY))
    after_worn = await wardrobe.copy("after_worn", "was_worn", DAY)
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    wear_ids = only_swap.id, same_outfit.id, late.id, after_worn.id

    await _migrate(async_engine, db_session)

    wears = await _wears(db_session)
    links = [(wears[key].suggestion_id, wears[key].swapped_suggestion_id) for key in wear_ids]
    assert links == [(ids["source"], None), (ids["kept"], None), (None, None), (None, None)]


async def test_disagreeing_copies_keep_the_newest_links_and_report_the_rest(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    older = await wardrobe.row("older_source", scheduled_for=DAY)
    newer = await wardrobe.row("newer_source", scheduled_for=DAY)
    first = await wardrobe.copy("first", "older_source", DAY, pieces)
    await wardrobe.copy("second", "newer_source", DAY, pieces)
    # A copy with no link of its own does not disagree with the others.
    await wardrobe.copy("third", "template", DAY, pieces)
    first_id, older_id, newer_id = first.id, older.id, newer.id
    user_id = str(wardrobe.user.id)

    report = await _migrate(async_engine, db_session)

    wear = (await _wears(db_session))[first_id]
    assert (wear.suggestion_id, wear.swapped_suggestion_id) == (newer_id, None)
    [dropped] = report["wears"]["dropped_links"]
    assert (dropped["user_id"], dropped["wear_id"]) == (user_id, str(first_id))
    assert (dropped["suggestion_id"], dropped["member_ids"]) == (str(older_id), [str(first_id)])


async def test_different_outfits_worn_on_one_day_are_kept_and_reported(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    first = await wardrobe.copy("first", "template", DAY)
    second = await wardrobe.copy("second", "template", DAY)
    wear_ids = sorted(_ids(first, second))

    report = await _migrate(async_engine, db_session)

    assert sorted(map(str, await _wears(db_session))) == wear_ids
    [shared] = report["wears"]["several_outfits_one_day"]
    assert (shared["local_date"], shared["wear_ids"]) == ("2026-03-10", wear_ids)


async def test_history_changes_only_its_link_and_an_empty_occasion(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item(), await wardrobe.item()]
    first = await wardrobe.copy("first", "template", DAY, pieces, occasion="work")
    second = await wardrobe.copy("second", "template", DAY, pieces, occasion="party")
    bare = await wardrobe.copy("bare", "template", LATER)
    unworn = await wardrobe.row("unworn")
    # The same piece twice stays two rows.
    empty = await _history(db_session, first, [pieces[0], pieces[0]])
    own = await _history(db_session, second, [pieces[1]])
    named = await _history(db_session, second, [pieces[0]], occasion="date")
    moved = await _history(db_session, first, [pieces[1]], worn_at=date(2026, 3, 9))
    orphan = await _history(db_session, unworn, [pieces[0]])
    loose = await _history(db_session, None, [pieces[0]])
    wear_id, bare_id = first.id, bare.id
    await db_session.commit()
    before = await _item_history(db_session)
    laundry = await table_contents(async_engine)

    report = await _migrate(async_engine, db_session)

    expected = {key: dict(row) for key, row in before.items()}
    for history_ids, occasion in (
        (empty, "work"),
        (own, "party"),
        (named, "date"),
        (moved, "work"),
    ):
        for history_id in history_ids:
            expected[str(history_id)] |= {"outfit_wear_id": str(wear_id), "occasion": occasion}
    assert await _item_history(db_session) == expected
    after = await table_contents(async_engine)
    for table in ("clothing_items", "wash_history"):
        assert after[table] == laundry[table]
    findings = report["wears"]
    assert [entry["history_id"] for entry in findings["date_differs"]] == [str(moved[0])]
    assert [entry["history_id"] for entry in findings["history_without_wear"]] == [str(orphan[0])]
    assert [entry["wear_id"] for entry in findings["wears_without_history"]] == [str(bare_id)]
    assert report["counts"]["history_without_outfit"] == len(loose)


async def test_a_photo_of_a_worn_copy_lands_on_its_wear_on_the_survivor(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    survivor = await wardrobe.row("unworn", pieces, selfie_paths=OTHER_SELFIE)
    copy = await wardrobe.copy("copy", "template", DAY, pieces, selfie_paths=SELFIE)
    survivor_id, copy_id, copied, unworn = (
        survivor.id,
        copy.id,
        copy.created_at,
        survivor.created_at,
    )

    await _migrate(async_engine, db_session)

    photos = await db_session.scalars(select(OutfitPhoto).order_by(OutfitPhoto.created_at))
    assert [(row.outfit_id, row.wear_id, row.paths, row.created_at) for row in photos] == [
        (survivor_id, None, OTHER_SELFIE, unworn),
        (survivor_id, copy_id, SELFIE, copied),
    ]


async def test_shared_files_are_written_once_on_the_oldest_wear(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    unworn = await wardrobe.row("unworn", pieces, selfie_paths=SELFIE)
    later = await wardrobe.copy("later", "template", LATER, pieces, selfie_paths=SELFIE)
    early = await wardrobe.copy("early", "template", DAY, pieces, selfie_paths=SELFIE)
    taken = "2026-02-03T04:05:00+00:00"
    early.selfie_paths = {**SELFIE, "created_at": taken}
    early_id, user_id = early.id, str(wardrobe.user.id)
    holder_ids = _ids(unworn, later, early)

    report = await _migrate(async_engine, db_session)

    [photo] = await db_session.scalars(select(OutfitPhoto))
    assert (photo.wear_id, photo.paths) == (early_id, SELFIE)
    assert photo.created_at == datetime.fromisoformat(taken)
    [shared] = report["wears"]["photo_on_two_days"]
    assert shared["local_dates"] == ["2026-03-10", "2026-03-12"]
    assert (shared["user_id"], shared["wear_id"]) == (user_id, str(early_id))
    assert shared["member_ids"] == holder_ids


async def _merged_payloads(db_session) -> dict:
    rows = await db_session.execute(select(OutfitIdMap.old_outfit_id, OutfitIdMap.merged_payload))
    return dict(rows.tuples().all())


async def test_a_merged_external_row_keeps_its_authored_fields(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("ai", pieces)
    authored = {
        "name": "Sunday",
        "style_notes": "Loose",
        "season": "spring",
        "formality": "casual",
        "palette": ["blue"],
        "notes": "From a friend",
    }
    external = await wardrobe.row("external", pieces, source=OutfitSource.external)
    for field, value in authored.items():
        setattr(external, field, value)
    bare = await wardrobe.row("bare", pieces, source=OutfitSource.external)
    external_id, bare_id = external.id, bare.id

    await _migrate(async_engine, db_session)

    kept = await _merged_payloads(db_session)
    assert kept[external_id] == {"source_payload": authored}
    assert kept[bare_id] is None


async def test_only_what_no_other_row_holds_is_kept_from_a_merged_row(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("ai", pieces)
    held = await wardrobe.row(
        "dated", pieces, source=OutfitSource.external, ai_raw_response={"name": "Held"}
    )
    lost = await wardrobe.row(
        "undated",
        pieces,
        source=OutfitSource.external,
        scheduled_for=None,
        ai_raw_response={"name": "Lost"},
        image_path="only/here.jpg",
    )
    imported = await wardrobe.row(
        "imported", pieces, scheduled_for=None, ai_raw_response={"inspiration": {"from": "web"}}
    )
    malformed = await wardrobe.row(
        "malformed", pieces, scheduled_for=None, ai_raw_response={"inspiration": "text"}
    )
    ids = held.id, lost.id, imported.id, malformed.id
    malformed_image = f"inspiration/{wardrobe.user.id}/{malformed.id}.jpg"

    await _migrate(async_engine, db_session)

    kept = await _merged_payloads(db_session)
    assert [kept[key] for key in ids] == [
        None,
        {"source_payload": {"name": "Lost"}, "image_path": "only/here.jpg"},
        None,
        {"ai_raw_response": {"inspiration": "text"}, "image_path": malformed_image},
    ]


async def test_another_outfits_import_does_not_hide_a_merged_rows_own(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("ai", pieces)
    merged = await wardrobe.row(
        "merged",
        pieces,
        scheduled_for=None,
        ai_raw_response={"inspiration": {"from": "web"}},
        image_path="only/here.jpg",
    )
    stranger = await seed_user(db_session)
    for import_id, owner, payload, image_path in (
        (merged.id, wardrobe.user, {"from": "newer"}, "newer.jpg"),
        (uuid4(), stranger, {"from": "web"}, "only/here.jpg"),
    ):
        db_session.add(
            InspirationImport(
                id=import_id, user_id=owner.id, payload=payload, image_path=image_path
            )
        )
    merged_id = merged.id

    await _migrate(async_engine, db_session)

    assert (await _merged_payloads(db_session))[merged_id] == {
        "ai_raw_response": {"inspiration": {"from": "web"}},
        "image_path": "only/here.jpg",
    }


async def test_a_dry_run_reports_the_wears_and_changes_nothing(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    first = await wardrobe.copy("first", "template", DAY, pieces, selfie_paths=SELFIE)
    await wardrobe.copy("second", "template", DAY, pieces)
    await _history(db_session, first, pieces)
    await db_session.commit()
    before = await table_contents(async_engine)

    report = await _migrate(async_engine, db_session, apply=False)

    assert (report["counts"]["wears"], report["counts"]["photos"]) == (1, 1)
    assert len(report["wears"]["collapsed"]) == 1
    assert json.dumps(report)
    assert await table_contents(async_engine) == before
