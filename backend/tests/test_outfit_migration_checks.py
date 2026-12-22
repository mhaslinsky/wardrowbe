"""Step 4.5a of the one-outfit data migration: the result is compared with a snapshot."""

from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, insert, select, update

from app.models.item import ClothingItem, ItemHistory, WashHistory
from app.models.learning import OutfitPerformance
from app.models.notification import Notification
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem, OutfitSource, UserFeedback
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitSuggestion, OutfitWear
from app.models.preview import OutfitPreview, PreviewFeedback
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.services.outfit_migration import STEPS, Step, run_migration
from app.services.outfit_migration.check_state import Phase
from app.services.outfit_migration.checks import STRUCTURE_CHECKS, MigrationCheckError
from app.services.outfit_migration.snapshot import take_snapshot
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
    step,
    table_contents,
)
from tests.test_outfit_migration_suggestions import DAY, NOW, Wardrobe

NOTE = "Too tight\n\nWith the brown belt"
TO_4_5A = STEPS[:6]


async def _seed(db_session) -> dict:
    """One group of three rows with every kind of reference, beside two outfits of their own."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    user_id, relative = wardrobe.user.id, await seed_user(db_session)
    shirt = await wardrobe.item()
    await wardrobe.row(
        "template", [await wardrobe.item()], source=OutfitSource.manual, scheduled_for=None
    )
    survivor = await wardrobe.row("survivor", [shirt], notes=NOTE)
    merged = await wardrobe.row("merged", [shirt])
    other = await wardrobe.row("other", [await wardrobe.item()])
    worn = await wardrobe.copy("worn", "template", DAY, [shirt], occasion="work")
    linked = await wardrobe.row("linked", [await wardrobe.item()], replaces_outfit_id=merged.id)

    notification = Notification(user_id=user_id, outfit_id=merged.id, channel="ntfy", payload={})
    unlinked = Notification(user_id=user_id, outfit_id=None, channel="ntfy", payload={})
    trip = Trip(
        user_id=user_id,
        destination="Oslo",
        start_date=DAY,
        end_date=DAY,
        occasions=["casual"],
        days=[{"outfit_id": str(merged.id), "legacy_outfit_id": str(worn.id)}, {"note": "rest"}],
        packing=[],
    )
    history = ItemHistory(item_id=shirt.id, outfit_id=worn.id, worn_at=DAY)
    loose = ItemHistory(item_id=shirt.id, outfit_id=None, worn_at=DAY)
    wash = WashHistory(item_id=shirt.id, washed_at=DAY)
    records = [notification, unlinked, trip, history, loose, wash]
    records.append(
        SelfieConfirm(
            user_id=user_id,
            request_id=uuid4(),
            payload_hash="hash",
            worn_on=DAY,
            outfit_id=merged.id,
        )
    )
    previews = {}
    for name, outfit in (("survivor", survivor), ("merged", merged)):
        previews[name] = OutfitPreview(outfit_id=outfit.id, user_id=user_id, paths={})
        records += [
            previews[name],
            FamilyOutfitRating(outfit_id=outfit.id, user_id=relative.id, rating=4),
            OutfitPerformance(
                outfit_id=outfit.id, user_id=user_id, occasion="casual", computed_at=CREATED
            ),
            PreviewFeedback(
                user_id=user_id,
                outfit_id=outfit.id,
                kind="comment",
                note=name,
                preview_created_at=CREATED,
            ),
        ]
    db_session.add_all(records)
    await db_session.commit()

    ids = {name: row.id for name, row in wardrobe.rows.items()}
    ids |= {
        "user": user_id,
        "shirt": shirt.id,
        "notification": notification.id,
        "unlinked": unlinked.id,
        "trip": trip.id,
        "history": history.id,
        "loose": loose.id,
        "wash": wash.id,
    }
    assert linked.id == ids["linked"] and other.id == ids["other"]
    return ids


async def _delete_merged(context):
    merged = select(OutfitIdMap.old_outfit_id).where(
        OutfitIdMap.old_outfit_id != OutfitIdMap.new_outfit_id
    )
    await context.session.execute(delete(Outfit.__table__).where(Outfit.id.in_(merged)))


AFTER_DELETE = Step("later", "check again", phase=Phase.after_delete, checks=STRUCTURE_CHECKS)


async def test_a_clean_run_passes_both_phases(async_engine, db_session):
    await _seed(db_session)

    report = await run_migration(
        async_engine,
        apply=True,
        steps=(*TO_4_5A, step(_delete_merged), AFTER_DELETE),
        now=NOW,
    )

    assert report["checks"][-3:] == ["invariants_4.5a", "invariants_later", "deferred_constraints"]
    for rows in report["invariant_rows"].values():
        assert set(rows) == set(STRUCTURE_CHECKS)
        assert all(rows.values())


async def test_an_empty_database_passes_both_phases(async_engine):
    report = await run_migration(async_engine, apply=True, steps=(*TO_4_5A, AFTER_DELETE))

    assert report["invariant_rows"]["4.5a"]["grouping"] == 0


async def _fail(async_engine, extra, *, steps_after=()) -> MigrationCheckError:
    """Run with one step that breaks something, and prove nothing was kept."""
    before = await table_contents(async_engine)
    steps = (*STEPS[:5], step(extra), STEPS[5], *steps_after)

    with pytest.raises(MigrationCheckError) as failure:
        await run_migration(async_engine, apply=True, steps=steps, now=NOW)

    assert await table_contents(async_engine) == before
    return failure.value


async def _nothing(_context):
    pass


def _set(model, row_id, **values):
    async def run(context, ids):
        resolved = {
            name: value(ids) if callable(value) else value for name, value in values.items()
        }
        await context.session.execute(
            update(model.__table__).where(model.id == ids[row_id]).values(**resolved)
        )

    return run


def _remove(model, column, row_id):
    async def run(context, ids):
        await context.session.execute(
            delete(model.__table__).where(getattr(model, column) == ids[row_id])
        )

    return run


def _add(model, **values):
    async def run(context, ids):
        await context.session.execute(
            insert(model.__table__).values(
                **{name: value(ids) if callable(value) else value for name, value in values.items()}
            )
        )

    return run


def _id(name):
    return lambda ids: ids[name]


def _trip_day(**changes):
    async def run(context, ids):
        days = await context.session.scalar(select(Trip.days).where(Trip.id == ids["trip"]))
        first = days[0] | {name: value and str(ids[value]) for name, value in changes.items()}
        await context.session.execute(
            update(Trip).where(Trip.id == ids["trip"]).values(days=[first, *days[1:]])
        )

    return run


BREAKS = [
    # references
    (
        "references",
        "notifications/{notification}",
        _set(Notification, "notification", outfit_id=_id("other")),
    ),
    ("references", "outfits/{linked}", _set(Outfit, "linked", replaces_outfit_id=_id("other"))),
    ("references", "outfits/{survivor}", _set(Outfit, "survivor", replaces_outfit_id=_id("other"))),
    ("references", "trips/{trip}/days/0", _trip_day(outfit_id="other")),
    ("references", "trips/{trip}/days/0", _trip_day(legacy_outfit_id="merged")),
    ("references", "outfit_previews/{survivor}", _remove(OutfitPreview, "outfit_id", "survivor")),
    (
        "references",
        "outfit_performances/{survivor}",
        _remove(OutfitPerformance, "outfit_id", "survivor"),
    ),
    ("references", "outfit_items/{merged}/{shirt}", _remove(OutfitItem, "outfit_id", "merged")),
    ("references", "outfit_items/{other}", _remove(OutfitItem, "outfit_id", "other")),
    # suggestion links
    (
        "suggestion_links",
        "notifications/{notification}",
        _set(Notification, "notification", suggestion_id=None),
    ),
    (
        "suggestion_links",
        "notifications/{unlinked}",
        _set(Notification, "unlinked", suggestion_id=_id("other")),
    ),
    ("suggestion_links", "trips/{trip}/days/0", _trip_day(suggestion_id="other")),
    # grouping
    ("grouping", "outfits/{survivor}", _set(Outfit, "survivor", identity_key="wrong")),
    ("grouping", "outfits/{other}", _remove(OutfitIdMap, "old_outfit_id", "other")),
    ("grouping", "outfits/{survivor}", _remove(OutfitItem, "outfit_id", "survivor")),
    # wears and history
    ("wears", "outfits/{worn}", _set(OutfitWear, "worn", local_date=date(2026, 1, 1))),
    ("wears", "outfits/{worn}", _set(OutfitWear, "worn", user_id=_id("user"), id=uuid4())),
    ("history", "item_history/{loose}", _remove(ItemHistory, "id", "loose")),
    ("history", "item_history/{history}", _set(ItemHistory, "history", occasion="party")),
    ("history", "item_history/{history}", _set(ItemHistory, "history", outfit_wear_id=None)),
    ("history", "item_history/{loose}", _set(ItemHistory, "loose", occasion="work")),
    # laundry
    ("laundry", "clothing_items/{shirt}", _set(ClothingItem, "shirt", wears_since_wash=7)),
    ("laundry", "wash_history/{wash}", _remove(WashHistory, "id", "wash")),
    # suggestions
    ("suggestions", "outfits/{other}", _remove(OutfitSuggestion, "id", "other")),
    (
        "suggestions",
        "outfit_suggestions/{other}",
        _set(OutfitSuggestion, "other", proposed_items=[]),
    ),
    (
        "suggestions",
        "outfit_suggestions/{other}",
        _set(OutfitSuggestion, "other", suggested_for=DAY),
    ),
]


@pytest.mark.parametrize(
    ("check", "row", "breaks"),
    BREAKS,
    ids=[f"{check}-{number}" for number, (check, _row, _breaks) in enumerate(BREAKS)],
)
async def test_a_broken_result_fails_the_check_and_names_the_row(
    async_engine, db_session, check, row, breaks
):
    ids = await _seed(db_session)

    async def extra(context):
        await breaks(context, ids)

    failure = await _fail(async_engine, extra)

    expected = row.format(**ids)
    assert any(one.startswith(expected) for one in failure.failures[check]), failure.failures
    assert f"{check} (" in str(failure)


async def test_a_reference_left_on_a_merged_outfit_fails(async_engine, db_session):
    ids = await _seed(db_session)
    added = uuid4()

    failure = await _fail(
        async_engine,
        lambda context: _add(
            Notification,
            id=added,
            user_id=_id("user"),
            outfit_id=_id("merged"),
            channel="ntfy",
            payload={},
        )(context, ids),
    )

    assert failure.failures["references"] == [f"notifications/{added}"]


async def test_two_failures_are_reported_together_without_stored_text(async_engine, db_session):
    ids = await _seed(db_session)

    async def extra(context):
        await _set(ClothingItem, "shirt", wears_since_wash=7)(context, ids)
        await _remove(ItemHistory, "id", "loose")(context, ids)

    failure = await _fail(async_engine, extra)

    assert failure.failures == {
        "history": [f"item_history/{ids['loose']}"],
        "laundry": [f"clothing_items/{ids['shirt']}"],
    }
    assert "brown belt" not in str(failure)


async def test_a_merged_row_that_survives_the_delete_fails(async_engine, db_session):
    ids = await _seed(db_session)

    async def nothing(_context):
        pass

    failure = await _fail(async_engine, nothing, steps_after=(AFTER_DELETE,))

    assert f"outfits/{ids['merged']}" in failure.failures["references"]
    assert any(
        one.startswith(f"outfit_items/{ids['merged']}/") for one in failure.failures["references"]
    )


async def test_a_link_that_already_pointed_at_itself_passes(async_engine, db_session):
    ids = await _seed(db_session)
    await db_session.execute(
        update(Outfit).where(Outfit.id == ids["other"]).values(replaces_outfit_id=ids["other"])
    )
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=TO_4_5A, now=NOW)

    link = select(Outfit.replaces_outfit_id).where(Outfit.id == ids["other"])
    assert await db_session.scalar(link) == UUID(str(ids["other"]))


async def test_a_wear_the_snapshot_cannot_explain_fails(async_engine, db_session):
    ids = await _seed(db_session)
    added = uuid4()

    failure = await _fail(
        async_engine,
        lambda context: _add(
            OutfitWear, id=added, outfit_id=_id("other"), user_id=_id("user"), local_date=DAY
        )(context, ids),
    )

    assert failure.failures == {"wears": [f"outfit_wears/{added}"]}


async def test_another_users_trip_day_on_a_merged_outfit_fails(async_engine, db_session):
    ids = await _seed(db_session)
    other = await seed_user(db_session)
    trip = Trip(
        user_id=other.id,
        destination="Oslo",
        start_date=DAY,
        end_date=DAY,
        occasions=["casual"],
        days=[{"outfit_id": str(ids["merged"])}],
        packing=[],
    )
    db_session.add(trip)
    await db_session.commit()
    trip_id = trip.id

    async def nothing(_context):
        pass

    failure = await _fail(async_engine, nothing)

    assert failure.failures == {"references": [f"trips/{trip_id}/days/0"]}


async def _crossing_groups(db_session) -> dict:
    """Two groups whose survivors each come from the other group's merged row."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    pieces = {name: [await wardrobe.item()] for name in ("first", "second")}
    for name in ("first", "second"):
        await wardrobe.row(name, pieces[name])
    for name in ("first", "second"):
        await wardrobe.row(f"{name}_twin", pieces[name])
    wardrobe.rows["first"].cloned_from_outfit_id = wardrobe.rows["second_twin"].id
    wardrobe.rows["second"].cloned_from_outfit_id = wardrobe.rows["first_twin"].id
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    await db_session.commit()
    return ids


