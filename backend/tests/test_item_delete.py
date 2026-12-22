"""Deleting an item: archive only once it was worn or rated, else re-key its outfits (WAR-24)."""

from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitSuggestion
from app.models.preview import OutfitPreview
from app.services.item_service import ItemService
from tests.outfit_migration_helpers import write_file
from tests.test_outfit_merge_service import closet, outfit, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required

ITEMS = "/api/v1/items"


def key_of(*items):
    return ",".join(sorted(str(item.id) for item in items))


async def keyed(db, user, items, **fields):
    """An outfit whose key matches its pieces."""
    outfit_id = await outfit(db, user, items, **fields)
    row = await db.get(Outfit, outfit_id)
    row.identity_key = key_of(*items)
    await db.flush()
    return outfit_id


async def snapshot(db, user_id):
    """Columns only, so a row another session changed is read as it is now."""
    outfits = await db.execute(
        select(Outfit.id, Outfit.identity_key).where(Outfit.user_id == user_id)
    )
    links = await db.execute(
        select(OutfitItem.outfit_id, OutfitItem.item_id)
        .join(Outfit, Outfit.id == OutfitItem.outfit_id)
        .where(Outfit.user_id == user_id)
    )
    items = await db.scalars(select(ClothingItem.id).where(ClothingItem.user_id == user_id))
    return sorted(map(tuple, outfits)), sorted(map(tuple, links)), sorted(items)


async def refused(client, auth_headers, db, user, item_id, reasons):
    user_id = user.id
    before = await snapshot(db, user_id)
    response = await client.delete(f"{ITEMS}/{item_id}", headers=auth_headers)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert (detail["error_code"], detail["reasons"]) == ("ITEM_ARCHIVE_ONLY", reasons)
    assert await snapshot(db, user_id) == before


