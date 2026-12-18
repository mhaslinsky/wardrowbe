from datetime import date
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import event, inspect, select, text

from app.models import ClothingItem, Outfit, Trip, User
from app.models.preview import OutfitPreview, PreviewFeedback
from app.services.image_service import ImageService
from tests import test_outfit_preview as shared

PHOTO = shared.PHOTO
no_live_person_mask = shared.no_live_person_mask
preview_setup = shared.preview_setup
provider = shared.provider
upload = shared.upload


async def test_failed_redraw_does_not_save_feedback(
    client, auth_headers, preview_setup, provider, db_session
):
    await upload(client, auth_headers)
    assert (await client.post(preview_setup["url"], headers=auth_headers)).status_code == 200
    provider.side_effect = RuntimeError("provider failed")
    result = await client.post(
        preview_setup["url"] + "?regenerate=true",
        headers=auth_headers,
        json={"note": "Looser sleeves"},
    )
    assert result.status_code == 502
    assert not (
        await db_session.execute(
            text("SELECT id FROM preview_feedback WHERE user_id = :id"),
            {"id": preview_setup["user"]},
        )
    ).all()
    assert (await client.get(preview_setup["url"], headers=auth_headers)).status_code == 200


async def test_feedback_foreign_key_lifecycle(
    client, auth_headers, preview_setup, provider, db_session
):
    await upload(client, auth_headers)
    result = await client.post(
        preview_setup["url"] + "?regenerate=true",
        headers=auth_headers,
        json={"note": "Looser sleeves"},
    )
    assert result.status_code == 200
    await db_session.execute(
        text("DELETE FROM outfits WHERE id = :id"), {"id": preview_setup["outfit"]}
    )
    await db_session.commit()
    assert (
        await db_session.execute(
            text("SELECT outfit_id, kind, note FROM preview_feedback WHERE user_id = :id"),
            {"id": preview_setup["user"]},
        )
    ).all() == [(None, "fix", "Looser sleeves")]
    await db_session.execute(
        text("DELETE FROM users WHERE id = :id"), {"id": preview_setup["user"]}
    )
    await db_session.commit()
    assert not (
        await db_session.execute(
            text("SELECT id FROM preview_feedback WHERE user_id = :id"),
            {"id": preview_setup["user"]},
        )
    ).all()


