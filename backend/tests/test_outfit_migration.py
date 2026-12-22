"""Step 1 of the one-outfit data migration."""

import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitSource
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitSuggestion
from app.models.preference import UserPreference
from app.services.outfit_migration import STEPS, run_migration
from app.services.suggestion_service import SuggestionService
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
    step,
    table_contents,
    write_file,
)

PAYLOAD = {"slots": [], "items": []}


async def _item(db_session, user, kind="shirt", **fields) -> ClothingItem:
    item = ClothingItem(user_id=user.id, type=kind, image_path="item.jpg", **fields)
    db_session.add(item)
    await db_session.flush()
    return item


@pytest.fixture
def storage(tmp_path) -> Path:
    return tmp_path


async def _migrate(async_engine, *, apply=True, steps=STEPS[:1], **options):
    return await run_migration(async_engine, apply=apply, steps=steps, **options)


async def _mapping(db_session) -> dict:
    rows = await db_session.execute(
        select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id, OutfitIdMap.reason)
    )
    return {old: (new, reason) for old, new, reason in rows.tuples()}


async def _column(db_session, column) -> dict:
    return dict((await db_session.execute(select(Outfit.id, column))).tuples().all())


def _inspiration(**fields) -> dict:
    return {"source": OutfitSource.external, "ai_raw_response": {"inspiration": PAYLOAD}, **fields}


async def test_lookbook_outfit_and_worn_copy_share_a_group(async_engine, db_session):
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    trousers = await _item(db_session, user, "pants")
    lookbook = await seed_outfit(db_session, user, [shirt, trousers])
    worn = await seed_outfit(
        db_session, user, [trousers, shirt], day=3, cloned_from_outfit_id=lookbook.id
    )
    await db_session.commit()

    await _migrate(async_engine)

    assert await _mapping(db_session) == {
        lookbook.id: (lookbook.id, "survivor"),
        worn.id: (lookbook.id, "merged"),
    }


async def test_item_less_outfits_are_each_their_own_group(async_engine, db_session):
    user = await seed_user(db_session)
    first = await seed_outfit(db_session, user)
    second = await seed_outfit(db_session, user, day=1)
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
    user = await seed_user(db_session)
    other = await seed_user(db_session)
    shirt = await _item(db_session, user)
    theirs = await _item(db_session, other)
    survivor = await seed_outfit(db_session, user, [shirt])
    merged = await seed_outfit(db_session, user, [shirt], day=1)
    single = await seed_outfit(db_session, other, [theirs])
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
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    low, high = sorted([uuid4(), uuid4()])
    await seed_outfit(db_session, user, [shirt], id=high)
    await seed_outfit(db_session, user, [shirt], id=low)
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
    user = await seed_user(db_session)
    if identity_types is not None:
        db_session.add(UserPreference(user_id=user.id, outfit_identity_types=identity_types))
    shirt = await _item(db_session, user)
    socks = await _item(db_session, user, "socks")
    plain = await seed_outfit(db_session, user, [shirt])
    with_socks = await seed_outfit(db_session, user, [shirt, socks], day=1)
    await db_session.commit()

    report = await _migrate(async_engine)

    survivor = plain.id if merged else with_socks.id
    assert (await _mapping(db_session))[with_socks.id][0] == survivor
    differences = report["conflicts"]["different_ride_along_pieces"]
    assert [entry["pieces"] for entry in differences] == (
        [{str(plain.id): [], str(with_socks.id): [str(socks.id)]}] if merged else []
    )


async def test_keys_match_the_live_key_function(async_engine, db_session):
    user = await seed_user(db_session)
    db_session.add(
        UserPreference(user_id=user.id, outfit_identity_types={"socks": "yes", "belt": True})
    )
    archived = await _item(db_session, user, is_archived=True)
    socks = await _item(db_session, user, "socks")
    belt = await _item(db_session, user, "belt")
    outfit = await seed_outfit(db_session, user, [archived, socks, belt])
    ride_along_only = await seed_outfit(db_session, user, [socks])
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
    user = await seed_user(db_session)
    other = await seed_user(db_session)
    shirt = await _item(db_session, user)
    foreign = await _item(db_session, other, "pants")
    own = await seed_outfit(db_session, user, [shirt])
    mixed = await seed_outfit(db_session, user, [shirt, foreign], day=1)
    all_foreign = await seed_outfit(db_session, user, [foreign], day=2)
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
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    survivor = await seed_outfit(db_session, user, [shirt], identity_key="stale")
    merged = await seed_outfit(db_session, user, [shirt], day=1, identity_key=str(shirt.id))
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
    user = await seed_user(db_session)
    look = await seed_outfit(db_session, user, **_inspiration())
    path = f"inspiration/{user.id}/{look.id}.jpg"
    write_file(storage, path)
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    assert await _column(db_session, Outfit.image_path) == {look.id: path}
    assert report["conflicts"]["missing_file"] == []


async def test_a_missing_inspiration_file_is_reported_not_an_error(
    async_engine, db_session, storage
):
    user = await seed_user(db_session)
    look = await seed_outfit(db_session, user, **_inspiration())
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    path = f"inspiration/{user.id}/{look.id}.jpg"
    assert [entry["path"] for entry in report["conflicts"]["missing_file"]] == [path]
    assert await _column(db_session, Outfit.image_path) == {look.id: path}
    assert list(storage.iterdir()) == []