async def test_deleting_an_item_that_is_in_a_wear_is_refused_and_changes_nothing(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    outfit_id = await keyed(db_session, test_user, [shirt, pants])
    await wear(db_session, test_user, outfit_id, [shirt, pants])
    shirt_id = shirt.id
    await db_session.commit()

    await refused(client, auth_headers, db_session, test_user, shirt_id, ["worn"])


async def test_an_item_worn_only_as_a_logged_item_is_refused(
    client, auth_headers, db_session, test_user
):
    (shirt,) = await closet(db_session, test_user, "shirt")
    db_session.add(ItemHistory(item_id=shirt.id, worn_at=date(2026, 3, 10)))
    shirt_id = shirt.id
    await db_session.commit()

    await refused(client, auth_headers, db_session, test_user, shirt_id, ["worn"])


async def test_deleting_an_item_of_a_rated_outfit_is_refused(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    await keyed(db_session, test_user, [shirt, pants], rating=2)
    shirt_id = shirt.id
    await db_session.commit()

    await refused(client, auth_headers, db_session, test_user, shirt_id, ["rated_outfit"])


async def current_keys(db, user_id):
    found = await db.execute(
        select(Outfit.id, Outfit.identity_key).where(Outfit.user_id == user_id)
    )
    return dict(found.all())


async def delete(client, auth_headers, item_id):
    response = await client.delete(f"{ITEMS}/{item_id}", headers=auth_headers)
    assert response.status_code == 204, response.text


async def test_a_family_rating_alone_does_not_refuse(client, auth_headers, db_session, test_user):
    shirt, pants = await closet(db_session, test_user)
    outfit_id = await keyed(db_session, test_user, [shirt, pants])
    db_session.add(FamilyOutfitRating(outfit_id=outfit_id, user_id=test_user.id, rating=5))
    shirt_id, pants_id, user_id = shirt.id, pants.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    assert await current_keys(db_session, user_id) == {outfit_id: str(pants_id)}


async def test_an_unused_item_rekeys_its_unworn_outfit_and_drops_its_preview(
    client, auth_headers, db_session, test_user, storage_root
):
    shirt, pants = await closet(db_session, test_user)
    outfit_id = await keyed(
        db_session,
        test_user,
        [shirt, pants],
        never_at=datetime(2026, 3, 1, tzinfo=UTC),
        card_image_choice="preview",
    )
    paths = {"front": f"{test_user.id}/previews/{uuid4().hex}.jpg"}
    write_file(Path(storage_root), paths["front"])
    db_session.add(OutfitPreview(outfit_id=outfit_id, user_id=test_user.id, paths=paths))
    shirt_id, pants_id, user_id = shirt.id, pants.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    assert await current_keys(db_session, user_id) == {outfit_id: str(pants_id)}
    row = await db_session.get(Outfit, outfit_id, populate_existing=True)
    assert (row.never_at, row.card_image_choice) == (None, "automatic")
    assert await db_session.get(OutfitPreview, outfit_id, populate_existing=True) is None
    assert not _exists(paths["front"])


def _exists(path):
    return (Path(get_settings().storage_path) / path).exists()


async def test_a_rekeyed_outfit_that_matches_another_merges_into_it(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    mark = datetime(2026, 3, 1, tzinfo=UTC)
    own_mark = datetime(2026, 2, 1, tzinfo=UTC)
    kept = await keyed(db_session, test_user, [pants], name="Kept", day=5, never_at=own_mark)
    shrunk = await keyed(db_session, test_user, [shirt, pants], name="Old", never_at=mark)
    # It draws the shirt, so it must not move to the outfit that survives.
    db_session.add(OutfitPreview(outfit_id=shrunk, user_id=test_user.id, paths={}))
    shirt_id, pants_id, user_id = shirt.id, pants.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    assert await current_keys(db_session, user_id) == {kept: str(pants_id)}
    assert await db_session.get(OutfitPreview, kept, populate_existing=True) is None
    row = await db_session.get(Outfit, kept, populate_existing=True)
    assert (row.name, row.never_at) == ("Kept", mark)
    redirect = await db_session.get(OutfitIdMap, shrunk, populate_existing=True)
    assert redirect.new_outfit_id == kept


async def test_two_outfits_that_become_the_same_end_as_the_older(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    older = await keyed(db_session, test_user, [shirt, pants], day=1)
    # Its own key once the shirt goes, so both end with the same pieces.
    newer = await outfit(db_session, test_user, [pants, shirt], day=2)
    shirt_id, pants_id, user_id = shirt.id, pants.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    assert await current_keys(db_session, user_id) == {older: str(pants_id)}
    redirect = await db_session.get(OutfitIdMap, newer, populate_existing=True)
    assert redirect.new_outfit_id == older


async def test_an_outfit_left_with_no_pieces_goes_with_its_suggestions(
    client, auth_headers, db_session, test_user
):
    (shirt,) = await closet(db_session, test_user, "shirt")
    outfit_id = await keyed(db_session, test_user, [shirt])
    await suggestion(db_session, test_user, outfit_id)
    old_id = uuid4()
    db_session.add(
        OutfitIdMap(
            old_outfit_id=old_id,
            user_id=test_user.id,
            new_outfit_id=outfit_id,
            reason="item_deleted",
        )
    )
    shirt_id, user_id = shirt.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    assert await current_keys(db_session, user_id) == {}
    left = await db_session.scalars(
        select(OutfitSuggestion.id).where(OutfitSuggestion.user_id == user_id)
    )
    assert list(left) == []
    assert await db_session.get(OutfitIdMap, old_id, populate_existing=True) is None


async def test_the_item_leaves_the_proposed_pieces_of_every_suggestion(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    outfit_id = await keyed(db_session, test_user, [pants])
    piece = {"item_id": str(shirt.id), "position": 0, "layer_type": None}
    other = {"item_id": str(pants.id), "position": 1, "layer_type": None}
    ids = {}
    for name, status, proposed in (
        ("open", "suggested", [piece, other]),
        ("emptied", "suggested", [piece]),
        ("answered", "not_today", [piece]),
    ):
        row = OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=outfit_id,
            origin="on_demand",
            suggested_for=date(2026, 3, 10),
            status=status,
            proposed_items=proposed,
            wore_instead_item_ids=[str(shirt.id)],
        )
        db_session.add(row)
        await db_session.flush()
        ids[name] = row.id
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    found = {
        name: await db_session.get(OutfitSuggestion, one, populate_existing=True)
        for name, one in ids.items()
    }
    assert found["open"].proposed_items == [other]
    assert (found["emptied"].status, found["emptied"].proposed_items) == ("expired", [])
    assert found["answered"].status == "not_today"
    assert found["open"].wore_instead_item_ids == [str(shirt_id)]


async def test_a_bulk_delete_reports_all_three_results(client, auth_headers, db_session, test_user):
    unused, worn, broken = await closet(db_session, test_user, "shirt", "pants", "jacket")
    db_session.add(ItemHistory(item_id=worn.id, worn_at=date(2026, 3, 10)))
    unused_id, worn_id, broken_id = unused.id, worn.id, broken.id
    user_id = test_user.id
    await db_session.commit()
    delete_row = ItemService.delete

    async def fail_one(service, item):
        if item.id == broken_id:
            raise RuntimeError("database went away")
        await delete_row(service, item)

    with patch.object(ItemService, "delete", fail_one):
        response = await client.post(
            f"{ITEMS}/bulk/delete",
            headers=auth_headers,
            # The failing item goes first, so the others run on the same session after it.
            json={"item_ids": [str(broken_id), str(worn_id), str(unused_id)]},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted_ids"] == [str(unused_id)]
    assert body["archive_only"] == [{"id": str(worn_id), "reasons": ["worn"]}]
    assert body["failed_ids"] == [str(broken_id)]
    assert (body["deleted"], body["failed"]) == (1, 2)
    left = await db_session.scalars(select(ClothingItem.id).where(ClothingItem.user_id == user_id))
    assert set(left) == {worn_id, broken_id}


async def test_files_stay_when_the_transaction_fails_and_go_when_it_commits(
    client, auth_headers, db_session, test_user, storage_root
):
    shirt, pants = await closet(db_session, test_user)
    shirt.image_path = f"{test_user.id}/{uuid4().hex}.jpg"
    # Another item names the same medium file, so it stays.
    shared = f"{test_user.id}/{uuid4().hex}.jpg"
    shirt.medium_path, pants.medium_path = shared, shared
    own = shirt.image_path
    write_file(Path(storage_root), own)
    write_file(Path(storage_root), shared)
    shirt_id = shirt.id
    await db_session.commit()

    with patch.object(ItemService, "delete", side_effect=RuntimeError("database went away")):
        failed = await client.post(
            f"{ITEMS}/bulk/delete", headers=auth_headers, json={"item_ids": [str(shirt_id)]}
        )
    assert failed.json()["failed_ids"] == [str(shirt_id)]
    assert _exists(own)

    await delete(client, auth_headers, shirt_id)

    assert not _exists(own)
    assert _exists(shared)


async def test_a_piece_left_out_of_a_worn_outfits_wear_is_refused(
    client, auth_headers, db_session, test_user
):
    shirt, socks = await closet(db_session, test_user, "shirt", "socks")
    outfit_id = await keyed(db_session, test_user, [shirt, socks])
    await wear(db_session, test_user, outfit_id, [shirt])
    socks_id = socks.id
    await db_session.commit()

    await refused(client, auth_headers, db_session, test_user, socks_id, ["worn"])


@pytest.mark.parametrize(("gone", "marked"), [("socks", True), ("sneakers", False)])
async def test_a_never_mark_goes_only_when_the_key_changes(
    client, auth_headers, db_session, test_user, gone, marked
):
    items = await closet(db_session, test_user, "shirt", "sneakers", "socks")
    by_type = {item.type: item.id for item in items}
    mark = datetime(2026, 3, 1, tzinfo=UTC)
    # Socks ride along, so the key holds only the other two.
    outfit_id = await outfit(db_session, test_user, items, never_at=mark)
    row = await db_session.get(Outfit, outfit_id)
    row.identity_key = key_of(*items[:2])
    await db_session.commit()

    await delete(client, auth_headers, by_type[gone])

    row = await db_session.get(Outfit, outfit_id, populate_existing=True)
    assert row.never_at == (mark if marked else None)


async def stored(db, user, items, key, **fields):
    """An outfit whose stored key was made under older item types."""
    outfit_id = await outfit(db, user, items, **fields)
    row = await db.get(Outfit, outfit_id)
    row.identity_key = key
    await db.flush()
    return outfit_id


async def test_a_holder_of_an_old_key_does_not_block_another_rekey(
    client, auth_headers, db_session, test_user
):
    extra, pants, liner = await closet(db_session, test_user, "socks", "pants", "socks")
    # Both socks rode along when this one was keyed.
    wide = await stored(db_session, test_user, [extra, pants, liner], key_of(pants), day=1)
    extra_id, pants_id, liner_id, user_id = extra.id, pants.id, liner.id, test_user.id
    await db_session.commit()
    for item_id, kind in ((extra_id, "jacket"), (liner_id, "shirt")):
        edited = await client.patch(f"{ITEMS}/{item_id}", headers=auth_headers, json={"type": kind})
        assert edited.status_code == 200, edited.text
    narrow = await outfit(db_session, test_user, [extra, pants], day=2)
    row = await db_session.get(Outfit, narrow)
    row.identity_key = ",".join(sorted([str(extra_id), str(pants_id)]))
    # A second one with the same remaining pieces makes those two a merge.
    await stored(db_session, test_user, [extra, pants], str(uuid4()), day=3)
    await db_session.commit()

    await delete(client, auth_headers, extra_id)

    assert await current_keys(db_session, user_id) == {
        wide: ",".join(sorted([str(pants_id), str(liner_id)])),
        narrow: str(pants_id),
    }


@pytest.mark.parametrize("shape", ["swap", "chain"])
async def test_holders_can_take_each_others_old_keys(
    client, auth_headers, db_session, test_user, shape
):
    gone, *kept = await closet(db_session, test_user, "shirt", "pants", "jacket", "dress")
    first, second, third = kept
    old = {
        "swap": [str(second.id), str(first.id)],
        "chain": [str(uuid4()), str(first.id), str(second.id)],
    }[shape]
    expected = {}
    for piece, key in zip(kept, old, strict=False):
        expected[await stored(db_session, test_user, [gone, piece], key)] = str(piece.id)
    gone_id, user_id = gone.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, gone_id)

    assert await current_keys(db_session, user_id) == expected


async def test_an_emptied_outfit_holding_a_final_key_goes_first(
    client, auth_headers, db_session, test_user
):
    gone, pants, shoes = await closet(db_session, test_user, "shirt", "pants", "sneakers")
    emptied = await stored(db_session, test_user, [gone], str(pants.id))
    shrunk = await keyed(db_session, test_user, [gone, pants])
    # A merge that has a link to move, after the delete of the emptied outfit.
    kept = await keyed(db_session, test_user, [shoes])
    merged = await keyed(db_session, test_user, [gone, shoes])
    linked = await keyed(db_session, test_user, [pants, shoes], replaces_outfit_id=merged)
    gone_id, pants_id, user_id = gone.id, pants.id, test_user.id
    await db_session.commit()

    await delete(client, auth_headers, gone_id)

    keys = await current_keys(db_session, user_id)
    assert set(keys) == {shrunk, kept, linked}
    assert keys[shrunk] == str(pants_id)
    assert emptied not in keys
    row = await db_session.get(Outfit, linked, populate_existing=True)
    assert row.replaces_outfit_id == kept


async def test_a_single_rekey_keeps_what_the_outfit_holds(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    when = datetime(2026, 3, 2, tzinfo=UTC)
    fields = {
        "name": "Office",
        "notes": "Sleeves are long\n\nTuck it in",
        "rated_at": when,
        "saved_at": when,
        "season": "fall",
    }
    outfit_id = await keyed(db_session, test_user, [shirt, pants], **fields)
    shirt_id, pants_id = shirt.id, pants.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, outfit_id, populate_existing=True)
    assert {name: getattr(row, name) for name in fields} == fields
    assert (row.rating, row.occasion) == (None, "casual")
    assert row.identity_key == str(pants_id)


async def test_a_photo_choice_the_merge_takes_is_kept(client, auth_headers, db_session, test_user):
    shirt, pants = await closet(db_session, test_user)
    older = await keyed(db_session, test_user, [shirt, pants], day=1, card_image_choice="preview")
    await stored(
        db_session,
        test_user,
        [shirt, pants],
        str(uuid4()),
        day=2,
        card_image_choice="photo",
        selfie_paths={"image_path": "a/previews/b.jpg"},
    )
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, older, populate_existing=True)
    assert row.card_image_choice == "photo"


async def test_an_owner_rating_held_only_in_feedback_refuses(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    outfit_id = await keyed(db_session, test_user, [shirt, pants])
    db_session.add(UserFeedback(outfit_id=outfit_id, rating=4))
    shirt_id = shirt.id
    await db_session.commit()

    await refused(client, auth_headers, db_session, test_user, shirt_id, ["rated_outfit"])


async def test_a_repeated_id_in_a_bulk_delete_is_handled_once(
    client, auth_headers, db_session, test_user
):
    (shirt,) = await closet(db_session, test_user, "shirt")
    shirt_id = shirt.id
    await db_session.commit()

    response = await client.post(
        f"{ITEMS}/bulk/delete",
        headers=auth_headers,
        json={"item_ids": [str(shirt_id), str(shirt_id)]},
    )

    body = response.json()
    assert (body["deleted_ids"], body["failed_ids"]) == ([str(shirt_id)], [])
    assert (body["deleted"], body["failed"], body["errors"]) == (1, 0, [])


JSON_COLUMNS = (
    "outfit_response",
    "outfit_source",
    "suggestion_response",
    "suggestion_proposal",
    "import_payload",
    "map_payload",
)


@pytest.mark.parametrize("column", JSON_COLUMNS)
async def test_a_file_a_json_column_names_stays(
    client, auth_headers, db_session, test_user, storage_root, column
):
    shirt, pants = await closet(db_session, test_user)
    path = f"{test_user.id}/{uuid4().hex}.jpg"
    shirt.thumbnail_path = path
    write_file(Path(storage_root), path)
    named = {"items": [{"image_path": path}]}
    outfit_id = await keyed(
        db_session,
        test_user,
        [pants],
        ai_raw_response=named if column == "outfit_response" else None,
        source_payload=named if column == "outfit_source" else None,
    )
    if column.startswith("suggestion"):
        db_session.add(
            OutfitSuggestion(
                user_id=test_user.id,
                outfit_id=outfit_id,
                origin="on_demand",
                suggested_for=date(2026, 3, 10),
                # No writer puts a path in a proposal; guarded so a future one keeps its file.
                proposed_items=[{"item_id": str(pants.id), "position": 0, "image_path": path}]
                if column == "suggestion_proposal"
                else [],
                ai_raw_response=named if column == "suggestion_response" else None,
            )
        )
    elif column == "import_payload":
        db_session.add(
            InspirationImport(
                id=uuid4(),
                user_id=test_user.id,
                image_path=f"inspiration/{test_user.id}/a.jpg",
                payload=named,
            )
        )
    elif column == "map_payload":
        db_session.add(
            OutfitIdMap(
                old_outfit_id=uuid4(),
                user_id=test_user.id,
                new_outfit_id=outfit_id,
                reason="item_deleted",
                merged_payload=named,
            )
        )
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    assert _exists(path)


async def preview_of(db, user, outfit_id):
    """A preview with its file: the merge ignores a preview choice without one."""
    paths = {"front": f"{user.id}/previews/{uuid4().hex}.jpg"}
    write_file(Path(get_settings().storage_path), paths["front"])
    db.add(OutfitPreview(outfit_id=outfit_id, user_id=user.id, paths=paths))


@pytest.mark.parametrize("own", ["automatic", "preview"])
async def test_a_dropped_previews_choice_does_not_reach_the_surviving_outfit(
    client, auth_headers, db_session, test_user, own
):
    shirt, pants = await closet(db_session, test_user)
    kept = await keyed(db_session, test_user, [pants], card_image_choice=own)
    await preview_of(db_session, test_user, kept)
    shrunk = await keyed(db_session, test_user, [shirt, pants], day=5, card_image_choice="preview")
    await preview_of(db_session, test_user, shrunk)
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, kept, populate_existing=True)
    assert row.card_image_choice == own


async def test_resetting_a_preview_choice_does_not_make_that_outfit_the_newest(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    kept = await keyed(db_session, test_user, [pants])
    await keyed(
        db_session,
        test_user,
        [shirt, pants],
        day=1,
        season="winter",
        card_image_choice="preview",
    )
    await stored(db_session, test_user, [shirt, pants], str(uuid4()), day=2, season="summer")
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, kept, populate_existing=True)
    assert row.season == "summer"


async def test_an_outfit_a_merge_leaves_unchanged_keeps_its_time(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    kept = await keyed(db_session, test_user, [pants], day=5)
    await keyed(db_session, test_user, [shirt, pants])
    shirt_id = shirt.id
    await db_session.commit()
    before = (await db_session.get(Outfit, kept, populate_existing=True)).updated_at

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, kept, populate_existing=True)
    assert row.updated_at == before


async def test_a_source_item_that_is_deleted_never_reaches_the_survivor(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    kept = await keyed(db_session, test_user, [pants], day=5)
    await keyed(db_session, test_user, [shirt, pants], source_item_id=shirt.id)
    shirt_id = shirt.id
    await db_session.commit()
    before = (await db_session.get(Outfit, kept, populate_existing=True)).updated_at

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, kept, populate_existing=True)
    assert row.source_item_id is None
    assert row.updated_at == before


@pytest.mark.parametrize(
    ("marked_at", "kept_mark"),
    [(datetime(2030, 1, 1, tzinfo=UTC), True), (datetime(2026, 1, 1, tzinfo=UTC), False)],
    ids=["set-after-the-wear", "set-before-the-wear"],
)
@pytest.mark.parametrize("holder", ["survivor", "folded"])
async def test_the_latest_decision_settles_the_never_mark_of_a_fold(
    client, auth_headers, db_session, test_user, holder, marked_at, kept_mark
):
    shirt, pants = await closet(db_session, test_user)
    survivor_mark = {"never_at": marked_at} if holder == "survivor" else {}
    folded_mark = {"never_at": marked_at} if holder == "folded" else {}
    kept = await keyed(db_session, test_user, [pants], **survivor_mark)
    await wear(db_session, test_user, kept, [pants])
    await keyed(db_session, test_user, [shirt, pants], **folded_mark)
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, kept, populate_existing=True)
    assert row.never_at == (marked_at if kept_mark else None)


async def test_two_outfits_that_shrink_into_each_other_keep_the_newer_mark(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    mark = datetime(2026, 3, 1, tzinfo=UTC)
    older = await keyed(db_session, test_user, [shirt, pants], day=1)
    await outfit(db_session, test_user, [pants, shirt], day=2, never_at=mark)
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, older, populate_existing=True)
    assert row.never_at == mark


async def test_a_marked_survivor_of_two_shrunk_outfits_keeps_its_mark(
    client, auth_headers, db_session, test_user
):
    shirt, pants = await closet(db_session, test_user)
    mark = datetime(2026, 3, 1, tzinfo=UTC)
    older = await keyed(db_session, test_user, [shirt, pants], day=1, never_at=mark)
    await outfit(db_session, test_user, [pants, shirt], day=2)
    shirt_id = shirt.id
    await db_session.commit()

    await delete(client, auth_headers, shirt_id)

    row = await db_session.get(Outfit, older, populate_existing=True)
    assert row.never_at == mark