@pytest.mark.parametrize("note", ["", "Great sleeves", "  Great sleeves  "])
async def test_comment_preview_replaces_note_and_retains_image(
    note, client, auth_headers, preview_setup, provider, db_session
):
    url = preview_setup["url"]
    await upload(client, auth_headers)
    first = await client.post(url, headers=auth_headers)
    assert first.status_code == 200
    result = await client.post(
        url + "/feedback",
        headers=auth_headers,
        json={"kind": "comment", "note": note, "preview_created_at": first.json()["created_at"]},
    )
    assert result.status_code == 200, result.text
    assert result.json()["comment"] == note.strip()
    assert "liked" not in result.json() and "like_note" not in result.json()
    record = await db_session.get(OutfitPreview, preview_setup["outfit"], populate_existing=True)
    paths = [ImageService().get_image_path(path) for path in record.paths.values()]
    replacement = await client.post(
        url + "/feedback",
        headers=auth_headers,
        json={
            "kind": "comment",
            "note": "Better fit",
            "preview_created_at": first.json()["created_at"],
        },
    )
    assert replacement.status_code == 200
    rows = (
        await db_session.execute(
            text(
                "SELECT note, preview_created_at FROM preview_feedback WHERE outfit_id = :id AND kind = 'comment'"
            ),
            {"id": preview_setup["outfit"]},
        )
    ).all()
    assert rows == [("Better fit", record.created_at)]
    assert (await client.get(url, headers=auth_headers)).json()["comment"] == "Better fit"
    redraw = await client.post(url + "?regenerate=true", headers=auth_headers)
    assert redraw.status_code == 200
    assert redraw.json()["created_at"] != first.json()["created_at"]
    assert redraw.json()["comment"] == ""
    stale_tab = await client.post(
        url + "/feedback",
        headers=auth_headers,
        json={
            "kind": "comment",
            "note": "Old sleeves",
            "preview_created_at": first.json()["created_at"],
        },
    )
    assert stale_tab.status_code == 409 and stale_tab.json()["detail"] == "PREVIEW_CHANGED"
    assert (await client.get(url, headers=auth_headers)).json()["comment"] == ""
    assert (
        await db_session.execute(
            text("SELECT note FROM preview_feedback WHERE outfit_id = :id AND kind = 'comment'"),
            {"id": preview_setup["outfit"]},
        )
    ).all() == [("Better fit",)]
    assert all(path.is_file() for path in paths)
    assert (
        await client.post(
            url + "/feedback",
            headers=auth_headers,
            json={"kind": "comment", "preview_created_at": redraw.json()["created_at"]},
        )
    ).status_code == 200
    current = await db_session.get(OutfitPreview, preview_setup["outfit"], populate_existing=True)
    current_paths = [ImageService().get_image_path(path) for path in current.paths.values()]
    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    assert all(path.is_file() for path in paths)
    assert all(not path.exists() for path in current_paths)
    await db_session.delete(await db_session.get(User, preview_setup["user"]))
    await db_session.commit()
    assert all(not path.exists() for path in paths)
    assert not (
        await db_session.execute(
            text("SELECT id FROM preview_feedback WHERE user_id = :id"),
            {"id": preview_setup["user"]},
        )
    ).all()


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "comment", "note": "x" * 501},
        {"kind": "comment", "note": None},
        {"kind": "comment", "note": []},
        {"kind": "wrong"},
        {},
        {"kind": "comment", "preview_created_at": None},
        {"kind": "comment", "preview_created_at": ""},
        {"kind": "comment", "preview_created_at": "not-a-date"},
        {"kind": "comment", "preview_created_at": {}},
    ],
)
async def test_comment_preview_validation(body, client, auth_headers, preview_setup):
    result = await client.post(
        preview_setup["url"] + "/feedback",
        headers=auth_headers,
        json={"preview_created_at": "2000-01-01T00:00:00Z", **body},
    )
    assert result.status_code == 422