async def test_a_loop_cut_on_the_youngest_outfit_passes(async_engine, db_session):
    ids = await _crossing_groups(db_session)

    await run_migration(async_engine, apply=True, steps=TO_4_5A, now=NOW)

    links = dict(
        (await db_session.execute(select(Outfit.id, Outfit.cloned_from_outfit_id))).tuples().all()
    )
    assert (links[ids["first"]], links[ids["second"]]) == (ids["second"], None)


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ({"first": None, "second": "first"}, ["first"]),
        ({"second": "first"}, ["first", "second"]),
        ({"first": None}, ["first"]),
    ],
    ids=["cut_on_the_wrong_outfit", "loop_left_in_place", "both_cut"],
)
async def test_a_wrong_cut_fails_and_names_the_outfits(async_engine, db_session, changes, named):
    ids = await _crossing_groups(db_session)

    async def relink(context):
        for name, target in changes.items():
            await context.session.execute(
                update(Outfit)
                .where(Outfit.id == ids[name])
                .values(cloned_from_outfit_id=target and ids[target])
            )

    failure = await _fail(async_engine, relink)

    assert set(failure.failures["references"]) >= {f"outfits/{ids[name]}" for name in named}


async def test_a_loop_that_was_there_before_passes(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    first, second = await wardrobe.row("first"), await wardrobe.row("second")
    first.cloned_from_outfit_id, second.cloned_from_outfit_id = second.id, first.id
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=TO_4_5A, now=NOW)


