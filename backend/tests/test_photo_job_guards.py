import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.user import User
from app.services.image_service import ImageService
from tests.image_job_helpers import queue_for_worker
from tests.test_image_undo_replace import _jpeg_bytes, _make_item, _remove_background


async def _paths(db_session: AsyncSession, item_id) -> dict[str, str | None]:
    row = (
        await db_session.execute(
            select(
                ClothingItem.image_path,
                ClothingItem.medium_path,
                ClothingItem.thumbnail_path,
                ClothingItem.original_image_path,
            ).where(ClothingItem.id == item_id)
        )
    ).one()
    return row._asdict()


@pytest.mark.parametrize("kind", ["rotate", "background_removal"])
@pytest.mark.parametrize("action", ["rotate", "restore-original"])
async def test_photo_change_is_refused_while_an_image_job_runs(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    test_user: User,
    kind: str,
    action: str,
):
    item = await _make_item(db_session, test_user)
    await _remove_background(client, auth_headers, db_session, item.id)
    await queue_for_worker(db_session, item.id, kind)
    before = await _paths(db_session, item.id)

    response = await client.post(f"/api/v1/items/{item.id}/{action}", headers=auth_headers)

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Item has a background job in progress"
    assert await _paths(db_session, item.id) == before
    for path in before.values():
        assert ImageService().get_image_path(path).exists(), path


def _stored_files() -> set:
    root = ImageService().storage_path
    return {path for path in root.rglob("*") if path.is_file()}


@pytest.mark.parametrize("kind", ["rotate", "background_removal"])
async def test_photo_replace_is_refused_while_an_image_job_runs(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_user: User, kind: str
):
    item = await _make_item(db_session, test_user)
    await queue_for_worker(db_session, item.id, kind)
    before = await _paths(db_session, item.id)
    files_before = _stored_files()

    response = await client.put(
        f"/api/v1/items/{item.id}/image",
        files={"image": ("new.jpg", _jpeg_bytes(), "image/jpeg")},
        headers=auth_headers,
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Item has a background job in progress"
    assert await _paths(db_session, item.id) == before
    assert _stored_files() == files_before
