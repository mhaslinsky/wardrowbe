"""Step 4.2a of the one-outfit data migration: old dated rows become suggestions."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import JSON, select

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.outfit import OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import (
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.services.outfit_migration import STEPS, MigrationRefusedError, run_migration
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
    step,
    table_contents,
)

# The run's instant, and the dates around it for a user in UTC.
NOW = datetime(2026, 3, 20, 2, tzinfo=UTC)
DAY = date(2026, 3, 10)
LATER = date(2026, 3, 12)
YESTERDAY = date(2026, 3, 19)
TODAY = date(2026, 3, 20)
AHEAD = date(2026, 3, 25)
CALL_ID = uuid4()


class Wardrobe:
    """Seeds named outfit rows, giving each its own shirt unless pieces are passed."""

    def __init__(self, db_session, user):
        self.db_session = db_session
        self.user = user
        self.rows = {}
        self.age = 0

    async def item(self, kind="shirt", *, owner=None, shelved=None, answered=None, **fields):
        item = ClothingItem(
            user_id=(owner or self.user).id, type=kind, image_path="item.jpg", **fields
        )
        self.db_session.add(item)
        await self.db_session.flush()
        if shelved:
            self.db_session.add(
                ItemPurchase(
                    item_id=item.id,
                    state=shelved,
                    created_at=CREATED - timedelta(days=10),
                    updated_at=answered or CREATED - timedelta(days=9),
                )
            )
        return item

    async def row(self, name, pieces=None, /, **fields):
        self.age += 1
        fields.setdefault("source", OutfitSource.scheduled)
        fields.setdefault("status", OutfitStatus.pending)
        fields.setdefault("scheduled_for", AHEAD)
        fields.setdefault("day", self.age)
        if pieces is None:
            pieces = [await self.item()]
        self.rows[name] = await seed_outfit(self.db_session, self.user, pieces, **fields)
        return self.rows[name]

    async def copy(self, name, original, worn_on, pieces=None, /, **fields):
        return await self.row(
            name,
            pieces,
            source=OutfitSource.manual,
            status=OutfitStatus.accepted,
            scheduled_for=worn_on,
            replaces_outfit_id=self.rows[original].id,
            feedback=UserFeedback(worn_at=worn_on),
            **fields,
        )


async def _seed(db_session) -> Wardrobe:
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    row, copy = wardrobe.row, wardrobe.copy

    for status in OutfitStatus:
        await row(f"ahead_{status.value}", status=status)
    for status in (OutfitStatus.pending, OutfitStatus.viewed, OutfitStatus.accepted):
        await row(f"past_{status.value}", status=status, scheduled_for=DAY)
    await row("today", scheduled_for=TODAY)

    worn = {"status": OutfitStatus.accepted, "scheduled_for": DAY}
    await row("worn_in_place", **worn, feedback=UserFeedback(worn_at=DAY, comment="Itchy"))
    await row(
        "worn_then_rejected",
        status=OutfitStatus.rejected,
        scheduled_for=DAY,
        feedback=UserFeedback(worn_at=DAY),
    )

    await row("late_rewear", status=OutfitStatus.viewed, scheduled_for=DAY)
    await copy("late_copy", "late_rewear", LATER)

    shirt = await wardrobe.item()
    socks, other_socks = await wardrobe.item("socks"), await wardrobe.item("socks")
    await row("sock_swap", [shirt, socks], status=OutfitStatus.skipped, scheduled_for=DAY)
    await copy("sock_copy", "sock_swap", DAY, [shirt, other_socks])

    await row("skipped_swap", status=OutfitStatus.skipped, scheduled_for=DAY)
    await copy("skipped_swap_copy", "skipped_swap", DAY)

    await row("rejected_swap", status=OutfitStatus.rejected, scheduled_for=DAY)
    await copy("rejected_copy", "rejected_swap", DAY)

    pairing_pieces = [await wardrobe.item()]
    await row(
        "reworn_pairing",
        pairing_pieces,
        source=OutfitSource.pairing,
        **worn,
        feedback=UserFeedback(worn_at=DAY),
    )
    await copy("pairing_copy", "reworn_pairing", LATER, pairing_pieces)

    await row("template", source=OutfitSource.manual, scheduled_for=None)
    await copy("instead_of_template", "template", DAY)

    await row("hop_start", status=OutfitStatus.viewed, scheduled_for=DAY)
    await copy("hop_middle", "hop_start", LATER)
    await copy("hop_end", "hop_middle", DAY)

    first = await copy("cycle_first", "template", DAY)
    second = await copy("cycle_second", "cycle_first", DAY)
    first.replaces_outfit_id = second.id

    # The older row replaces the newer one, so its target is not written yet.
    older = await row("chain_older")
    newer = await row("chain_newer")
    older.replaces_outfit_id = newer.id
    own = await row("self_link")
    own.replaces_outfit_id = own.id

    await row("planned_look", source=OutfitSource.manual, scheduled_for=AHEAD)
    await row(
        "undone_look",
        source=OutfitSource.manual,
        status=OutfitStatus.skipped,
        scheduled_for=DAY,
        feedback=UserFeedback(actually_worn=None, worn_at=None),
    )
    await row(
        "undone_copy",
        source=OutfitSource.manual,
        status=OutfitStatus.skipped,
        scheduled_for=DAY,
        cloned_from_outfit_id=wardrobe.rows["template"].id,
    )

    preview = {"source": OutfitSource.on_demand}
    for name, shelved, answered in (
        ("considering", "considering", None),
        ("passed", "passed", None),
        ("bought_after", "bought", CREATED + timedelta(days=365)),
        ("bought_before", "bought", None),
    ):
        piece = await wardrobe.item(shelved=shelved, answered=answered)
        await row(f"preview_{name}", [piece], **preview)

    inspired = {"source": OutfitSource.external, "ai_raw_response": {"inspiration": {}}}
    await row("inspiration_dated", **inspired)
    await row("inspiration_undated", scheduled_for=None, **inspired)
    await row(
        "inspiration_null",
        source=OutfitSource.external,
        ai_raw_response={"inspiration": None},
    )
    await row("external", source=OutfitSource.external)
    await row("external_pairing", source=OutfitSource.external, occasion="pairing")

    await row(
        "json_null",
        weather_data=JSON.NULL,
        ai_raw_response=JSON.NULL,
        feedback=UserFeedback(wore_instead_items=JSON.NULL),
    )
    await row("bad_call_id", ai_raw_response={"_ai_call_id": "not-a-uuid"})
    await row("claimed_worn", feedback=UserFeedback(actually_worn=True, comment="Too warm"))
    await db_session.commit()
    return wardrobe


@pytest_asyncio.fixture
async def migrated(async_engine, db_session):
    wardrobe = await _seed(db_session)
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    seen = {}

    async def capture(context):
        seen["moved"] = context.moved_feedback_ids

    report = await run_migration(
        async_engine, apply=True, steps=(*STEPS[:2], step(capture)), now=NOW
    )
    db_session.expire_all()
    suggestions = {
        suggestion.id: suggestion
        for suggestion in await db_session.scalars(select(OutfitSuggestion))
    }
    db_session.expunge_all()
    await db_session.commit()
    return ids, suggestions, report, seen["moved"]


def _statuses(migrated, *names) -> dict[str, str | None]:
    ids, suggestions, _report, _moved = migrated
    return {
        name: suggestions[ids[name]].status if ids[name] in suggestions else None for name in names
    }


async def test_each_old_status_lands_on_its_new_status(migrated):
    expected = {
        "ahead_pending": "suggested",
        "ahead_sent": "suggested",
        "ahead_viewed": "viewed",
        "ahead_accepted": "viewed",
        "ahead_rejected": "not_today",
        "ahead_skipped": "skipped",
        "ahead_expired": "expired",
    }
    assert _statuses(migrated, *expected) == expected


async def test_an_unanswered_suggestion_dated_before_the_run_expires(migrated):
    expected = {
        "past_pending": "expired",
        "past_viewed": "expired",
        "past_accepted": "expired",
        "today": "suggested",
    }
    assert _statuses(migrated, *expected) == expected


async def test_the_rows_own_wear_and_rejection_come_before_copies(migrated):
    expected = {
        "worn_in_place": "worn",
        "worn_then_rejected": "worn",
        "rejected_swap": "not_today",
        "rejected_copy": None,
    }
    assert _statuses(migrated, *expected) == expected


async def test_only_a_copy_worn_on_the_suggestions_day_changes_it(migrated):
    expected = {
        "late_rewear": "expired",
        "late_copy": None,
        "sock_swap": "worn",
        "skipped_swap": "swapped",
        "reworn_pairing": "worn",
        "pairing_copy": None,
        "hop_start": "swapped",
        "instead_of_template": None,
        "cycle_first": None,
        "cycle_second": None,
    }
    assert _statuses(migrated, *expected) == expected


async def test_a_copys_time_stands_in_for_a_missing_response_time(migrated):
    ids, suggestions, _report, _moved = migrated
    # Each row is created a day after the one seeded before it, the copy right after its original.
    original = suggestions[ids["sock_swap"]]
    assert original.responded_at == original.created_at + timedelta(days=1)
    assert suggestions[ids["past_pending"]].responded_at is None


async def test_undone_wears_previews_and_undated_rows_get_no_suggestion(migrated):
    names = (
        "undone_look",
        "undone_copy",
        "preview_considering",
        "preview_passed",
        "preview_bought_after",
        "inspiration_undated",
        "template",
    )
    assert _statuses(migrated, *names) == dict.fromkeys(names)


async def test_a_suggestion_keeps_the_old_id_on_the_survivor(migrated, db_session):
    ids, suggestions, _report, _moved = migrated
    survivors = dict(
        (await db_session.execute(select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id)))
        .tuples()
        .all()
    )
    assert set(suggestions) <= set(ids.values())
    for suggestion in suggestions.values():
        assert suggestion.outfit_id == survivors[suggestion.id]


async def test_replaces_links_point_only_at_written_suggestions(migrated):
    ids, suggestions, _report, _moved = migrated
    links = {
        suggestion_id: suggestion.replaces_suggestion_id
        for suggestion_id, suggestion in suggestions.items()
        if suggestion.replaces_suggestion_id
    }
    assert links == {ids["chain_older"]: ids["chain_newer"]}


async def test_origin_follows_the_payload_then_the_pairing_test_then_the_source(migrated):
    ids, suggestions, _report, _moved = migrated
    expected = {
        "ahead_pending": "scheduled",
        "preview_bought_before": "on_demand",
        "planned_look": "manual",
        "external": "external",
        "external_pairing": "pairing",
        "reworn_pairing": "pairing",
        "inspiration_dated": "inspiration",
        "inspiration_null": "external",
    }
    assert {name: suggestions[ids[name]].origin for name in expected} == expected


async def test_comments_move_only_from_unworn_rows_with_a_suggestion(migrated, db_session):
    ids, suggestions, _report, moved = migrated
    assert suggestions[ids["claimed_worn"]].dismiss_comment == "Too warm"
    assert suggestions[ids["worn_in_place"]].dismiss_comment is None
    feedback_id = await db_session.scalar(
        select(UserFeedback.id).where(UserFeedback.outfit_id == ids["claimed_worn"])
    )
    assert moved == [feedback_id]


async def test_json_null_and_a_malformed_call_id_are_absent(migrated, db_session):
    ids, suggestions, _report, _moved = migrated
    absent = await db_session.scalar(
        select(OutfitSuggestion.id).where(
            OutfitSuggestion.id == ids["json_null"],
            OutfitSuggestion.weather_data.is_(None),
            OutfitSuggestion.ai_raw_response.is_(None),
            OutfitSuggestion.wore_instead_item_ids.is_(None),
        )
    )
    assert absent == ids["json_null"]
    assert suggestions[ids["bad_call_id"]].ai_call_id is None


async def test_the_report_counts_every_old_row_in_one_bucket(migrated):
    ids, suggestions, report, _moved = migrated
    assert report["buckets"] == {
        "worn_in_place": 3,
        "worn_copy": 10,
        "undated": 2,
        "considering_preview": 3,
        "undone": 2,
        "planned_look": 1,
        "suggestion": len(suggestions) - 4,
        "unknown": 0,
    }
    assert sum(report["buckets"].values()) == len(ids)
    reported = {
        kind: {UUID(entry["outfit_id"]) for entry in entries}
        for kind, entries in report["flags"].items()
    }
    assert reported == {
        "considering_preview": {
            ids[f"preview_{name}"] for name in ("considering", "passed", "bought_after")
        },
        "ambiguous_preview": {ids["preview_bought_before"]},
        "undone": {ids["undone_look"], ids["undone_copy"]},
        "worn_without_date": {ids["claimed_worn"]},
    }


async def test_a_suggestion_carries_the_old_rows_fields(async_engine, db_session):
    user = await seed_user(db_session)
    wardrobe = Wardrobe(db_session, user)
    low, high = sorted([uuid4(), uuid4()])
    anchor = await wardrobe.item()
    for item_id in (high, low):
        await wardrobe.item("socks", id=item_id)
    moments = {
        name: CREATED + timedelta(days=offset)
        for offset, name in enumerate(("sent_at", "viewed_at", "responded_at", "updated_at"), 5)
    }
    outfit = await wardrobe.row(
        "full",
        [],
        source_item_id=anchor.id,
        weather_data={"temperature": 4},
        ai_raw_response={"_ai_call_id": str(CALL_ID)},
        occasion="office",
        reasoning="Cold out",
        feedback=UserFeedback(wore_instead_items=[str(anchor.id)]),
        **moments,
    )
    for item_id, position, layer in ((high, 4, "outer"), (low, 4, None), (anchor.id, 2, "base")):
        db_session.add(
            OutfitItem(outfit_id=outfit.id, item_id=item_id, position=position, layer_type=layer)
        )
    empty = await wardrobe.row("empty", [])
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=STEPS[:2], now=NOW)

    stored = await db_session.get(OutfitSuggestion, outfit.id)
    assert stored.proposed_items == [
        {"item_id": str(anchor.id), "layer_type": "base", "position": 0},
        {"item_id": str(low), "layer_type": None, "position": 1},
        {"item_id": str(high), "layer_type": "outer", "position": 2},
    ]
    assert (stored.user_id, stored.suggested_for, stored.source_item_id) == (
        user.id,
        AHEAD,
        anchor.id,
    )
    assert (stored.weather_data, stored.occasion, stored.reasoning) == (
        {"temperature": 4},
        "office",
        "Cold out",
    )
    assert stored.ai_raw_response == {"_ai_call_id": str(CALL_ID)}
    assert stored.ai_call_id == CALL_ID
    assert stored.wore_instead_item_ids == [str(anchor.id)]
    assert {name: getattr(stored, name) for name in moments} == moments
    assert stored.created_at == outfit.created_at
    assert (await db_session.get(OutfitSuggestion, empty.id)).proposed_items == []


async def test_each_user_expires_by_their_own_local_date(async_engine, db_session):
    rows = {}
    for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago", "Not/AZone"):
        user = await seed_user(db_session)
        user.timezone = zone
        wardrobe = Wardrobe(db_session, user)
        for day in (YESTERDAY, TODAY):
            rows[zone, day] = (await wardrobe.row("dated", scheduled_for=day)).id
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=STEPS[:2], now=NOW)

    statuses = dict(
        (await db_session.execute(select(OutfitSuggestion.id, OutfitSuggestion.status)))
        .tuples()
        .all()
    )
    assert {key: statuses[outfit_id] for key, outfit_id in rows.items()} == {
        ("Pacific/Kiritimati", YESTERDAY): "expired",
        ("Pacific/Kiritimati", TODAY): "suggested",
        ("Pacific/Pago_Pago", YESTERDAY): "suggested",
        ("Pacific/Pago_Pago", TODAY): "suggested",
        ("Not/AZone", YESTERDAY): "expired",
        ("Not/AZone", TODAY): "suggested",
    }


async def test_a_copy_never_changes_another_users_suggestion(async_engine, db_session):
    theirs = Wardrobe(db_session, await seed_user(db_session))
    original = await theirs.row("theirs", scheduled_for=DAY)
    mine = Wardrobe(db_session, await seed_user(db_session))
    mine.rows["theirs"] = original
    await mine.copy("copy", "theirs", DAY)
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=STEPS[:2], now=NOW)

    assert (await db_session.get(OutfitSuggestion, original.id)).status == "expired"


@pytest.mark.parametrize("shape", ["foreign_piece", "unworn_copy"])
async def test_a_row_that_fits_no_bucket_fails_the_run(async_engine, db_session, shape):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    if shape == "foreign_piece":
        other = await seed_user(db_session)
        outfit = await wardrobe.row("odd", [await wardrobe.item(owner=other)])
    else:
        template = await wardrobe.row("template", source=OutfitSource.manual, scheduled_for=None)
        outfit = await wardrobe.row(
            "odd", source=OutfitSource.manual, cloned_from_outfit_id=template.id
        )
    await db_session.commit()
    before = await table_contents(async_engine)

    with pytest.raises(RuntimeError, match=f"fit no bucket: {outfit.id}"):
        await run_migration(async_engine, apply=True, steps=STEPS[:2], now=NOW)

    assert await table_contents(async_engine) == before


@pytest.mark.parametrize("model", [OutfitSuggestion, OutfitWear, OutfitPhoto])
@pytest.mark.parametrize("apply", [False, True], ids=["dry_run", "apply"])
async def test_a_run_is_refused_when_a_new_table_has_rows(async_engine, db_session, apply, model):
    user = await seed_user(db_session)
    outfit = await seed_outfit(db_session, user)
    fields = {
        OutfitSuggestion: {"suggested_for": DAY, "origin": "manual"},
        OutfitWear: {"local_date": DAY},
        OutfitPhoto: {"paths": {}},
    }[model]
    db_session.add(model(user_id=user.id, outfit_id=outfit.id, **fields))
    await db_session.commit()

    with pytest.raises(MigrationRefusedError, match=f"{model.__tablename__} is not empty: 1 rows"):
        await run_migration(async_engine, apply=apply, steps=())


async def test_a_dry_run_changes_nothing(async_engine, db_session):
    await _seed(db_session)
    before = await table_contents(async_engine)

    report = await run_migration(async_engine, steps=STEPS[:2], now=NOW)

    assert report["counts"]["suggestions"] > 0
    assert await table_contents(async_engine) == before


async def _migrate(async_engine, db_session, now=NOW) -> dict[UUID, OutfitSuggestion]:
    await db_session.commit()
    await run_migration(async_engine, apply=True, steps=STEPS[:2], now=now)
    return {entry.id: entry for entry in await db_session.scalars(select(OutfitSuggestion))}


async def test_a_merged_suggestion_moves_to_the_survivor_under_its_own_id(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    pieces = [await wardrobe.item()]
    older = await wardrobe.row("older", pieces, source=OutfitSource.manual, scheduled_for=None)
    newer = await wardrobe.row("newer", pieces)

    suggestions = await _migrate(async_engine, db_session)

    assert list(suggestions) == [newer.id]
    assert suggestions[newer.id].outfit_id == older.id


async def test_a_same_day_copy_of_the_same_outfit_beats_a_different_one(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    pieces = [await wardrobe.item()]
    original = await wardrobe.row("original", pieces, scheduled_for=DAY)
    # The different outfit is the older copy, so age alone would pick it.
    await wardrobe.copy("different", "original", DAY)
    await wardrobe.copy("same", "original", DAY, pieces)

    suggestions = await _migrate(async_engine, db_session)

    assert suggestions[original.id].status == "worn"


async def test_a_copys_response_time_wins_over_its_creation_time(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    original = await wardrobe.row("original", scheduled_for=DAY)
    responded = CREATED + timedelta(days=30)
    await wardrobe.copy("copy", "original", DAY, responded_at=responded)

    suggestions = await _migrate(async_engine, db_session)

    assert suggestions[original.id].responded_at == responded


async def test_a_worn_rows_wore_instead_list_stays_off_its_suggestion(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    other = await wardrobe.item()
    worn = await wardrobe.row(
        "worn",
        scheduled_for=DAY,
        feedback=UserFeedback(worn_at=DAY, wore_instead_items=[str(other.id)]),
    )

    suggestions = await _migrate(async_engine, db_session)

    assert suggestions[worn.id].wore_instead_item_ids is None


async def test_a_replaces_link_is_followed_through_an_undone_copy(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    original = await wardrobe.row("original", scheduled_for=DAY)
    undone = await wardrobe.row(
        "undone",
        source=OutfitSource.manual,
        status=OutfitStatus.skipped,
        scheduled_for=DAY,
        replaces_outfit_id=original.id,
    )
    later = await wardrobe.row("later", replaces_outfit_id=undone.id)

    suggestions = await _migrate(async_engine, db_session)

    assert undone.id not in suggestions
    assert suggestions[later.id].replaces_suggestion_id == original.id


async def test_a_zone_ahead_of_utc_expires_by_its_own_date(async_engine, db_session):
    rows = {}
    for zone in ("Pacific/Kiritimati", "UTC"):
        user = await seed_user(db_session)
        user.timezone = zone
        rows[zone] = (await Wardrobe(db_session, user).row("dated", scheduled_for=YESTERDAY)).id

    # Already Mar 20 on Kiritimati, still Mar 19 in UTC.
    suggestions = await _migrate(async_engine, db_session, datetime(2026, 3, 19, 20, tzinfo=UTC))

    assert {zone: suggestions[outfit_id].status for zone, outfit_id in rows.items()} == {
        "Pacific/Kiritimati": "expired",
        "UTC": "suggested",
    }