async def _chain_through_a_saved_look(db_session) -> dict:
    """A dated outfit and a saved look, each cloned from the other."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    saved = await wardrobe.row("saved", source=OutfitSource.manual, scheduled_for=None)
    dated = await wardrobe.row("dated")
    saved.cloned_from_outfit_id, dated.cloned_from_outfit_id = dated.id, saved.id
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    await db_session.commit()
    return ids


async def test_a_chain_through_a_saved_look_keeps_its_links(async_engine, db_session):
    ids = await _chain_through_a_saved_look(db_session)

    await run_migration(async_engine, apply=True, steps=TO_4_5A, now=NOW)

    links = dict(
        (await db_session.execute(select(Outfit.id, Outfit.cloned_from_outfit_id))).tuples().all()
    )
    assert links == {ids["saved"]: ids["dated"], ids["dated"]: ids["saved"]}


@pytest.mark.parametrize("name", ["saved", "dated"])
async def test_a_link_cut_from_a_chain_through_a_saved_look_fails(async_engine, db_session, name):
    ids = await _chain_through_a_saved_look(db_session)

    async def cut(context):
        await context.session.execute(
            update(Outfit).where(Outfit.id == ids[name]).values(cloned_from_outfit_id=None)
        )

    failure = await _fail(async_engine, cut)

    assert failure.failures == {"references": [f"outfits/{ids[name]}"]}


async def test_a_chain_the_re_point_forms_through_a_saved_look_passes(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    pieces = [await wardrobe.item()]
    saved = await wardrobe.row("saved", source=OutfitSource.manual, scheduled_for=None)
    dated = await wardrobe.row("dated", pieces)
    twin = await wardrobe.row("twin", pieces)
    saved.cloned_from_outfit_id, dated.cloned_from_outfit_id = twin.id, saved.id
    saved_id, dated_id = saved.id, dated.id
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=TO_4_5A, now=NOW)

    links = dict(
        (await db_session.execute(select(Outfit.id, Outfit.cloned_from_outfit_id))).tuples().all()
    )
    assert (links[saved_id], links[dated_id]) == (dated_id, saved_id)


async def _borrowing_group(db_session) -> dict:
    """A survivor to inherit from its older twin, where the younger twin's link would loop."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    pieces = [await wardrobe.item()]
    looping = await wardrobe.row("looping")
    await wardrobe.row("expected")
    spare = await wardrobe.row("spare")
    survivor = await wardrobe.row("survivor", pieces)
    older = await wardrobe.row("older", pieces)
    younger = await wardrobe.row("younger", pieces)
    older.cloned_from_outfit_id = wardrobe.rows["expected"].id
    younger.cloned_from_outfit_id = looping.id
    middle = await wardrobe.row("middle", pieces)
    middle.cloned_from_outfit_id = spare.id
    looping.cloned_from_outfit_id = survivor.id
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    await db_session.commit()
    return ids


