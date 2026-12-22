"""Step 1 of the one-outfit data migration."""

import asyncio
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from app.cli import migrate_outfits
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitMigrationRun,
    OutfitWear,
)
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview, PreviewFeedback, PreviewPhoto
from app.models.user import User
from app.services.outfit_migration import STEPS, MigrationRefusedError, Step, run_migration
from app.services.suggestion_service import SuggestionService
from tests.conftest import migration_environment
from tests.identity_helpers import add_users_with_identities

CREATED = datetime(2026, 1, 1, tzinfo=UTC)
PAYLOAD = {"slots": [], "items": []}


@pytest_asyncio.fixture(autouse=True)
async def _empty_database(db_session):
    # The migration reads every user, and a committed run blocks the next one.
    statement = text("TRUNCATE users, outfit_id_map, outfit_migration_runs CASCADE")
    await db_session.execute(statement)
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(statement)
    await db_session.commit()


async def _user(db_session) -> User:
    name = uuid4().hex
    user = User(external_id=name, email=f"{name}@example.com", display_name="Migrating")
    await add_users_with_identities(db_session, user)
    return user


async def _item(db_session, user, kind="shirt", **fields) -> ClothingItem:
    item = ClothingItem(user_id=user.id, type=kind, image_path="item.jpg", **fields)
    db_session.add(item)
    await db_session.flush()
    return item


async def _outfit(db_session, user, items=(), *, day=0, **fields) -> Outfit:
    fields.setdefault("id", uuid4())
    fields.setdefault("source", OutfitSource.manual)
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        created_at=CREATED + timedelta(days=day),
        items=[
            OutfitItem(item_id=item.id, position=position) for position, item in enumerate(items)
        ],
        **fields,
    )
    db_session.add(outfit)
    await db_session.flush()
    return outfit


@pytest.fixture
def storage(tmp_path) -> Path:
    return tmp_path


def _file(storage, path, content=b"photo") -> Path:
    target = storage / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _step(run) -> Step:
    return Step("test", "test step", run)


async def _migrate(async_engine, *, apply=True, steps=STEPS[:1], **options):
    return await run_migration(async_engine, apply=apply, steps=steps, **options)


async def _mapping(db_session) -> dict:
    rows = await db_session.execute(
        select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id, OutfitIdMap.reason)
    )
    return {old: (new, reason) for old, new, reason in rows.tuples()}


async def _column(db_session, column) -> dict:
    return dict((await db_session.execute(select(Outfit.id, column))).tuples().all())


async def _tables(async_engine) -> dict[str, list[str]]:
    """Every row of every table, read on a connection of its own."""
    async with async_engine.connect() as connection:
        names = await connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        )
        return {
            name: list(
                await connection.scalars(
                    text(f'SELECT to_jsonb(entry)::text FROM "{name}" AS entry ORDER BY 1')
                )
            )
            for name in names.all()
        }


def _inspiration(**fields) -> dict:
    return {"source": OutfitSource.external, "ai_raw_response": {"inspiration": PAYLOAD}, **fields}


async def test_lookbook_outfit_and_worn_copy_share_a_group(async_engine, db_session):
    user = await _user(db_session)
    shirt = await _item(db_session, user)
    trousers = await _item(db_session, user, "pants")
    lookbook = await _outfit(db_session, user, [shirt, trousers])
    worn = await _outfit(
        db_session, user, [trousers, shirt], day=3, cloned_from_outfit_id=lookbook.id
    )
    await db_session.commit()

    await _migrate(async_engine)

    assert await _mapping(db_session) == {
        lookbook.id: (lookbook.id, "survivor"),
        worn.id: (lookbook.id, "merged"),
    }


async def test_item_less_outfits_are_each_their_own_group(async_engine, db_session):
    user = await _user(db_session)
    first = await _outfit(db_session, user)
    second = await _outfit(db_session, user, day=1)
    await db_session.commit()

    report = await _migrate(async_engine)

    assert await _mapping(db_session) == {
        first.id: (first.id, "single"),
        second.id: (second.id, "single"),
    }
    assert await _column(db_session, Outfit.identity_key) == {
        first.id: str(first.id),
        second.id: str(second.id),
    }
    assert [entry["outfit_id"] for entry in report["conflicts"]["no_items"]] == sorted(
        [str(first.id), str(second.id)]
    )


