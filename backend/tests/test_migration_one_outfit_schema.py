from datetime import date
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app import models
from app.database import Base
from tests.migration_helpers import alembic, insert_at_revision

DAY = date(2026, 12, 1)
PREVIOUS = "ac1056000001"
REVISION = "ac1070000001"
NEW_TABLES = {
    "outfit_suggestions",
    "outfit_wears",
    "outfit_photos",
    "inspiration_imports",
    "outfit_id_map",
    "outfit_migration_runs",
}
NEW_COLUMNS = {
    "outfits": {
        "rating",
        "rated_at",
        "never_at",
        "saved_at",
        "identity_key",
        "image_path",
        "source_payload",
    },
    "item_history": {"outfit_wear_id"},
    "notifications": {"suggestion_id"},
    "user_preferences": {"outfit_identity_types"},
}


@pytest_asyncio.fixture
async def committed_user(session_maker, db_session):
    async with session_maker() as session:
        user = models.User(email=f"{uuid4()}@example.com", display_name="Schema test")
        session.add(user)
        await session.commit()
        user_id = user.id
    try:
        yield user_id
    finally:
        # This runs before db_session's own teardown, and a failed test leaves it holding
        # locks that the delete would wait on forever.
        await db_session.close()
        async with session_maker() as session:
            await session.execute(delete(models.User).where(models.User.id == user_id))
            await session.commit()


@pytest_asyncio.fixture
async def outfit_graph(session_maker, committed_user):
    user_id = committed_user
    async with session_maker() as session:
        outfit = models.Outfit(user_id=user_id, occasion="casual")
        item = models.ClothingItem(user_id=user_id, type="shirt", image_path="shirt.jpg")
        session.add_all([outfit, item])
        await session.flush()
        suggestion = models.OutfitSuggestion(
            user_id=user_id, outfit_id=outfit.id, suggested_for=DAY, origin="manual"
        )
        session.add(suggestion)
        await session.flush()
        wear = models.OutfitWear(
            user_id=user_id, outfit_id=outfit.id, local_date=DAY, suggestion_id=suggestion.id
        )
        session.add(wear)
        await session.flush()
        history = models.ItemHistory(item_id=item.id, worn_at=DAY, outfit_wear_id=wear.id)
        session.add_all(
            [
                history,
                models.OutfitSuggestion(
                    user_id=user_id,
                    outfit_id=outfit.id,
                    suggested_for=DAY,
                    origin="manual",
                    replaces_suggestion_id=suggestion.id,
                ),
                models.OutfitPhoto(
                    user_id=user_id,
                    outfit_id=outfit.id,
                    wear_id=wear.id,
                    paths={"image_path": "photo.jpg", "medium_path": "medium.jpg"},
                ),
                models.Notification(
                    user_id=user_id, suggestion_id=suggestion.id, channel="push", payload={}
                ),
                models.InspirationImport(user_id=user_id, outfit_id=outfit.id, payload={}),
                models.OutfitIdMap(old_outfit_id=uuid4(), new_outfit_id=outfit.id, user_id=user_id),
            ]
        )
        await session.commit()
        return user_id, outfit.id, wear.id, history.id


@pytest.mark.parametrize("delete_with_orm", [False, True], ids=["sql", "loaded_orm"])
async def test_user_delete_commits(session_maker, outfit_graph, delete_with_orm):
    user_id, outfit_id, wear_id, history_id = outfit_graph
    async with session_maker() as session:
        if delete_with_orm:
            user = await session.get(
                models.User,
                user_id,
                options=[
                    selectinload(models.User.outfits).selectinload(models.Outfit.wears),
                    selectinload(models.User.outfits).selectinload(models.Outfit.suggestions),
                    selectinload(models.User.outfits).selectinload(models.Outfit.photos),
                    selectinload(models.User.clothing_items),
                ],
            )
            await session.delete(user)
        else:
            await session.execute(delete(models.User).where(models.User.id == user_id))
        await session.commit()
    async with session_maker() as session:
        assert await session.get(models.User, user_id) is None
        assert await session.get(models.Outfit, outfit_id) is None
        assert await session.get(models.OutfitWear, wear_id) is None
        assert await session.get(models.ItemHistory, history_id) is None
        for model in (
            models.OutfitSuggestion,
            models.OutfitPhoto,
            models.Notification,
            models.InspirationImport,
            models.OutfitIdMap,
        ):
            assert await session.scalar(select(model).where(model.user_id == user_id)) is None