@pytest.mark.parametrize("target", [None, "spare"], ids=["cut", "newer_members_link"])
async def test_a_survivor_without_the_oldest_members_link_fails(async_engine, db_session, target):
    ids = await _borrowing_group(db_session)

    async def relink(context):
        await context.session.execute(
            update(Outfit)
            .where(Outfit.id == ids["survivor"])
            .values(cloned_from_outfit_id=target and ids[target])
        )

    failure = await _fail(async_engine, relink)

    assert f"outfits/{ids['survivor']}" in failure.failures["references"]


async def test_an_added_outfit_fails(async_engine, db_session):
    await _seed(db_session)
    user = await seed_user(db_session)
    await db_session.commit()
    added = uuid4()

    async def extra(context):
        await seed_outfit(context.session, user, id=added)

    failure = await _fail(async_engine, extra)

    assert f"outfits/{added}" in failure.failures["references"]


async def test_a_merged_row_left_without_its_child_rows_fails(async_engine, db_session):
    ids = await _seed(db_session)

    async def empty_the_merged_rows(context):
        merged = select(OutfitIdMap.old_outfit_id).where(
            OutfitIdMap.old_outfit_id != OutfitIdMap.new_outfit_id
        )
        for model in (OutfitItem, UserFeedback):
            await context.session.execute(
                delete(model.__table__).where(model.outfit_id.in_(merged))
            )

    failure = await _fail(
        async_engine,
        _nothing,
        steps_after=(step(empty_the_merged_rows), AFTER_DELETE),
    )

    assert set(failure.failures["references"]) >= {
        f"outfits/{ids['merged']}",
        f"outfits/{ids['worn']}",
    }


