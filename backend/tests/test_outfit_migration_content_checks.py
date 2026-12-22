"""Step 4.5b of the one-outfit data migration: no text, photo, file or value goes missing."""

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, insert, update

from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview, PreviewFeedback
from app.services.inspiration_service import inspiration_image_path
from app.services.outfit_migration import STEPS, Step, run_migration
from app.services.outfit_migration.check_content import DATE_PREFIX, whole_entries
from app.services.outfit_migration.check_losses import _is_set
from app.services.outfit_migration.check_state import Phase
from app.services.outfit_migration.checks import (
    CONTENT_CHECKS,
    STRUCTURE_CHECKS,
    MigrationCheckError,
)
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_user,
    step,
    table_contents,
    write_file,
)
from tests.test_outfit_migration_checks import _crossing_groups, _delete_merged
from tests.test_outfit_migration_suggestions import DAY, NOW, Wardrobe

TO_4_5B = STEPS[:7]
NOTE = "Too tight\n\nWith the brown belt"
COMMENT = "Scratchy\nat the collar"
AFTER_DELETE = Step(
    "later",
    "check again",
    phase=Phase.after_delete,
    checks={**STRUCTURE_CHECKS, **CONTENT_CHECKS},
)


async def _seed(db_session, root: Path, *, inspiration_file=True) -> dict:
    """Merged rows that disagree on every value, with each kind of file on disk."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    user_id, relative = wardrobe.user.id, await seed_user(db_session)
    shirt, coat = await wardrobe.item(), await wardrobe.item()
    selfie = {"full": f"{user_id}/worn.jpg", "medium": f"{user_id}/worn_medium.jpg"}
    preview = {name: f"{user_id}/preview_{name}.jpg" for name in ("survivor", "merged")}
    for path in (*selfie.values(), *preview.values(), f"{user_id}/merged.jpg"):
        write_file(root, path)

    template = await wardrobe.row(
        "template", [await wardrobe.item()], source=OutfitSource.manual, scheduled_for=None
    )
    await wardrobe.row(
        "survivor",
        [shirt],
        notes=NOTE,
        name="Office",
        feedback=UserFeedback(rating=5, created_at=CREATED),
    )
    await wardrobe.row(
        "merged",
        [shirt],
        notes="Keep",
        name="Friday",
        image_path=f"{user_id}/merged.jpg",
        feedback=UserFeedback(rating=2, comment=COMMENT, created_at=CREATED.replace(month=2)),
    )
    await wardrobe.row(
        "worn",
        [shirt],
        source=OutfitSource.manual,
        status=OutfitStatus.accepted,
        scheduled_for=DAY,
        replaces_outfit_id=template.id,
        selfie_paths={**selfie, "created_at": CREATED.isoformat()},
        feedback=UserFeedback(
            worn_at=DAY,
            comment="Warm enough",
            modification_notes="Rolled the sleeves",
            comfort_rating=4,
            style_rating=3,
            worn_with_modifications=True,
            wore_instead_items=[str(coat.id)],
        ),
    )
    inspired = uuid4()
    inspiration_path = inspiration_image_path(user_id, inspired)
    if inspiration_file:
        write_file(root, inspiration_path)
    await wardrobe.row(
        "inspired",
        id=inspired,
        source=OutfitSource.external,
        scheduled_for=None,
        ai_raw_response={"inspiration": {"vibe": "quiet"}},
    )
    # Edited last, so this row's name and season win and the twin's are only kept aside.
    await wardrobe.row(
        "external",
        [coat],
        source=OutfitSource.external,
        name="Gallery",
        season="summer",
        updated_at=CREATED.replace(year=2027),
    )
    await wardrobe.row(
        "external_twin", [coat], source=OutfitSource.external, name="Twin", season="winter"
    )
    await wardrobe.row(
        "undone", source=OutfitSource.manual, status=OutfitStatus.skipped, scheduled_for=DAY
    )

    records = []
    for name, age in (("survivor", 1), ("merged", 2)):
        outfit_id = wardrobe.rows[name].id
        written = CREATED.replace(month=age)
        records += [
            FamilyOutfitRating(
                outfit_id=outfit_id, user_id=relative.id, rating=age, updated_at=written
            ),
            OutfitPreview(
                outfit_id=outfit_id,
                user_id=user_id,
                paths={"front": preview[name]},
                created_at=written,
            ),
            PreviewFeedback(
                user_id=user_id,
                outfit_id=outfit_id,
                kind="comment",
                note=name,
                preview_created_at=CREATED,
                created_at=written,
            ),
        ]
    db_session.add_all(records)
    await db_session.commit()

    ids = {name: row.id for name, row in wardrobe.rows.items()}
    return ids | {
        "user": user_id,
        "selfie": selfie["full"],
        "inspiration": inspiration_path,
        "dropped_preview": preview["survivor"],
    }


async def test_a_clean_run_passes_both_phases(async_engine, db_session, storage_root):
    await _seed(db_session, Path(storage_root))

    report = await run_migration(
        async_engine,
        apply=True,
        steps=(*TO_4_5B, step(_delete_merged), AFTER_DELETE),
        storage_root=Path(storage_root),
        now=NOW,
    )

    assert all(report["invariant_rows"]["4.5b"].values())
    assert set(report["invariant_rows"]["later"]) == {*STRUCTURE_CHECKS, *CONTENT_CHECKS}


async def test_a_file_already_missing_is_not_blamed_on_the_run(
    async_engine, db_session, storage_root
):
    await _seed(db_session, Path(storage_root), inspiration_file=False)

    await run_migration(
        async_engine, apply=True, steps=TO_4_5B, storage_root=Path(storage_root), now=NOW
    )


async def _fail(async_engine, root: Path, extra=None) -> MigrationCheckError:
    """Run with one step that breaks something, and prove nothing was kept."""
    before = await table_contents(async_engine)
    broken = (step(extra),) if extra else ()
    steps = (*STEPS[:5], *broken, *STEPS[5:7])

    with pytest.raises(MigrationCheckError) as failure:
        await run_migration(async_engine, apply=True, steps=steps, storage_root=root, now=NOW)

    assert await table_contents(async_engine) == before
    return failure.value


def _set(model, column, name, **values):
    async def run(context, ids):
        await context.session.execute(
            update(model.__table__).where(getattr(model, column) == ids[name]).values(**values)
        )

    return run


def _remove(model, column, name):
    async def run(context, ids):
        await context.session.execute(
            delete(model.__table__).where(getattr(model, column) == ids[name])
        )

    return run


def _forget(select_entries):
    async def run(context, _ids):
        select_entries(context).clear()

    return run


async def _extra_photo(context, ids):
    await context.session.execute(
        insert(OutfitPhoto.__table__).values(
            id=uuid4(),
            outfit_id=ids["survivor"],
            user_id=ids["user"],
            paths={"full": ids["selfie"]},
        )
    )


async def _lose_selfie_file(context, ids):
    (context.storage_root / ids["selfie"]).unlink()


async def _lose_dropped_preview_file(context, ids):
    # Step 4.4 dropped the older preview, so only the snapshot still names this file.
    (context.storage_root / ids["dropped_preview"]).unlink()


BREAKS = {
    "lost_wore_instead": (
        "values",
        "outfit_wears/{worn}",
        _set(OutfitWear, "id", "worn", wore_instead_item_ids=None),
    ),
    "lost_worn_with_modifications": (
        "values",
        "outfit_wears/{worn}",
        _set(OutfitWear, "id", "worn", worn_with_modifications=False),
    ),
    "photo_off_its_wear": (
        "photos",
        "outfit_photos/",
        _set(OutfitPhoto, "outfit_id", "survivor", wear_id=None),
    ),
    "lost_image_path": (
        "values",
        "outfits/{merged}",
        _set(OutfitIdMap, "old_outfit_id", "merged", merged_payload=None),
    ),
    "lost_note": ("text", "outfits/{survivor}", _set(Outfit, "id", "survivor", notes=None)),
    "note_only_inside_another": (
        "text",
        "outfits/{survivor}",
        _set(Outfit, "id", "survivor", notes=f"2026-01-01: Not {NOTE}"),
    ),
    "lost_wear_comment": ("text", "outfits/{worn}", _set(OutfitWear, "id", "worn", note="Warm")),
    "lost_modification_note": (
        "text",
        "outfits/{worn}",
        _set(OutfitWear, "id", "worn", modification_notes=None),
    ),
    "lost_unworn_comment": (
        "text",
        "outfits/{merged}",
        _set(OutfitSuggestion, "id", "merged", dismiss_comment="Scratchy"),
    ),
    "lost_photo": ("photos", "outfits/{worn}", _remove(OutfitPhoto, "outfit_id", "survivor")),
    "extra_photo": ("photos", "outfit_photos/", _extra_photo),
    "missing_selfie_file": ("files", "outfits/{worn}", _lose_selfie_file),
    "missing_file_no_row_names": (
        "files",
        "outfit_previews/{survivor}",
        _lose_dropped_preview_file,
    ),
    "path_to_no_file": (
        "files",
        "outfits/{survivor}",
        _set(Outfit, "id", "survivor", image_path="nowhere.jpg"),
    ),
    "rating_from_no_row": (
        "values",
        "outfits/{survivor}",
        _set(Outfit, "id", "survivor", rating=3),
    ),
    "rating_without_its_time": (
        "values",
        "outfits/{survivor}",
        _set(Outfit, "id", "survivor", rated_at=NOW),
    ),
    "comfort_from_no_member": (
        "values",
        "outfit_wears/{worn}",
        _set(OutfitWear, "id", "worn", comfort_rating=1),
    ),
    "never_set": ("values", "outfits/{survivor}", _set(Outfit, "id", "survivor", never_at=NOW)),
    "import_payload_changed": (
        "values",
        "inspiration_imports/{inspired}",
        _set(InspirationImport, "id", "inspired", payload={}),
    ),
    "import_gone": (
        "values",
        "inspiration_imports/{inspired}",
        _remove(InspirationImport, "id", "inspired"),
    ),
    "merged_external_dropped": (
        "values",
        "outfits/{external_twin}",
        _set(OutfitIdMap, "old_outfit_id", "external_twin", merged_payload=None),
    ),
    "unreported_rating": (
        "reported_losses",
        "user_feedback/",
        _forget(lambda context: context.field_findings["ratings_differ"]),
    ),
    "unreported_display_value": (
        "reported_losses",
        "outfits/{survivor}",
        _forget(lambda context: context.field_findings["value_lost"]),
    ),
    "unreported_family_rating": (
        "reported_losses",
        "family_outfit_ratings/",
        _forget(lambda context: context.field_findings["family_rating_dropped"]),
    ),
    "unreported_preview": (
        "reported_losses",
        "outfit_previews/{survivor}",
        _forget(lambda context: context.dropped_rows),
    ),
    "unreported_preview_comment": (
        "reported_losses",
        "preview_feedback/",
        _forget(lambda context: context.dropped_rows),
    ),
    "unreported_missing_suggestion": (
        "reported_losses",
        "outfits/{undone}",
        _forget(lambda context: context.flags["undone"]),
    ),
}


@pytest.mark.parametrize("case", BREAKS)
async def test_a_broken_result_fails_the_check_and_names_the_row(
    async_engine, db_session, storage_root, case
):
    check, row, breaks = BREAKS[case]
    ids = await _seed(db_session, Path(storage_root))

    async def extra(context):
        # The migration's own steps have already run, so the break is the only fault.
        await breaks(context, ids)

    failure = await _fail(async_engine, Path(storage_root), extra)

    expected = row.format(**ids)
    assert any(one.startswith(expected) for one in failure.failures[check]), failure.failures
    assert "brown belt" not in str(failure)
    assert ".jpg" not in str(failure)


async def test_a_cut_link_the_report_leaves_out_fails(async_engine, db_session, storage_root):
    ids = await _crossing_groups(db_session)

    async def extra(context):
        context.cut_links.clear()

    failure = await _fail(async_engine, Path(storage_root), extra)

    assert failure.failures == {"reported_losses": [f"outfits/{ids['second']}"]}


async def test_a_reported_cut_link_passes(async_engine, db_session, storage_root):
    await _crossing_groups(db_session)

    report = await run_migration(
        async_engine, apply=True, steps=TO_4_5B, storage_root=Path(storage_root), now=NOW
    )

    assert len(report["repoint"]["cut_links"]) == 1


async def test_a_modification_note_on_an_unworn_outfit_fails(
    async_engine, db_session, storage_root
):
    ids = await _seed(db_session, Path(storage_root))
    await db_session.execute(
        insert(UserFeedback).values(outfit_id=ids["external"], modification_notes="Swap the shoes")
    )
    await db_session.commit()

    failure = await _fail(async_engine, Path(storage_root))

    assert failure.failures == {"text": [f"outfits/{ids['external']}"]}


async def test_a_storage_root_holding_none_of_the_files_fails(
    async_engine, db_session, storage_root, tmp_path
):
    ids = await _seed(db_session, Path(storage_root))

    failure = await _fail(async_engine, tmp_path)

    assert f"outfits/{ids['worn']}" in failure.failures["files"]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("a\nb", {"a\nb"}),
        ("a\nb\nc", {"a\nb", "c"}),
        ("xa\nb", set()),
        ("a\nbx", set()),
    ],
)
def test_an_entry_counts_only_as_a_whole(text, found):
    assert whole_entries(text, {"a\nb", "c"}) == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("2026-01-01: a\nb\n2026-01-02: c", {"a\nb", "c"}),
        ("2026-01-01: not c", set()),
        ("c", set()),
    ],
)
def test_a_dated_entry_starts_after_its_date(text, found):
    assert whole_entries(text, {"a\nb", "c"}, DATE_PREFIX) == found


@pytest.mark.parametrize("style", ["old", "new"])
async def test_an_inspiration_merged_into_a_named_outfit_passes(
    async_engine, db_session, storage_root, style
):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    user_id, shirt, inspired = wardrobe.user.id, await wardrobe.item(), uuid4()
    path = inspiration_image_path(user_id, inspired)
    write_file(Path(storage_root), path)
    await wardrobe.row(
        "named",
        [shirt],
        source=OutfitSource.external,
        name="Gallery",
        updated_at=CREATED.replace(year=2027),
    )
    payload = {"vibe": "quiet"}
    fields = {"ai_raw_response": {"inspiration": payload}}
    if style == "new":
        fields = {
            "source_payload": {"inspiration": payload, "created_by": "inspiration"},
            "image_path": path,
        }
    await wardrobe.row(
        "inspired",
        [shirt],
        id=inspired,
        source=OutfitSource.external,
        scheduled_for=None,
        name="Inspiration",
        **fields,
    )
    if style == "new":
        db_session.add(
            InspirationImport(
                id=inspired, user_id=user_id, outfit_id=inspired, payload=payload, image_path=path
            )
        )
    await db_session.commit()

    await run_migration(
        async_engine, apply=True, steps=TO_4_5B, storage_root=Path(storage_root), now=NOW
    )


async def test_an_adopted_imports_image_on_a_merged_row_passes(
    async_engine, db_session, storage_root
):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    user_id, shirt, import_id = wardrobe.user.id, await wardrobe.item(), uuid4()
    path = inspiration_image_path(user_id, import_id)
    write_file(Path(storage_root), path)
    await wardrobe.row("survivor", [shirt])
    merged = await wardrobe.row("merged", [shirt], image_path=path)
    db_session.add(
        InspirationImport(
            id=import_id, user_id=user_id, outfit_id=merged.id, payload={}, image_path=path
        )
    )
    await db_session.commit()

    await run_migration(
        async_engine, apply=True, steps=TO_4_5B, storage_root=Path(storage_root), now=NOW
    )


async def _two_ratings_on_one_day(db_session) -> dict:
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt = await wardrobe.item()
    for name, comfort, month in (("older", 4, 1), ("newer", 2, 2)):
        await wardrobe.row(
            name,
            [shirt],
            source=OutfitSource.manual,
            status=OutfitStatus.accepted,
            scheduled_for=DAY,
            feedback=UserFeedback(
                worn_at=DAY, comfort_rating=comfort, created_at=CREATED.replace(month=month)
            ),
        )
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    feedback = {name: row.feedback.id for name, row in wardrobe.rows.items()}
    await db_session.commit()
    return ids | {"older_feedback": feedback["older"]}


async def test_a_rating_dropped_by_a_shared_day_is_reported(async_engine, db_session, storage_root):
    ids = await _two_ratings_on_one_day(db_session)

    report = await run_migration(
        async_engine, apply=True, steps=TO_4_5B, storage_root=Path(storage_root), now=NOW
    )

    [entry] = report["wears"]["rating_dropped"]
    assert (entry["feedback_id"], entry["field"], entry["value"]) == (
        str(ids["older_feedback"]),
        "comfort_rating",
        4,
    )


async def test_a_dropped_rating_the_report_leaves_out_fails(async_engine, db_session, storage_root):
    ids = await _two_ratings_on_one_day(db_session)

    async def extra(context):
        context.wear_findings["rating_dropped"].clear()

    failure = await _fail(async_engine, Path(storage_root), extra)

    assert failure.failures == {"reported_losses": [f"user_feedback/{ids['older_feedback']}"]}


@pytest.mark.parametrize(
    ("name", "value", "is_set"),
    [("card_image_choice", "automatic", False), ("name", "automatic", True)],
)
def test_automatic_means_unset_only_for_the_card_image(name, value, is_set):
    assert _is_set(name, value) is is_set