async def test_every_outfit_is_mapped_and_only_survivors_and_singles_are_keyed(
    async_engine, db_session
):
    user = await _user(db_session)
    other = await _user(db_session)
    shirt = await _item(db_session, user)
    theirs = await _item(db_session, other)
    survivor = await _outfit(db_session, user, [shirt])
    merged = await _outfit(db_session, user, [shirt], day=1)
    single = await _outfit(db_session, other, [theirs])
    await db_session.commit()

    report = await _migrate(async_engine)

    assert await _mapping(db_session) == {
        survivor.id: (survivor.id, "survivor"),
        merged.id: (survivor.id, "merged"),
        single.id: (single.id, "single"),
    }
    assert await _column(db_session, Outfit.identity_key) == {
        survivor.id: str(shirt.id),
        merged.id: None,
        single.id: str(theirs.id),
    }
    assert report["counts"]["outfits"] == 3
    assert report["counts"]["groups"] == 2
    assert report["counts"]["merged"] == 1
    assert {group["survivor_id"]: group["member_ids"] for group in report["groups"]} == {
        str(survivor.id): [str(survivor.id), str(merged.id)],
        str(single.id): [str(single.id)],
    }
    assert json.loads(json.dumps(report)) == report
    assert await db_session.scalar(select(OutfitIdMap.merged_payload).limit(1)) is None
    merged_payloads = text("SELECT count(*) FROM outfit_id_map WHERE merged_payload IS NOT NULL")
    assert await db_session.scalar(merged_payloads) == 0


async def test_a_created_at_tie_goes_to_the_lowest_id(async_engine, db_session):
    user = await _user(db_session)
    shirt = await _item(db_session, user)
    low, high = sorted([uuid4(), uuid4()])
    await _outfit(db_session, user, [shirt], id=high)
    await _outfit(db_session, user, [shirt], id=low)
    await db_session.commit()

    await _migrate(async_engine)

    assert await _mapping(db_session) == {low: (low, "survivor"), high: (low, "merged")}


@pytest.mark.parametrize(
    ("identity_types", "merged"),
    [(None, True), ({"socks": True}, False)],
    ids=["no_preferences_row", "socks_count"],
)
async def test_the_users_identity_types_decide_the_group(
    async_engine, db_session, identity_types, merged
):
    user = await _user(db_session)
    if identity_types is not None:
        db_session.add(UserPreference(user_id=user.id, outfit_identity_types=identity_types))
    shirt = await _item(db_session, user)
    socks = await _item(db_session, user, "socks")
    plain = await _outfit(db_session, user, [shirt])
    with_socks = await _outfit(db_session, user, [shirt, socks], day=1)
    await db_session.commit()

    report = await _migrate(async_engine)

    survivor = plain.id if merged else with_socks.id
    assert (await _mapping(db_session))[with_socks.id][0] == survivor
    differences = report["conflicts"]["different_ride_along_pieces"]
    assert [entry["pieces"] for entry in differences] == (
        [{str(plain.id): [], str(with_socks.id): [str(socks.id)]}] if merged else []
    )


async def test_keys_match_the_live_key_function(async_engine, db_session):
    user = await _user(db_session)
    db_session.add(
        UserPreference(user_id=user.id, outfit_identity_types={"socks": "yes", "belt": True})
    )
    archived = await _item(db_session, user, is_archived=True)
    socks = await _item(db_session, user, "socks")
    belt = await _item(db_session, user, "belt")
    outfit = await _outfit(db_session, user, [archived, socks, belt])
    ride_along_only = await _outfit(db_session, user, [socks])
    await db_session.commit()

    await _migrate(async_engine)

    keys = await _column(db_session, Outfit.identity_key)
    for keyed, items in ((outfit, [archived, socks, belt]), (ride_along_only, [socks])):
        live = await SuggestionService(db_session).identity_key_for_items(
            user.id, [item.id for item in items], keyed.id
        )
        assert keys[keyed.id] == live
    assert keys[outfit.id] == ",".join(sorted([str(archived.id), str(belt.id)]))


