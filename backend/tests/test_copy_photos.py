from uuid import UUID, uuid4

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitPhoto
from app.models.user import User
from app.utils.timezone import get_user_today
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_read_api import record, suggest, wardrobe


async def shown(client, auth_headers, outfit_id):
    body = await record(client, auth_headers, outfit_id)
    under_wear = [entry["urls"]["image_url"] for wear in body["wears"] for entry in wear["photos"]]
    return under_wear, [entry["urls"]["image_url"] for entry in body["photos"]]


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


async def test_delete_by_photo_id_is_limited_to_the_outfit(
    client, db_session, test_user, auth_headers, preview_setup
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    today = get_user_today(test_user)
    record_id = str((await suggest(db_session, test_user, list(items.values()), today)).outfit_id)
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
    own, elsewhere, hidden = (
        OutfitPhoto(outfit_id=outfit_id, user_id=user_id, paths=stored_paths(preview_setup))
        for outfit_id, user_id in (
            (UUID(record_id), test_user.id),
            (unrelated.id, test_user.id),
            (theirs.id, stranger.id),
        )
    )
    db_session.add_all([own, elsewhere, hidden])
    await db_session.commit()

    for photo_id in (elsewhere.id, hidden.id):
        assert (await delete_photo(client, auth_headers, record_id, photo_id)).status_code == 404
    assert (await delete_photo(client, auth_headers, record_id, own.id)).status_code == 204
    assert await shown(client, auth_headers, record_id) == ([], [])