async def test_worn_outfit_delete_is_refused_at_commit(session_maker, outfit_graph):
    _, outfit_id, _, _ = outfit_graph
    async with session_maker() as session:
        await session.execute(
            delete(models.OutfitPhoto).where(models.OutfitPhoto.outfit_id == outfit_id)
        )
        await session.execute(
            delete(models.OutfitSuggestion).where(models.OutfitSuggestion.outfit_id == outfit_id)
        )
        await session.execute(delete(models.Outfit).where(models.Outfit.id == outfit_id))
        with pytest.raises(IntegrityError, match="fk_outfit_wears_outfit_id"):
            await session.commit()
        await session.rollback()
        assert await session.get(models.Outfit, outfit_id) is not None


@pytest.mark.parametrize("child_model", [models.OutfitSuggestion, models.OutfitPhoto])
async def test_unworn_outfit_delete_requires_deleting_children(
    db_session, committed_user, child_model
):
    outfit = models.Outfit(user_id=committed_user, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()
    outfit_id = outfit.id
    values = (
        {"origin": "manual", "suggested_for": DAY}
        if child_model is models.OutfitSuggestion
        else {"paths": {"image_path": "photo.jpg", "medium_path": "medium.jpg"}}
    )
    db_session.add(child_model(user_id=committed_user, outfit_id=outfit_id, **values))
    await db_session.commit()

    outfit_delete = delete(models.Outfit).where(models.Outfit.id == outfit_id)
    await db_session.execute(outfit_delete)
    with pytest.raises(IntegrityError, match=f"fk_{child_model.__tablename__}_outfit_id"):
        await db_session.commit()
    await db_session.rollback()

    await db_session.execute(outfit_delete)
    await db_session.execute(delete(child_model).where(child_model.outfit_id == outfit_id))
    await db_session.commit()
    assert await db_session.get(models.Outfit, outfit_id) is None


async def test_wear_delete_requires_deleting_history(session_maker, outfit_graph):
    _, _, wear_id, history_id = outfit_graph
    async with session_maker() as session:
        wear_delete = delete(models.OutfitWear).where(models.OutfitWear.id == wear_id)
        await session.execute(wear_delete)
        with pytest.raises(IntegrityError, match="fk_item_history_outfit_wear_id"):
            await session.commit()
        await session.rollback()

        await session.execute(wear_delete)
        await session.execute(delete(models.ItemHistory).where(models.ItemHistory.id == history_id))
        await session.commit()
        assert await session.get(models.OutfitWear, wear_id) is None
        assert await session.get(models.ItemHistory, history_id) is None


async def _catalog(session):
    queries = (
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
        "AND table_type = 'BASE TABLE'",
        "SELECT table_name, column_name, data_type, udt_name, character_maximum_length, "
        "numeric_precision, numeric_scale, datetime_precision, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = 'public'",
        "SELECT relation.relname, constraint_row.conname, pg_get_constraintdef(constraint_row.oid) "
        "FROM pg_constraint AS constraint_row JOIN pg_class AS relation "
        "ON relation.oid = constraint_row.conrelid "
        "WHERE relation.relnamespace = 'public'::regnamespace",
        "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'",
    )
    catalog = [set((await session.execute(text(query))).all()) for query in queries]
    await session.commit()
    return catalog


async def test_catalog_round_trip_and_upgrade_by_revision(db_session, committed_user):
    user_id = committed_user
    head = await _catalog(db_session)
    try:
        alembic("downgrade", REVISION)
        fresh = await _catalog(db_session)
        alembic("upgrade", "head")
        assert await _catalog(db_session) == head
        alembic("downgrade", REVISION)
        assert await _catalog(db_session) == fresh

        alembic("downgrade", PREVIOUS)
        previous = await _catalog(db_session)
        outfit_id, item_id, history_id, notification_id = (uuid4() for _ in range(4))
        legacy_rows = (
            models.Outfit(id=outfit_id, user_id=user_id, occasion="casual", name="Original outfit"),
            models.ClothingItem(id=item_id, user_id=user_id, type="shirt", image_path="shirt.jpg"),
            models.ItemHistory(
                id=history_id,
                item_id=item_id,
                outfit_id=outfit_id,
                worn_at=DAY,
                notes="Original wear",
            ),
            models.Notification(
                id=notification_id,
                user_id=user_id,
                outfit_id=outfit_id,
                channel="push",
                payload={"original": True},
            ),
            models.UserPreference(user_id=user_id, wash_intervals={"shirt": 2}),
        )
        await insert_at_revision(db_session, *legacy_rows)
        await db_session.commit()

        alembic("upgrade", REVISION)
        assert await db_session.scalar(text("SELECT version_num FROM alembic_version")) == REVISION
        for original in legacy_rows:
            model = type(original)
            row_id = original.user_id if model is models.UserPreference else original.id
            stored = await db_session.get(model, row_id)
            for column in NEW_COLUMNS.get(model.__tablename__, ()):
                assert getattr(stored, column) is None
        assert (await db_session.get(models.Outfit, outfit_id)).name == "Original outfit"
        assert (await db_session.get(models.ItemHistory, history_id)).notes == "Original wear"
        assert (await db_session.get(models.Notification, notification_id)).payload == {
            "original": True
        }
        assert (await db_session.get(models.UserPreference, user_id)).wash_intervals == {"shirt": 2}
        assert await _catalog(db_session) == fresh

        alembic("downgrade", PREVIOUS)
        assert await _catalog(db_session) == previous
        alembic("upgrade", REVISION)
        assert await _catalog(db_session) == fresh
    finally:
        await db_session.rollback()
        # Downgrading dropped every identity key, which head requires.
        await db_session.execute(text("TRUNCATE outfits CASCADE"))
        await db_session.commit()
        alembic("upgrade", "head")


async def test_added_objects_match_model_metadata(async_engine):
    def include_object(obj, name, kind, reflected, compare_to):
        if kind == "table":
            return name in NEW_TABLES or name in NEW_COLUMNS
        if obj.table.name in NEW_TABLES:
            return True
        columns = NEW_COLUMNS.get(obj.table.name, set())
        if kind == "column":
            return name in columns
        return any(column.name in columns for column in obj.columns)

    def schema_diff(connection):
        context = MigrationContext.configure(
            connection,
            opts={
                "compare_type": True,
                "compare_server_default": True,
                "include_object": include_object,
            },
        )
        return compare_metadata(context, Base.metadata)

    async with async_engine.connect() as connection:
        assert await connection.run_sync(schema_diff) == []


async def test_named_checks_and_core_defaults(db_session, committed_user):
    user_id = committed_user
    outfit = models.Outfit(user_id=user_id, occasion="casual")
    db_session.add_all([outfit, models.UserPreference(user_id=user_id)])
    await db_session.flush()
    outfit_id = outfit.id
    suggestions = models.OutfitSuggestion.__table__
    wears = models.OutfitWear.__table__
    suggestion_id, status, items, sent_created, sent_updated = (
        await db_session.execute(
            insert(suggestions)
            .values(
                id=uuid4(), user_id=user_id, outfit_id=outfit_id, suggested_for=DAY, origin="manual"
            )
            .returning(
                suggestions.c.id,
                suggestions.c.status,
                suggestions.c.proposed_items,
                suggestions.c.created_at,
                suggestions.c.updated_at,
            )
        )
    ).one()
    modifications, wear_created, wear_updated = (
        await db_session.execute(
            insert(wears)
            .values(id=uuid4(), user_id=user_id, outfit_id=outfit_id, local_date=DAY)
            .returning(wears.c.worn_with_modifications, wears.c.created_at, wears.c.updated_at)
        )
    ).one()
    await db_session.commit()
    assert (status, items, modifications) == ("suggested", [], False)
    assert sent_created == sent_updated and sent_created.tzinfo is not None
    assert wear_created == wear_updated and wear_created.tzinfo is not None

    suggestion = update(suggestions).where(suggestions.c.id == suggestion_id)
    outfit_update = update(models.Outfit).where(models.Outfit.id == outfit_id)
    wear_update = update(wears).where(wears.c.outfit_id == outfit_id)
    preference = update(models.UserPreference).where(models.UserPreference.user_id == user_id)
    for statement, constraint in (
        (suggestion.values(origin="unknown"), "ck_outfit_suggestions_origin"),
        (suggestion.values(status="unknown"), "ck_outfit_suggestions_status"),
        (
            suggestion.values(replaces_suggestion_id=suggestion_id),
            "ck_outfit_suggestions_replaces_suggestion",
        ),
        (outfit_update.values(rating=0), "ck_outfits_rating"),
        (outfit_update.values(rating=6), "ck_outfits_rating"),
        (wear_update.values(comfort_rating=0), "ck_outfit_wears_comfort_rating"),
        (wear_update.values(comfort_rating=6), "ck_outfit_wears_comfort_rating"),
        (wear_update.values(style_rating=0), "ck_outfit_wears_style_rating"),
        (
            wear_update.values(suggestion_id=suggestion_id, swapped_suggestion_id=suggestion_id),
            "ck_outfit_wears_distinct_suggestions",
        ),
        (wear_update.values(style_rating=6), "ck_outfit_wears_style_rating"),
        (preference.values(outfit_identity_types=[]), "ck_user_preferences_outfit_identity_types"),
    ):
        with pytest.raises(IntegrityError, match=constraint):
            async with db_session.begin_nested():
                await db_session.execute(statement)
    await db_session.execute(preference.values(outfit_identity_types={"shirt": True}))
    await db_session.execute(preference.values(outfit_identity_types=None))
    await db_session.commit()