async def test_only_the_owners_items_count(async_engine, db_session):
    user = await _user(db_session)
    other = await _user(db_session)
    shirt = await _item(db_session, user)
    foreign = await _item(db_session, other, "pants")
    own = await _outfit(db_session, user, [shirt])
    mixed = await _outfit(db_session, user, [shirt, foreign], day=1)
    all_foreign = await _outfit(db_session, user, [foreign], day=2)
    await db_session.commit()

    report = await _migrate(async_engine)

    mapping = await _mapping(db_session)
    assert mapping[mixed.id] == (own.id, "merged")
    assert mapping[all_foreign.id] == (all_foreign.id, "single")
    assert {
        entry["outfit_id"]: entry["item_ids"] for entry in report["conflicts"]["foreign_items"]
    } == {str(mixed.id): [str(foreign.id)], str(all_foreign.id): [str(foreign.id)]}
    assert [entry["outfit_id"] for entry in report["conflicts"]["no_items"]] == [
        str(all_foreign.id)
    ]


async def test_changed_and_merged_away_stored_keys_are_reported(async_engine, db_session):
    user = await _user(db_session)
    shirt = await _item(db_session, user)
    survivor = await _outfit(db_session, user, [shirt], identity_key="stale")
    merged = await _outfit(db_session, user, [shirt], day=1, identity_key=str(shirt.id))
    await db_session.commit()

    report = await _migrate(async_engine)

    assert [
        (entry["outfit_id"], entry["from"], entry["to"])
        for entry in report["conflicts"]["key_changed"]
    ] == [(str(survivor.id), "stale", str(shirt.id))]
    assert [entry["stored_keys"] for entry in report["merged_key_holders"]] == [
        {str(merged.id): str(shirt.id)}
    ]


async def test_an_inspiration_image_path_is_copied_to_the_explicit_field(
    async_engine, db_session, storage
):
    user = await _user(db_session)
    look = await _outfit(db_session, user, **_inspiration())
    path = f"inspiration/{user.id}/{look.id}.jpg"
    _file(storage, path)
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    assert await _column(db_session, Outfit.image_path) == {look.id: path}
    assert report["conflicts"]["missing_file"] == []


async def test_a_missing_inspiration_file_is_reported_not_an_error(
    async_engine, db_session, storage
):
    user = await _user(db_session)
    look = await _outfit(db_session, user, **_inspiration())
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    path = f"inspiration/{user.id}/{look.id}.jpg"
    assert [entry["path"] for entry in report["conflicts"]["missing_file"]] == [path]
    assert await _column(db_session, Outfit.image_path) == {look.id: path}
    assert list(storage.iterdir()) == []


async def test_a_newer_imports_file_on_a_legacy_outfit_is_left_alone(
    async_engine, db_session, storage
):
    user = await _user(db_session)
    newer_id = uuid4()
    newer_path = f"inspiration/{user.id}/{newer_id}.jpg"
    look = await _outfit(db_session, user, **_inspiration(image_path=newer_path))
    own_path = f"inspiration/{user.id}/{look.id}.jpg"
    db_session.add(
        InspirationImport(
            id=newer_id,
            user_id=user.id,
            outfit_id=look.id,
            payload={"newer": True},
            image_path=newer_path,
        )
    )
    own_file = _file(storage, own_path, b"original")
    newer_file = _file(storage, newer_path, b"newer")
    await db_session.commit()

    await _migrate(async_engine, storage_root=storage)

    assert await _column(db_session, Outfit.image_path) == {look.id: newer_path}
    rows = await db_session.execute(
        select(InspirationImport.id, InspirationImport.image_path, InspirationImport.payload)
    )
    assert {row.id: (row.image_path, row.payload) for row in rows} == {
        look.id: (own_path, PAYLOAD),
        newer_id: (newer_path, {"newer": True}),
    }
    assert own_file.read_bytes() == b"original"
    assert newer_file.read_bytes() == b"newer"


