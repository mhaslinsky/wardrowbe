"""The merge's check sees every row of its user, whoever wrote it."""

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import and_

from app.database import Base
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.services.outfit_merge_service import check_removed_rows_listed
from app.services.outfit_migration.deleted_rows import read
from tests.outfit_migration_helpers import seed_user

pytestmark = pytest.mark.asyncio

DAY = date(2026, 3, 10)


def _values(table: str, merged, stranger, strangers_item) -> dict:
    """A row on the merged outfit, written by the other user wherever the table has a writer."""
    on_outfit = {"outfit_id": merged}
    theirs = {**on_outfit, "user_id": stranger}
    return {
        "family_outfit_ratings": {**theirs, "rating": 4},
        "inspiration_imports": {**theirs, "payload": {}},
        "item_history": {**on_outfit, "item_id": strangers_item, "worn_at": DAY},
        "notifications": {**theirs, "channel": "email", "payload": {}},
        "outfit_items": {**on_outfit, "item_id": strangers_item, "position": 0},
        "outfit_performances": {**theirs, "occasion": "casual"},
        "outfit_photos": {**theirs, "paths": {}},
        "outfit_previews": theirs,
        "outfit_suggestions": {**theirs, "suggested_for": DAY, "origin": "on_demand"},
        "outfit_wears": {**theirs, "local_date": DAY},
        "outfits": {"user_id": stranger, "occasion": "casual", "replaces_outfit_id": merged},
        "preview_feedback": {**theirs, "kind": "comment", "note": "theirs"},
        "selfie_confirms": {
            **theirs,
            "request_id": uuid4(),
            "payload_hash": "x",
            "worn_on": DAY,
        },
        "user_feedback": on_outfit,
    }[table]


def _tables_reaching_outfits() -> list[str]:
    reach = {"outfits"}
    while True:
        more = {
            name
            for name, table in Base.metadata.tables.items()
            if any(key.column.table.name in reach for key in table.foreign_keys)
        }
        if more <= reach:
            return sorted(reach)
        reach |= more


@pytest.mark.parametrize("name", _tables_reaching_outfits())
@pytest.mark.usefixtures("before_cutover")
async def test_a_removed_row_another_user_wrote_is_still_seen(db_session, name):
    user = await seed_user(db_session)
    stranger = await seed_user(db_session)
    strangers_item = ClothingItem(
        user_id=stranger.id, type="shirt", image_path="x.jpg", status=ItemStatus.ready
    )
    merged, survivor = (Outfit(user_id=user.id, occasion="casual") for _index in range(2))
    db_session.add_all([strangers_item, merged, survivor])
    await db_session.flush()
    table = Base.metadata.tables[name]
    inserted = await db_session.execute(
        table.insert()
        .values(**_values(name, merged.id, stranger.id, strangers_item.id))
        .returning(*table.primary_key.columns)
    )
    key = inserted.one()
    before = await read(db_session, user.id)

    await db_session.execute(
        table.delete().where(
            and_(*(column == value for column, value in zip(table.primary_key, key, strict=True)))
        )
    )
    after = await read(db_session, user.id)

    with pytest.raises(RuntimeError, match=f"{name}/"):
        check_removed_rows_listed(before, after, {}, {str(merged.id): str(survivor.id)})