async def test_comment_preview_missing_and_other_user(
    client, auth_headers, preview_setup, db_session
):
    result = await client.post(
        preview_setup["url"] + "/feedback",
        headers=auth_headers,
        json={"kind": "comment", "preview_created_at": "2000-01-01T00:00:00Z"},
    )
    assert result.status_code == 404
    other_id = uuid4()
    db_session.add(User(id=other_id, email=f"{other_id}@test.invalid", display_name="Other"))
    await db_session.flush()
    outfit = Outfit(user_id=other_id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()
    db_session.add(
        OutfitPreview(
            outfit_id=outfit.id, user_id=other_id, paths={"image_path": "other/preview.jpg"}
        )
    )
    await db_session.commit()
    url = f"/api/v1/outfits/{outfit.id}/preview"
    assert (
        await client.post(
            url + "/feedback",
            headers=auth_headers,
            json={"kind": "comment", "preview_created_at": "2000-01-01T00:00:00Z"},
        )
    ).status_code == 404
    assert (await client.get(url, headers=auth_headers)).status_code == 404
    assert not (
        await db_session.execute(
            text("SELECT id FROM preview_feedback WHERE user_id = :id"), {"id": other_id}
        )
    ).all()


async def test_ordinary_flush_does_not_query_preview_feedback(db_session, preview_setup):
    statements = []
    connection = await db_session.connection()

    def capture(_connection, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(connection.sync_connection, "before_cursor_execute", capture)
    try:
        ordinary = Outfit(user_id=preview_setup["user"], occasion="casual")
        db_session.add(ordinary)
        await db_session.flush()
        item = await db_session.get(ClothingItem, preview_setup["items"][0])
        item.notes = "Updated fit"
        await db_session.flush()
        await db_session.delete(ordinary)
        await db_session.flush()
    finally:
        event.remove(connection.sync_connection, "before_cursor_execute", capture)
    assert statements
    assert not [statement for statement in statements if "preview_feedback" in statement.lower()]


@pytest_asyncio.fixture
async def commented_preview(client, auth_headers, preview_setup, provider, db_session):
    await upload(client, auth_headers)
    saved = await client.post(preview_setup["url"], headers=auth_headers)
    assert saved.status_code == 200
    result = await client.post(
        preview_setup["url"] + "/feedback",
        headers=auth_headers,
        json={
            "kind": "comment",
            "note": "Good fit",
            "preview_created_at": saved.json()["created_at"],
        },
    )
    assert result.status_code == 200
    record = await db_session.get(OutfitPreview, preview_setup["outfit"], populate_existing=True)
    return {
        **preview_setup,
        "created_at": saved.json()["created_at"],
        "files": [ImageService().get_image_path(path) for path in record.paths.values()],
    }


@pytest.mark.parametrize("action", ["single", "bulk", "trip"])
async def test_outfit_deletion_keeps_commented_files(
    action, commented_preview, client, auth_headers, db_session
):
    saved = commented_preview
    if action == "single":
        result = await client.delete(saved["url"].removesuffix("/preview"), headers=auth_headers)
        assert result.status_code == 204
    elif action == "bulk":
        result = await client.post(
            "/api/v1/outfits/bulk/delete",
            headers=auth_headers,
            json={"outfit_ids": [str(saved["outfit"])]},
        )
        assert result.status_code == 200 and result.json()["deleted"] == 1
    else:
        outfit = await db_session.get(Outfit, saved["outfit"])
        outfit.identity_key = str(outfit.id)
        trip = Trip(
            user_id=saved["user"],
            destination="Paris",
            start_date=date(2030, 10, 24),
            end_date=date(2030, 10, 25),
            occasions=["casual"],
            packing=[],
            days=[{"outfit_id": str(saved["outfit"])}],
        )
        db_session.add(trip)
        await db_session.commit()
        assert (
            await client.delete(f"/api/v1/trips/{trip.id}", headers=auth_headers)
        ).status_code == 204
    preview = await db_session.get(OutfitPreview, saved["outfit"], populate_existing=True)
    if action == "trip":
        assert await db_session.get(Outfit, saved["outfit"], populate_existing=True)
        assert preview is not None
    else:
        assert preview is None
    assert all(path.is_file() for path in saved["files"])
    assert (
        await db_session.execute(
            text("SELECT outfit_id FROM preview_feedback WHERE user_id = :id"),
            {"id": saved["user"]},
        )
    ).all() == [(saved["outfit"] if action == "trip" else None,)]
    await db_session.delete(await db_session.get(User, saved["user"]))
    await db_session.commit()
    assert all(not path.exists() for path in saved["files"])
    assert not (
        await db_session.execute(
            text("SELECT id FROM preview_feedback WHERE user_id = :id"), {"id": saved["user"]}
        )
    ).all()


async def test_feedback_model_matches_migration(db_session):
    metadata = PreviewFeedback.__table__
    index = next((index for index in metadata.indexes if index.name == "uq_preview_comment"), None)
    assert index is not None and index.unique
    assert [column.name for column in index.columns] == [
        "user_id",
        "outfit_id",
        "preview_created_at",
    ]
    assert str(index.dialect_options["postgresql"]["where"]) == "kind = 'comment'"
    assert metadata.c.paths.server_default is not None
    assert metadata.c.paths.type.__class__.__name__ == "JSONB"
    connection = await db_session.connection()
    actual = await connection.run_sync(lambda sync: inspect(sync).get_indexes("preview_feedback"))
    assert any(record["name"] == index.name and record["unique"] for record in actual)


@pytest.mark.parametrize("note", ["", " \t\n "])
async def test_clear_preview_comment(note, commented_preview, client, auth_headers, db_session):
    url = commented_preview["url"]
    for _ in range(2):
        result = await client.post(
            url + "/feedback",
            headers=auth_headers,
            json={
                "kind": "comment",
                "note": note,
                "preview_created_at": commented_preview["created_at"],
            },
        )
        assert result.status_code == 200, result.text
        assert result.json()["comment"] == ""
        assert (await client.get(url, headers=auth_headers)).json()["comment"] == ""
        assert not await db_session.scalar(
            select(PreviewFeedback).where(PreviewFeedback.user_id == commented_preview["user"])
        )
        assert all(path.is_file() for path in commented_preview["files"])