async def test_a_merged_inspiration_keeps_its_own_import_row(async_engine, db_session, storage):
    user = await _user(db_session)
    shirt = await _item(db_session, user)
    survivor = await _outfit(db_session, user, [shirt])
    look = await _outfit(db_session, user, [shirt], day=2, **_inspiration())
    existing_id, unlinked_id = uuid4(), uuid4()
    db_session.add_all(
        [
            InspirationImport(
                id=existing_id,
                user_id=user.id,
                outfit_id=look.id,
                payload={"kept": True},
                image_path="kept.jpg",
            ),
            InspirationImport(id=unlinked_id, user_id=user.id, payload={}, image_path="loose.jpg"),
        ]
    )
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    rows = await db_session.execute(
        select(
            InspirationImport.id,
            InspirationImport.outfit_id,
            InspirationImport.payload,
            InspirationImport.image_path,
            InspirationImport.created_at,
        )
    )
    imports = {row.id: tuple(row)[1:] for row in rows}
    assert imports[look.id] == (
        survivor.id,
        PAYLOAD,
        f"inspiration/{user.id}/{look.id}.jpg",
        CREATED + timedelta(days=2),
    )
    assert imports[existing_id][:3] == (survivor.id, {"kept": True}, "kept.jpg")
    assert imports[unlinked_id][:3] == (None, {}, "loose.jpg")
    assert [entry["import_id"] for entry in report["unlinked_imports"]] == [str(unlinked_id)]
    assert report["counts"]["imports_created"] == 1
    assert report["counts"]["imports_repointed"] == 1


async def test_a_payload_that_is_not_an_object_gets_no_import_row(
    async_engine, db_session, storage
):
    user = await _user(db_session)
    look = await _outfit(db_session, user, ai_raw_response={"inspiration": ["not", "an object"]})
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    assert [entry["outfit_id"] for entry in report["conflicts"]["malformed_payload"]] == [
        str(look.id)
    ]
    assert await db_session.scalar(select(func.count()).select_from(InspirationImport)) == 0


async def test_updated_at_does_not_move(async_engine, db_session, storage):
    user = await _user(db_session)
    shirt = await _item(db_session, user)
    backdated = CREATED - timedelta(days=30)
    first = await _outfit(db_session, user, [shirt], updated_at=backdated)
    second = await _outfit(db_session, user, [shirt], day=1, updated_at=backdated, **_inspiration())
    await db_session.commit()

    await _migrate(async_engine, storage_root=storage)

    assert await _column(db_session, Outfit.updated_at) == {
        first.id: backdated,
        second.id: backdated,
    }
    await db_session.execute(update(Outfit).where(Outfit.id == first.id).values(notes="edited"))
    assert (await _column(db_session, Outfit.updated_at))[first.id] > backdated


async def _seed_merge_with_inspiration(db_session) -> None:
    user = await _user(db_session)
    shirt = await _item(db_session, user)
    await _outfit(db_session, user, [shirt])
    await _outfit(db_session, user, [shirt], day=1, identity_key="stale", **_inspiration())
    await db_session.commit()


async def test_a_dry_run_changes_no_table(async_engine, db_session, storage):
    await _seed_merge_with_inspiration(db_session)
    before = await _tables(async_engine)

    report = await _migrate(async_engine, apply=False, storage_root=storage)

    assert await _tables(async_engine) == before
    assert report["mode"] == "dry_run"
    assert report["counts"]["merged"] == 1
    assert report["counts"]["imports_created"] == 1
    assert report["steps_run"] == ["4.1"]


async def test_a_dry_run_stops_at_the_first_step_not_built(async_engine):
    async def unreachable(_context):
        raise AssertionError("ran past a missing step")

    steps = (STEPS[0], Step("4.2", "not built"), _step(unreachable))

    report = await _migrate(async_engine, apply=False, steps=steps)

    assert report["steps_run"] == ["4.1"]
    assert report["steps_missing"] == ["4.2"]


async def test_a_failure_after_the_step_rolls_everything_back(async_engine, db_session, storage):
    await _seed_merge_with_inspiration(db_session)
    before = await _tables(async_engine)

    async def fail(_context):
        raise ValueError("injected")

    with pytest.raises(ValueError, match="injected"):
        await _migrate(async_engine, steps=(STEPS[0], _step(fail)), storage_root=storage)

    assert await _tables(async_engine) == before


async def test_apply_refuses_and_names_every_missing_step(async_engine):
    with pytest.raises(MigrationRefusedError) as refusal:
        await run_migration(async_engine, apply=True)

    for task in ("4.2", "4.3", "4.4", "4.5", "4.6"):
        assert task in str(refusal.value)
    assert "4.1" not in str(refusal.value)


