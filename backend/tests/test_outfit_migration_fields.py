"""Step 4.3 of the one-outfit data migration: what is left on a group folds onto its survivor."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import and_, or_, select, text, update

from app.models.item import ItemStatus
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)
from app.models.outfit_record import InspirationImport, OutfitSuggestion, OutfitWear
from app.models.preview import OutfitPreview
from app.models.selfie_confirm import SelfieConfirm
from app.services.outfit_migration import STEPS, run_migration
from app.services.studio_service import StudioService
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_user,
    table_contents,
    write_file,
)
from tests.test_outfit_migration_suggestions import DAY, NOW, Wardrobe

MANUAL = {"source": OutfitSource.manual}
LOOK = {**MANUAL, "scheduled_for": DAY}
TEMPLATE = {**MANUAL, "scheduled_for": None}


async def _wardrobe(db_session) -> Wardrobe:
    return Wardrobe(db_session, await seed_user(db_session))


async def _migrate(async_engine, db_session, *, apply=True) -> dict:
    await db_session.commit()
    report = await run_migration(async_engine, apply=apply, steps=STEPS[:4], now=NOW)
    db_session.expire_all()
    return report


async def _outfits(db_session, *ids) -> list[Outfit]:
    return [await db_session.get(Outfit, one) for one in ids]


def _at(days: float) -> datetime:
    return CREATED + timedelta(days=days)


def _answer(rating=None, days=0, **fields) -> UserFeedback:
    return UserFeedback(rating=rating, created_at=_at(days), **fields)


async def _saved_outfit_ids(db_session) -> set:
    """What the Saved outfits list shows: saved, or an undated manual row."""
    undated_manual = and_(Outfit.source == OutfitSource.manual, Outfit.scheduled_for.is_(None))
    return set(
        await db_session.scalars(
            select(Outfit.id).where(or_(Outfit.saved_at.is_not(None), undated_manual))
        )
    )


async def test_a_worn_swap_copy_that_survives_its_group_is_not_saved(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    await wardrobe.row("source", scheduled_for=DAY)
    copy = await wardrobe.copy("swap", "source", DAY)
    copy_id = copy.id

    await _migrate(async_engine, db_session)

    [survivor] = await _outfits(db_session, copy_id)
    assert (survivor.saved_at, survivor.scheduled_for, survivor.source) == (
        None,
        None,
        OutfitSource.scheduled,
    )
    assert copy_id not in await _saved_outfit_ids(db_session)


async def test_only_rows_a_person_made_or_accepted_are_saved(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    worn = {"feedback": UserFeedback(worn_at=DAY)}
    responded = _at(40)
    await wardrobe.row("template", **TEMPLATE)
    await wardrobe.row("look_worn", **LOOK, status=OutfitStatus.accepted, **worn)
    await wardrobe.row("look_undone", **LOOK, status=OutfitStatus.skipped)
    await wardrobe.row("accepted", status=OutfitStatus.accepted, responded_at=responded)
    await wardrobe.row(
        "ai_worn", status=OutfitStatus.accepted, scheduled_for=DAY, feedback=_answer(worn_at=DAY)
    )
    await wardrobe.row("ai_unworn")
    await wardrobe.copy("copy", "template", DAY)
    await wardrobe.row(
        "undone_copy",
        **LOOK,
        status=OutfitStatus.skipped,
        cloned_from_outfit_id=wardrobe.rows["template"].id,
    )
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    made_at = {name: row.created_at for name, row in wardrobe.rows.items()}

    await _migrate(async_engine, db_session)

    saved = {name: (await db_session.get(Outfit, one)).saved_at for name, one in ids.items()}
    assert saved == {
        "template": made_at["template"],
        "look_worn": made_at["look_worn"],
        "look_undone": made_at["look_undone"],
        "accepted": responded,
        "ai_worn": None,
        "ai_unworn": None,
        "copy": None,
        "undone_copy": None,
    }
    assert await _saved_outfit_ids(db_session) == {
        ids[name] for name in ("template", "look_worn", "look_undone", "accepted")
    }


async def test_a_selfie_log_counts_as_hand_made_and_a_considering_preview_does_not(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    piece = await wardrobe.item(shelved="considering")
    preview = await wardrobe.row("preview", [piece], **TEMPLATE, source_item_id=piece.id)
    selfie = await wardrobe.row("selfie", **LOOK)
    db_session.add(
        SelfieConfirm(
            user_id=wardrobe.user.id,
            request_id=uuid4(),
            payload_hash="hash",
            worn_on=DAY,
            outfit_id=selfie.id,
        )
    )
    preview_id, selfie_id = preview.id, selfie.id

    report = await _migrate(async_engine, db_session)

    preview, selfie = await _outfits(db_session, preview_id, selfie_id)
    assert (preview.saved_at, preview.source) == (None, OutfitSource.scheduled)
    assert (selfie.saved_at is not None, selfie.source) == (True, OutfitSource.manual)
    doubtful = report["fields"]["hand_made_uncertain"]
    assert [(entry["outfit_id"], entry["reason"]) for entry in doubtful] == [
        (str(selfie_id), "selfie_log")
    ]


async def test_the_newest_valid_rating_wins_and_dates_from_its_feedback(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("survivor", pieces)
    await wardrobe.row("old", pieces, feedback=_answer(2, days=1))
    await wardrobe.row("new", pieces, feedback=_answer(5, days=3, comment="Nice"))
    await wardrobe.row("bad", pieces, feedback=_answer(9, days=4))
    survivor_id = wardrobe.rows["survivor"].id

    report = await _migrate(async_engine, db_session)

    [survivor] = await _outfits(db_session, survivor_id)
    assert (survivor.rating, survivor.rated_at) == (5, _at(3))
    answer = await db_session.scalar(
        select(UserFeedback).where(UserFeedback.outfit_id == survivor_id)
    )
    assert (answer.rating, answer.worn_at, answer.comment) == (5, None, None)
    [differ] = report["fields"]["ratings_differ"]
    assert [entry["value"] for entry in differ["candidates"]] == [5, 2]
    assert [entry["value"] for entry in report["fields"]["rating_out_of_range"]] == [9]


async def test_the_survivors_feedback_keeps_its_comment_and_loses_its_wear(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    answer = _answer(4, worn_at=DAY, actually_worn=True, comment="Warm")
    worn = await wardrobe.row("worn", scheduled_for=DAY, feedback=answer)
    unrated = await wardrobe.row("unrated")
    worn_id, unrated_id = worn.id, unrated.id

    await _migrate(async_engine, db_session)

    rows = {row.outfit_id: row for row in await db_session.scalars(select(UserFeedback))}
    assert unrated_id not in rows
    kept = rows[worn_id]
    assert (kept.rating, kept.worn_at, kept.actually_worn, kept.comment) == (4, None, None, "Warm")


async def test_a_hand_made_name_beats_newer_copies_and_suggestions(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("ai", pieces, name="AI name", season="winter", updated_at=_at(90))
    await wardrobe.row("template", pieces, **TEMPLATE, name="Renamed", updated_at=_at(10))
    await wardrobe.copy("copy", "template", DAY, pieces, name="Old name", formality="smart")
    survivor_id, copy_id = wardrobe.rows["ai"].id, wardrobe.rows["copy"].id
    await db_session.flush()
    # The trigger would replace the time set here.
    await db_session.execute(text("ALTER TABLE outfits DISABLE TRIGGER USER"))
    await db_session.execute(update(Outfit).where(Outfit.id == copy_id).values(updated_at=_at(50)))
    await db_session.execute(text("ALTER TABLE outfits ENABLE TRIGGER USER"))

    report = await _migrate(async_engine, db_session)

    [survivor] = await _outfits(db_session, survivor_id)
    assert (survivor.name, survivor.season, survivor.formality) == ("Renamed", "winter", "smart")
    assert (await db_session.get(Outfit, copy_id)).updated_at == _at(50)
    entries = report["fields"]["value_lost"]
    lost = [entry["value"] for entry in entries if entry["field"] == "name"]
    assert sorted(lost) == ["AI name", "Old name"]


async def test_automatic_blank_empty_and_fileless_previews_count_as_unset(
    async_engine, db_session, storage_root
):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    first = await wardrobe.row("first", pieces, name=" ", palette=[], updated_at=_at(1))
    await wardrobe.row(
        "photo", pieces, card_image_choice="photo", name="Kept", updated_at=_at(2), palette=None
    )
    await wardrobe.row("automatic", pieces, updated_at=_at(3))
    await wardrobe.row("fileless", pieces, card_image_choice="preview", updated_at=_at(4))
    alone = await wardrobe.row("alone", card_image_choice="preview")
    filed = await wardrobe.row("filed", card_image_choice="preview")
    write_file(Path(storage_root), "previews/filed.jpg")
    for row, paths in ((alone, {}), (filed, {"image_path": "previews/filed.jpg"})):
        db_session.add(OutfitPreview(outfit_id=row.id, user_id=wardrobe.user.id, paths=paths))
    ids = first.id, alone.id, filed.id

    await _migrate(async_engine, db_session)

    first, alone, filed = await _outfits(db_session, *ids)
    assert (first.card_image_choice, first.name) == ("photo", "Kept")
    assert (alone.card_image_choice, filed.card_image_choice) == ("automatic", "preview")
    stored = await db_session.scalar(
        text("SELECT palette IS NULL FROM outfits WHERE id = :id"), {"id": ids[0]}
    )
    assert stored is True


async def test_a_json_null_palette_is_unset_and_becomes_sql_null(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    survivor = await wardrobe.row("survivor", pieces)
    other = await wardrobe.row("other")
    survivor_id, other_id = survivor.id, other.id
    await db_session.execute(
        text("UPDATE outfits SET palette = 'null', weather_data = 'null' WHERE id = ANY(:ids)"),
        {"ids": [survivor_id, other_id]},
    )
    await wardrobe.row("coloured", pieces, palette=["blue"])

    await _migrate(async_engine, db_session)

    [survivor] = await _outfits(db_session, survivor_id)
    assert survivor.palette == ["blue"]
    empty = await db_session.scalar(
        text("SELECT palette IS NULL AND weather_data IS NULL FROM outfits WHERE id = :id"),
        {"id": other_id},
    )
    assert empty is True


async def test_notes_from_several_rows_join_once_with_local_dates(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    wardrobe.user.timezone = "America/New_York"
    pieces = [await wardrobe.item()]
    # Midnight UTC is still the evening before in New York.
    await wardrobe.row("survivor", pieces, day=20, notes="Mine")
    await wardrobe.row("older", pieces, day=10, notes="Older", feedback=_answer(days=30))
    await wardrobe.row("repeat", pieces, day=25, notes=" Mine ")
    await wardrobe.row("blank", pieces, day=26, notes="  ")
    said = await wardrobe.row(
        "said", pieces, **TEMPLATE, day=27, feedback=_answer(days=40, comment="Said")
    )
    # The model stamps the comment time itself, so set it afterwards.
    await db_session.execute(
        update(UserFeedback)
        .where(UserFeedback.outfit_id == said.id)
        .values(comment_updated_at=_at(50))
    )
    await wardrobe.row(
        "moved",
        pieces,
        day=28,
        scheduled_for=DAY,
        feedback=_answer(worn_at=DAY, comment="Moved to the wear"),
    )
    await wardrobe.row("single", day=1, notes=" As written ")
    await wardrobe.row(
        "comment_only", **TEMPLATE, day=2, feedback=_answer(comment="Only a comment")
    )
    ids = [wardrobe.rows[name].id for name in ("survivor", "single", "comment_only")]
    wardrobe.rows["survivor"].created_at = _at(5)

    await _migrate(async_engine, db_session)

    survivor, single, commented = await _outfits(db_session, *ids)
    assert survivor.notes == "2026-01-05: Mine\n2026-01-10: Older\n2026-02-19: Said"
    assert (single.notes, commented.notes) == (" As written ", "Only a comment")


async def test_long_joined_notes_are_kept_whole_and_reported(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    survivor = await wardrobe.row("survivor", pieces, notes="a" * 1500)
    await wardrobe.row("other", pieces, notes="b" * 1500)
    survivor_id = survivor.id

    report = await _migrate(async_engine, db_session)

    [survivor] = await _outfits(db_session, survivor_id)
    [entry] = report["fields"]["long_notes"]
    assert entry["length"] == len(survivor.notes) > 3000


async def test_a_rejected_outfit_gets_no_never_mark_and_can_be_worn(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item(status=ItemStatus.ready)]
    rejected = await wardrobe.row(
        "rejected", pieces, status=OutfitStatus.rejected, scheduled_for=DAY
    )
    rejected_id, user = rejected.id, wardrobe.user

    await _migrate(async_engine, db_session)

    [rejected] = await _outfits(db_session, rejected_id)
    assert (rejected.never_at, rejected.status) == (None, OutfitStatus.pending)
    await db_session.refresh(user)
    await StudioService(db_session).wear_today(user, rejected_id, DAY)
    assert await db_session.scalar(
        select(OutfitWear.local_date).where(OutfitWear.outfit_id == rejected_id)
    )


async def test_family_ratings_keep_the_newest_per_person(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    survivor = await wardrobe.row("survivor", pieces)
    newer = await wardrobe.row("newer", pieces)
    relative, other = await seed_user(db_session), await seed_user(db_session)
    for outfit, person, rating, days in (
        (survivor, relative, 1, 1),
        (newer, relative, 5, 2),
        (newer, other, 3, 1),
    ):
        db_session.add(
            FamilyOutfitRating(
                outfit_id=outfit.id,
                user_id=person.id,
                rating=rating,
                comment=f"said {rating}",
                created_at=_at(0),
                updated_at=_at(days),
            )
        )
    survivor_id, relative_id, other_id = survivor.id, relative.id, other.id

    report = await _migrate(async_engine, db_session)

    rows = await db_session.scalars(select(FamilyOutfitRating))
    assert {(row.outfit_id, row.user_id, row.rating, row.updated_at) for row in rows} == {
        (survivor_id, relative_id, 5, _at(2)),
        (survivor_id, other_id, 3, _at(1)),
    }
    [dropped] = report["fields"]["family_rating_dropped"]
    assert (dropped["rating"], dropped["comment"]) == (1, "said 1")


async def test_an_external_payload_keeps_its_own_values(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    external = await wardrobe.row(
        "external", pieces, source=OutfitSource.external, name="Theirs", notes="From them"
    )
    await wardrobe.row("template", pieces, **TEMPLATE, name="Mine", notes="Mine")
    kept = await wardrobe.row("stored", source=OutfitSource.external, source_payload={"a": 1})
    external_id, kept_id = external.id, kept.id

    await _migrate(async_engine, db_session)

    external, kept = await _outfits(db_session, external_id, kept_id)
    assert external.name == "Mine"
    assert external.source_payload == {
        "name": "Theirs",
        "style_notes": None,
        "season": None,
        "formality": None,
        "palette": None,
        "notes": "From them",
    }
    assert kept.source_payload == {"a": 1}


async def test_inspirations_keep_their_payload_and_are_saved(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    inspired = {"source": OutfitSource.external, "scheduled_for": None}
    own = await wardrobe.row("own", **inspired, ai_raw_response={"inspiration": {"n": 1}})
    older = await wardrobe.row("older", pieces)
    await wardrobe.row("merged", pieces, **inspired, ai_raw_response={"inspiration": {"n": 2}})
    own_id, older_id = own.id, older.id

    await _migrate(async_engine, db_session)

    own, older = await _outfits(db_session, own_id, older_id)
    assert own.source_payload == {"inspiration": {"n": 1}, "created_by": "inspiration"}
    assert older.source_payload == {"inspiration": {"n": 2}}
    imported = dict(
        (
            await db_session.execute(
                select(InspirationImport.outfit_id, InspirationImport.created_at)
            )
        )
        .tuples()
        .all()
    )
    assert (own.saved_at, older.saved_at) == (imported[own_id], imported[older_id])


async def test_survivors_lose_their_dated_columns_and_unhomed_values_are_reported(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    stamps = dict.fromkeys(("sent_at", "viewed_at", "responded_at"), _at(3))
    suggested = await wardrobe.row(
        "suggested", weather_data={"t": 1}, reasoning="Because", **stamps, updated_at=_at(7)
    )
    await wardrobe.row("template", **TEMPLATE, reasoning="Nowhere to go")
    ids = suggested.id, wardrobe.rows["template"].id

    report = await _migrate(async_engine, db_session)

    suggested, template = await _outfits(db_session, *ids)
    for name in ("scheduled_for", "weather_data", "reasoning", *stamps):
        assert getattr(suggested, name) is None
    assert (suggested.updated_at, template.reasoning) == (_at(7), None)
    assert await db_session.scalar(select(OutfitSuggestion.reasoning)) == "Because"
    homeless = report["fields"]["value_without_home"]
    assert [(entry["outfit_id"], entry["field"]) for entry in homeless] == [
        (str(ids[1]), "reasoning")
    ]


@pytest.mark.parametrize("column", ["rating", "rated_at", "never_at", "saved_at"])
async def test_a_row_already_holding_a_new_column_fails_the_run(async_engine, db_session, column):
    wardrobe = await _wardrobe(db_session)
    value = 3 if column == "rating" else datetime(2026, 1, 1, tzinfo=UTC)
    await wardrobe.row("filled", **{column: value})

    with pytest.raises(RuntimeError, match="already hold"):
        await _migrate(async_engine, db_session)


async def test_a_dry_run_reports_the_fields_and_changes_nothing(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("survivor", pieces, notes="One", feedback=_answer(2))
    await wardrobe.row("template", pieces, **TEMPLATE, notes="Two", feedback=_answer(4, days=1))
    await db_session.commit()
    before = await table_contents(async_engine)

    report = await _migrate(async_engine, db_session, apply=False)

    assert (report["counts"]["rated"], report["counts"]["saved"]) == (1, 1)
    assert json.dumps(report)
    assert await table_contents(async_engine) == before


async def test_an_undated_considering_preview_is_not_saved(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    shelved = await wardrobe.item(shelved="considering")
    bought = await wardrobe.item(shelved="bought", answered=_at(365))
    await wardrobe.row("on_shelf", [shelved], **TEMPLATE, source_item_id=shelved.id)
    await wardrobe.row("bought_later", [bought], **TEMPLATE, source_item_id=bought.id)
    await wardrobe.row("template", **TEMPLATE)
    ids = {name: row.id for name, row in wardrobe.rows.items()}

    await _migrate(async_engine, db_session)

    assert await _saved_outfit_ids(db_session) == {ids["template"]}
    on_shelf, bought_later, template = await _outfits(db_session, *ids.values())
    assert (on_shelf.saved_at, bought_later.saved_at) == (None, None)
    assert template.saved_at is not None


async def test_a_preview_choice_whose_files_are_missing_is_unset(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    row = await wardrobe.row("gone", card_image_choice="preview")
    db_session.add(
        OutfitPreview(
            outfit_id=row.id, user_id=wardrobe.user.id, paths={"image_path": "previews/gone.jpg"}
        )
    )
    row_id = row.id

    await _migrate(async_engine, db_session)

    [gone] = await _outfits(db_session, row_id)
    assert gone.card_image_choice == "automatic"


@pytest.mark.parametrize("original_deleted", [False, True])
async def test_a_lookbook_copy_of_a_considering_suggestion_is_saved(
    async_engine, db_session, original_deleted
):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item(shelved="considering")]
    link = {}
    if not original_deleted:
        original = await wardrobe.row("original", pieces, source=OutfitSource.on_demand)
        link = {"cloned_from_outfit_id": original.id}
    copy = await wardrobe.row("copy", pieces, **TEMPLATE, **link, name="Kept")
    survivor_id = wardrobe.rows.get("original", copy).id
    copy_id, made_at = copy.id, copy.created_at

    report = await _migrate(async_engine, db_session)

    [survivor] = await _outfits(db_session, survivor_id)
    assert (survivor.saved_at, survivor.name) == (made_at, "Kept")
    assert (await db_session.get(Outfit, copy_id)).source == OutfitSource.manual
    assert survivor_id in await _saved_outfit_ids(db_session)
    doubtful = report["fields"]["hand_made_uncertain"]
    expected = [(str(copy_id), "shelf_piece")] if original_deleted else []
    assert [(entry["outfit_id"], entry["reason"]) for entry in doubtful] == expected


async def test_a_merged_rows_unhomed_reasoning_and_weather_are_reported(async_engine, db_session):
    wardrobe = await _wardrobe(db_session)
    pieces = [await wardrobe.item()]
    await wardrobe.row("survivor", pieces, reasoning="Kept")
    merged = await wardrobe.row(
        "merged", pieces, **TEMPLATE, reasoning="Lost", weather_data={"t": 1}
    )
    await wardrobe.row("repeat", pieces, **TEMPLATE, reasoning="Kept")
    merged_id = merged.id

    report = await _migrate(async_engine, db_session)

    homeless = report["fields"]["value_without_home"]
    assert sorted((entry["outfit_id"], entry["field"]) for entry in homeless) == [
        (str(merged_id), "reasoning"),
        (str(merged_id), "weather_data"),
    ]


async def test_a_named_copy_of_a_preview_stays_saved_after_its_original_is_deleted(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    piece = await wardrobe.item(shelved="considering")
    copy = await wardrobe.row("copy", [piece], **TEMPLATE, source_item_id=piece.id, name="Kept")
    copy_id, made_at = copy.id, copy.created_at

    report = await _migrate(async_engine, db_session)

    [copy] = await _outfits(db_session, copy_id)
    assert (copy.saved_at, copy.source) == (made_at, OutfitSource.manual)
    doubtful = report["fields"]["hand_made_uncertain"]
    assert [(entry["outfit_id"], entry["reason"]) for entry in doubtful] == [
        (str(copy_id), "shelf_piece")
    ]


async def test_a_worn_suggestion_of_a_later_bought_piece_reports_what_it_loses(
    async_engine, db_session
):
    wardrobe = await _wardrobe(db_session)
    bought = await wardrobe.item(shelved="bought", answered=_at(365))
    worn = await wardrobe.row(
        "worn",
        [bought],
        source=OutfitSource.on_demand,
        status=OutfitStatus.accepted,
        scheduled_for=DAY,
        reasoning="Lost",
        weather_data={"t": 1},
        feedback=UserFeedback(worn_at=DAY),
    )
    worn_id = worn.id

    report = await _migrate(async_engine, db_session)

    homeless = report["fields"]["value_without_home"]
    assert sorted((entry["outfit_id"], entry["field"]) for entry in homeless) == [
        (str(worn_id), "reasoning"),
        (str(worn_id), "weather_data"),
    ]