@pytest.mark.parametrize(
    "model", [Notification, SelfieConfirm, InspirationImport, ItemHistory], ids=str
)
async def test_an_empty_outfit_reference_that_is_filled_fails(async_engine, db_session, model):
    ids = await _seed(db_session)
    fields = {
        Notification: {"user_id": ids["user"], "channel": "ntfy", "payload": {}},
        SelfieConfirm: {
            "user_id": ids["user"],
            "request_id": uuid4(),
            "payload_hash": "hash",
            "worn_on": DAY,
        },
        InspirationImport: {"user_id": ids["user"], "payload": {}},
        ItemHistory: {"item_id": ids["shirt"], "worn_at": DAY},
    }[model]
    row = model(outfit_id=None, **fields)
    db_session.add(row)
    await db_session.commit()
    row_id = row.id

    async def fill(context):
        await context.session.execute(
            update(model.__table__).where(model.id == row_id).values(outfit_id=ids["other"])
        )

    failure = await _fail(async_engine, fill)

    assert f"{model.__tablename__}/{row_id}" in failure.failures["references"]


@pytest.mark.parametrize(
    ("payload", "image_path", "recorded"),
    [(None, None, True), (None, "kept.jpg", False), ({}, "kept.jpg", True)],
)
async def test_the_snapshot_records_the_path_an_empty_inspiration_gets(
    db_session, tmp_path, payload, image_path, recorded
):
    user = await seed_user(db_session)
    outfit = await seed_outfit(
        db_session, user, ai_raw_response={"inspiration": payload}, image_path=image_path
    )

    snapshot = await take_snapshot(db_session, tmp_path)

    assert (f"inspiration/{user.id}/{outfit.id}.jpg" in snapshot.named_files) is recorded