async def test_a_newer_imports_file_on_a_legacy_outfit_is_left_alone(
    async_engine, db_session, storage
):
    user = await seed_user(db_session)
    newer_id = uuid4()
    newer_path = f"inspiration/{user.id}/{newer_id}.jpg"
    look = await seed_outfit(db_session, user, **_inspiration(image_path=newer_path))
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
    own_file = write_file(storage, own_path, b"original")
    newer_file = write_file(storage, newer_path, b"newer")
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
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    survivor = await seed_outfit(db_session, user, [shirt])
    look = await seed_outfit(db_session, user, [shirt], day=2, **_inspiration())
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
    user = await seed_user(db_session)
    look = await seed_outfit(
        db_session, user, ai_raw_response={"inspiration": ["not", "an object"]}
    )
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    assert [entry["outfit_id"] for entry in report["conflicts"]["malformed_payload"]] == [
        str(look.id)
    ]
    assert report["conflicts"]["missing_file"] == []
    assert await _column(db_session, Outfit.image_path) == {look.id: None}
    assert await db_session.scalar(select(func.count()).select_from(InspirationImport)) == 0


async def test_an_outfit_with_an_import_under_its_own_id_is_left_alone(
    async_engine, db_session, storage
):
    user = await seed_user(db_session)
    look = await seed_outfit(db_session, user, **_inspiration())
    db_session.add(
        InspirationImport(
            id=look.id,
            user_id=user.id,
            outfit_id=look.id,
            payload={"original": True},
            image_path="original.jpg",
        )
    )
    await db_session.commit()

    report = await _migrate(async_engine, storage_root=storage)

    rows = await db_session.execute(
        select(InspirationImport.id, InspirationImport.image_path, InspirationImport.payload)
    )
    assert [tuple(row) for row in rows] == [(look.id, "original.jpg", {"original": True})]
    assert report["counts"]["imports_created"] == 0
    assert report["conflicts"]["missing_file"] == []
    assert await _column(db_session, Outfit.image_path) == {look.id: None}


async def test_a_deleted_legacy_look_stays_deleted_after_the_migration(
    async_engine, db_session, client, test_user, auth_headers, monkeypatch, storage
):
    monkeypatch.setattr(get_settings(), "storage_path", str(storage))
    look = await seed_outfit(
        db_session,
        test_user,
        saved_at=CREATED,
        ai_raw_response={"inspiration": PAYLOAD, "_ai_call_id": None},
        source=OutfitSource.external,
    )
    photo = write_file(storage, f"inspiration/{test_user.id}/{look.id}.jpg")
    await db_session.commit()
    await _migrate(async_engine)
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=look.id,
        suggested_for=CREATED.date(),
        origin="inspiration",
    )
    db_session.add(suggestion)
    await db_session.commit()

    deleted = await client.delete(f"/api/v1/inspiration/{look.id}", headers=auth_headers)
    listed = await client.get("/api/v1/inspiration", headers=auth_headers)
    again = await client.delete(f"/api/v1/inspiration/{look.id}", headers=auth_headers)

    assert deleted.status_code == 204, deleted.text
    assert listed.json() == []
    assert again.status_code == 404, again.text
    assert not photo.exists()
    kept = await db_session.get(Outfit, look.id, populate_existing=True)
    assert kept.saved_at == CREATED
    assert kept.ai_raw_response == {"_ai_call_id": None}
    assert await db_session.get(OutfitSuggestion, suggestion.id) is not None


async def test_updated_at_does_not_move(async_engine, db_session, storage):
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    backdated = CREATED - timedelta(days=30)
    first = await seed_outfit(db_session, user, [shirt], updated_at=backdated)
    second = await seed_outfit(
        db_session, user, [shirt], day=1, updated_at=backdated, **_inspiration()
    )
    await db_session.commit()

    await _migrate(async_engine, storage_root=storage)

    assert await _column(db_session, Outfit.updated_at) == {
        first.id: backdated,
        second.id: backdated,
    }
    # Plain SQL, so only the database trigger can move it.
    await db_session.execute(
        text("UPDATE outfits SET notes = 'edited' WHERE id = :id"), {"id": first.id}
    )
    assert (await _column(db_session, Outfit.updated_at))[first.id] > backdated


async def _seed_merge_with_inspiration(db_session) -> None:
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    await seed_outfit(db_session, user, [shirt])
    await seed_outfit(db_session, user, [shirt], day=1, identity_key="stale", **_inspiration())
    await db_session.commit()


async def test_a_dry_run_changes_no_table(async_engine, db_session, storage):
    await _seed_merge_with_inspiration(db_session)
    before = await table_contents(async_engine)

    report = await _migrate(async_engine, apply=False, storage_root=storage)

    assert await table_contents(async_engine) == before
    assert report["mode"] == "dry_run"
    assert report["counts"]["merged"] == 1
    assert report["counts"]["imports_created"] == 1
    assert report["steps_run"] == ["4.1"]


async def test_a_failure_after_the_step_rolls_everything_back(async_engine, db_session, storage):
    await _seed_merge_with_inspiration(db_session)
    before = await table_contents(async_engine)

    async def fail(_context):
        raise ValueError("injected")

    with pytest.raises(ValueError, match="injected"):
        await _migrate(async_engine, steps=(STEPS[0], step(fail)), storage_root=storage)

    assert await table_contents(async_engine) == before
