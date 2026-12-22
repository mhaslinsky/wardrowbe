from uuid import uuid4

import pytest

from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitPhoto
from app.models.user import User
from app.utils.timezone import get_user_today
from tests.photo_helpers import backend_url
from tests.test_outfit_photos import photo
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_read_api import record, suggest, wardrobe


async def worn_copy(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    today = get_user_today(test_user)
    suggestion = await suggest(db_session, test_user, list(items.values()), today)
    record_id = str(suggestion.outfit_id)
    saved = await client.post(f"/api/v1/outfits/{record_id}/save", headers=auth_headers)
    assert saved.status_code == 200, saved.text
    worn = await client.post(
        f"/api/v1/outfits/{record_id}/wear-today",
        json={"scheduled_for": today.isoformat()},
        headers=auth_headers,
    )
    assert worn.status_code == 200, worn.text
    assert worn.json()["id"] != record_id
    return record_id, worn.json()["id"], items


async def upload(client, auth_headers, outfit_id):
    response = await client.put(
        f"/api/v1/outfits/{outfit_id}/photo", headers=auth_headers, files=photo()
    )
    assert response.status_code == 200, response.text
    return response.json()["selfie_photo"]["image_url"]


async def shown(client, auth_headers, outfit_id):
    body = await record(client, auth_headers, outfit_id)
    under_wear = [entry["urls"]["image_url"] for wear in body["wears"] for entry in wear["photos"]]
    return under_wear, [entry["urls"]["image_url"] for entry in body["photos"]]


async def card(client, auth_headers, outfit_id):
    response = await client.get(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_photo_added_on_a_copy_is_on_its_records_wear(
    client, db_session, test_user, auth_headers
):
    record_id, copy_id, _ = await worn_copy(client, db_session, test_user, auth_headers)
    url = await upload(client, auth_headers, copy_id)

    assert await shown(client, auth_headers, record_id) == ([url], [])
    assert (await card(client, auth_headers, copy_id))["selfie_photo"]["image_url"] == url
    listed = await client.get("/api/v1/outfit-records", headers=auth_headers)
    assert listed.json()["outfits"][0]["card_image_url"]

    replaced = await upload(client, auth_headers, copy_id)
    assert await shown(client, auth_headers, record_id) == ([replaced], [])

    removed = await client.delete(f"/api/v1/outfits/{copy_id}/photo", headers=auth_headers)
    assert removed.status_code == 204
    assert await shown(client, auth_headers, record_id) == ([], [])
    assert (await client.get(backend_url(replaced), headers=auth_headers)).status_code == 404


async def test_the_record_page_removes_a_copys_photo(client, db_session, test_user, auth_headers):
    record_id, copy_id, _ = await worn_copy(client, db_session, test_user, auth_headers)
    url = await upload(client, auth_headers, copy_id)
    body = await record(client, auth_headers, record_id)
    (entry,) = body["wears"][0]["photos"]

    removed = await client.delete(
        f"/api/v1/outfits/{record_id}/photo",
        params={"photo_id": entry["id"]},
        headers=auth_headers,
    )
    assert removed.status_code == 204, removed.text
    assert await shown(client, auth_headers, record_id) == ([], [])
    assert (await card(client, auth_headers, copy_id))["selfie_photo"] is None
    assert (await client.get(backend_url(url), headers=auth_headers)).status_code == 404
    again = await client.delete(
        f"/api/v1/outfits/{record_id}/photo",
        params={"photo_id": entry["id"]},
        headers=auth_headers,
    )
    assert again.status_code == 404


async def test_a_photo_already_stored_on_a_copy_is_read_on_its_wear(
    client, db_session, test_user, auth_headers
):
    record_id, copy_id, items = await worn_copy(client, db_session, test_user, auth_headers)
    stored = {"image_path": f"{test_user.id}/previews/{uuid4().hex}.jpg"}
    planned = Outfit(user_id=test_user.id, occasion="casual")
    planned.items = [
        OutfitItem(item_id=item.id, position=position)
        for position, item in enumerate(items.values())
    ]
    db_session.add(planned)
    await db_session.flush()
    loose = {"image_path": f"{test_user.id}/previews/{uuid4().hex}.jpg"}
    db_session.add_all(
        [
            OutfitPhoto(outfit_id=copy_id, user_id=test_user.id, paths=stored),
            OutfitPhoto(outfit_id=planned.id, user_id=test_user.id, paths=loose),
        ]
    )
    await db_session.commit()

    under_wear, on_outfit = await shown(client, auth_headers, record_id)
    assert [url.rsplit("/", 1)[1] for url in under_wear] == [stored["image_path"].rsplit("/", 1)[1]]
    assert [url.rsplit("/", 1)[1] for url in on_outfit] == [loose["image_path"].rsplit("/", 1)[1]]


@pytest.mark.usefixtures("before_cutover")
async def test_deleting_a_planned_copy_keeps_the_photo_on_its_record(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    suggestion = await suggest(
        db_session, test_user, list(items.values()), get_user_today(test_user)
    )
    planned = Outfit(user_id=test_user.id, occasion="casual")
    planned.items = [
        OutfitItem(item_id=item.id, position=position)
        for position, item in enumerate(items.values())
    ]
    db_session.add(planned)
    await db_session.commit()
    url = await upload(client, auth_headers, planned.id)

    deleted = await client.delete(f"/api/v1/outfits/{planned.id}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert await shown(client, auth_headers, suggestion.outfit_id) == ([], [url])
    assert (await client.get(backend_url(url), headers=auth_headers)).status_code == 200


def stored_paths(setup):
    name = f"{uuid4().hex}.jpg"
    setup["folder"].mkdir(parents=True, exist_ok=True)
    (setup["folder"] / name).write_bytes(b"photo")
    return {"image_path": f"{setup['user']}/previews/{name}"}


async def delete_photo(client, auth_headers, outfit_id, photo_id):
    return await client.delete(
        f"/api/v1/outfits/{outfit_id}/photo", params={"photo_id": photo_id}, headers=auth_headers
    )


async def test_a_file_another_row_names_survives_the_delete(
    client, db_session, test_user, auth_headers, preview_setup
):
    paths = stored_paths(preview_setup)
    mine = Outfit(user_id=test_user.id, occasion="casual", selfie_paths=paths)
    other = Outfit(user_id=test_user.id, occasion="casual", selfie_paths=paths)
    db_session.add_all([mine, other])
    await db_session.flush()
    for outfit in (mine, other):
        outfit.identity_key = str(outfit.id)
    rows = [
        OutfitPhoto(outfit_id=outfit.id, user_id=test_user.id, paths=paths)
        for outfit in (mine, other)
    ]
    db_session.add_all(rows)
    await db_session.commit()
    file = preview_setup["folder"] / paths["image_path"].rsplit("/", 1)[1]

    assert (await delete_photo(client, auth_headers, mine.id, rows[0].id)).status_code == 204
    assert file.exists()
    await db_session.refresh(mine)
    await db_session.refresh(other)
    assert (mine.selfie_paths, other.selfie_paths) == (None, paths)
    assert (await shown(client, auth_headers, other.id))[1]

    assert (await delete_photo(client, auth_headers, other.id, rows[1].id)).status_code == 204
    assert not file.exists()


async def test_delete_by_photo_id_is_limited_to_the_outfit_and_its_copies(
    client, db_session, test_user, auth_headers, preview_setup
):
    record_id, copy_id, _ = await worn_copy(client, db_session, test_user, auth_headers)
    unrelated = Outfit(user_id=test_user.id, occasion="casual")
    stranger = User(
        id=uuid4(),
        external_id=f"stranger-{uuid4()}",
        email=f"{uuid4()}@example.com",
        display_name="Stranger",
    )
    db_session.add_all([unrelated, stranger])
    await db_session.flush()
    theirs = Outfit(user_id=stranger.id, occasion="casual")
    db_session.add(theirs)
    await db_session.flush()
    on_copy, elsewhere, hidden = (
        OutfitPhoto(outfit_id=outfit_id, user_id=user_id, paths=stored_paths(preview_setup))
        for outfit_id, user_id in (
            (copy_id, test_user.id),
            (unrelated.id, test_user.id),
            (theirs.id, stranger.id),
        )
    )
    db_session.add_all([on_copy, elsewhere, hidden])
    await db_session.commit()

    for photo_id in (elsewhere.id, hidden.id):
        assert (await delete_photo(client, auth_headers, record_id, photo_id)).status_code == 404
    assert (await delete_photo(client, auth_headers, record_id, on_copy.id)).status_code == 204
    assert await shown(client, auth_headers, record_id) == ([], [])