async def test_a_step_runs_under_a_lock_timeout(async_engine):
    seen = []

    async def look(context):
        seen.append(await context.session.scalar(text("SHOW lock_timeout")))

    await _migrate(async_engine, steps=(_step(look),))

    assert seen == ["10s"]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (
            lambda user: OutfitMigrationRun(started_at=CREATED, finished_at=CREATED, report={}),
            "already finished",
        ),
        (
            lambda user: OutfitIdMap(old_outfit_id=uuid4(), new_outfit_id=uuid4(), user_id=user.id),
            "outfit_id_map is not empty",
        ),
    ],
    ids=["finished_run", "mapped"],
)
@pytest.mark.parametrize("apply", [False, True], ids=["dry_run", "apply"])
async def test_a_run_is_refused_after_an_earlier_one(async_engine, db_session, apply, row, message):
    user = await _user(db_session)
    db_session.add(row(user))
    await db_session.commit()

    with pytest.raises(MigrationRefusedError, match=message):
        await _migrate(async_engine, apply=apply)


@pytest.mark.parametrize("apply", [False, True], ids=["dry_run", "apply"])
async def test_a_broken_deferred_reference_fails_the_run(async_engine, db_session, apply):
    user = await _user(db_session)
    await db_session.commit()

    async def break_reference(context):
        context.session.add(OutfitWear(outfit_id=uuid4(), user_id=user.id, local_date=date.min))

    with pytest.raises(IntegrityError, match="fk_outfit_wears_outfit_id"):
        await _migrate(async_engine, apply=apply, steps=(_step(break_reference),))


@pytest.mark.parametrize("ending", ["commit", "rollback"])
async def test_a_step_cannot_end_the_transaction(async_engine, db_session, ending):
    user = await _user(db_session)
    await db_session.commit()
    before = await _tables(async_engine)

    async def end_early(context):
        context.session.add(UserPreference(user_id=user.id))
        await context.session.flush()
        await getattr(context.session, ending)()

    with pytest.raises(RuntimeError, match="must not"):
        await _migrate(async_engine, steps=(_step(end_early),))

    assert await _tables(async_engine) == before


@pytest.mark.parametrize(
    "model", [Outfit, OutfitPreview, PreviewFeedback, PreviewPhoto, User], ids=lambda m: m.__name__
)
async def test_a_step_cannot_delete_through_the_orm(async_engine, db_session, storage_root, model):
    user = await _user(db_session)
    selfie = _file(Path(storage_root), f"{user.id}/selfie.jpg")
    paths = {"front": f"{user.id}/selfie.jpg"}
    outfit = await _outfit(db_session, user, selfie_paths=paths)
    records = {
        Outfit: outfit,
        User: user,
        OutfitPreview: OutfitPreview(outfit_id=outfit.id, user_id=user.id, paths=paths),
        PreviewPhoto: PreviewPhoto(user_id=user.id, paths=paths),
        PreviewFeedback: PreviewFeedback(
            user_id=user.id, outfit_id=outfit.id, kind="comment", note="kept", paths=paths
        ),
    }
    db_session.add_all(records.values())
    await db_session.commit()
    before = await _tables(async_engine)
    identity = inspect(records[model]).identity

    async def delete(context):
        await context.session.delete(await context.session.get(model, identity))

    with pytest.raises(RuntimeError, match="must not delete"):
        await _migrate(async_engine, steps=(_step(delete),))

    assert await _tables(async_engine) == before
    assert selfie.is_file()


def test_the_command_refuses_to_apply_before_opening_a_session(monkeypatch, capsys):
    engine = Mock(dispose=AsyncMock())
    monkeypatch.setattr(migrate_outfits, "engine", engine)
    monkeypatch.setattr(sys, "argv", ["migrate_outfits", "--apply"])

    assert migrate_outfits.main() == 1

    assert "4.2" in capsys.readouterr().err
    assert engine.connect.call_count == 0


@pytest.mark.parametrize("arguments", [["--steps", "4.1"], ["--step=4.1"]])
def test_the_command_takes_no_step_list(monkeypatch, arguments):
    monkeypatch.setattr(sys, "argv", ["migrate_outfits", *arguments])

    with pytest.raises(SystemExit) as exit_info:
        migrate_outfits.main()

    assert exit_info.value.code == 2


async def test_the_command_is_a_dry_run_by_default(db_session):
    await _seed_merge_with_inspiration(db_session)

    completed = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.cli.migrate_outfits"],
        env=migration_environment(),
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["mode"] == "dry_run"
    assert await _mapping(db_session) == {}
