"""Changing an item's type, by hand or by the tagger, regroups the outfits that hold it."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from arq import Retry
from sqlalchemy import select, text

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemStatus, TaggingStatus
from app.models.outfit import Outfit
from app.services import outfit_regroup_service
from app.services.ai_service import AIService, ClothingTags
from app.services.learning_service import LearningService
from app.services.wear_service import WearService
from app.workers.tagging import tag_item_image
from tests.test_outfit_merge_service import DAY, closet, wear
from tests.test_outfit_regroup_preview import keyed

PREFERENCES = "/api/v1/users/me/preferences"


@pytest.fixture
def quick_lock(monkeypatch):
    monkeypatch.setattr(outfit_regroup_service, "LOCK_TIMEOUT", "100ms")


async def outfits(db, user) -> list[Outfit]:
    rows = await db.scalars(
        select(Outfit).where(Outfit.user_id == user.id).execution_options(populate_existing=True)
    )
    return list(rows)


async def stored(db, item):
    return await db.get(ClothingItem, item.id, populate_existing=True)


async def patch_item(client, headers, item, **body):
    return await client.patch(f"/api/v1/items/{item.id}", json=body, headers=headers)


async def two_outfits_apart_by_a_jacket(db, user):
    shirt, pants, extra = await closet(db, user, "shirt", "pants", "jacket")
    for pieces, days in (([shirt, pants, extra], 0), ([shirt, pants], 1)):
        outfit_id = await keyed(db, user, pieces, rating=4)
        await wear(db, user, outfit_id, pieces, DAY.replace(day=DAY.day + days))
    await db.commit()
    return extra


async def one_outfit_worn_with_and_without_a_belt(db, user):
    shirt, pants, belt = await closet(db, user, "shirt", "pants", "belt")
    outfit_id = await keyed(db, user, [shirt, pants, belt], rating=2, notes="Too warm")
    await wear(db, user, outfit_id, [shirt, pants, belt])
    await wear(db, user, outfit_id, [shirt, pants], DAY.replace(day=DAY.day + 1))
    await db.commit()
    return belt


class TestPatch:
    async def test_a_type_that_stops_counting_merges_two_outfits(
        self, client, auth_headers, db_session, test_user
    ):
        extra = await two_outfits_apart_by_a_jacket(db_session, test_user)

        response = await patch_item(client, auth_headers, extra, type="belt")

        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["type"], body["outfits_combined"], body["outfits_split"]) == ("belt", 1, 0)
        assert len(await outfits(db_session, test_user)) == 1

    async def test_a_type_that_starts_counting_splits_and_both_sides_keep_values(
        self, client, auth_headers, db_session, test_user
    ):
        belt = await one_outfit_worn_with_and_without_a_belt(db_session, test_user)

        response = await patch_item(client, auth_headers, belt, type="jacket")

        assert response.status_code == 200, response.text
        assert (response.json()["outfits_combined"], response.json()["outfits_split"]) == (0, 1)
        rows = await outfits(db_session, test_user)
        assert [(row.rating, row.notes) for row in rows] == [(2, "Too warm")] * 2

    @pytest.mark.parametrize("body", [{"type": "polo"}, {"type": "shirt"}, {"name": "Blue"}])
    async def test_an_edit_that_does_not_cross_the_line_plans_nothing(
        self, client, auth_headers, db_session, test_user, body
    ):
        shirt, pants = await closet(db_session, test_user, "shirt", "pants")
        await keyed(db_session, test_user, [shirt, pants])
        await db_session.commit()

        with (
            patch.object(outfit_regroup_service, "plan_regroup", AsyncMock()) as plan,
            patch.object(WearService, "begin", AsyncMock()) as lock,
        ):
            response = await patch_item(client, auth_headers, shirt, **body)

        assert response.status_code == 200, response.text
        plan.assert_not_called()
        assert lock.await_count == (1 if body.get("type") == "polo" else 0)

    async def test_an_item_in_no_outfit_or_wear_plans_nothing(
        self, client, auth_headers, db_session, test_user
    ):
        (belt,) = await closet(db_session, test_user, "belt")
        await db_session.commit()

        with patch.object(outfit_regroup_service, "plan_regroup", AsyncMock()) as plan:
            response = await patch_item(client, auth_headers, belt, type="jacket")

        assert response.status_code == 200, response.text
        plan.assert_not_called()

    async def test_a_piece_not_owned_yet_changes_no_key(
        self, client, auth_headers, db_session, test_user
    ):
        shirt, belt = await closet(db_session, test_user, "shirt", "belt")
        db_session.add(ItemPurchase(item_id=belt.id, state="considering"))
        await db_session.flush()
        await keyed(db_session, test_user, [shirt, belt])
        await db_session.commit()
        before = [row.identity_key for row in await outfits(db_session, test_user)]

        response = await patch_item(client, auth_headers, belt, type="jacket")

        assert (response.json()["outfits_combined"], response.json()["outfits_split"]) == (0, 0)
        assert [row.identity_key for row in await outfits(db_session, test_user)] == before

    async def test_busy_saves_nothing_of_the_edit(
        self, client, auth_headers, db_session, test_user, session_maker, quick_lock
    ):
        extra = await two_outfits_apart_by_a_jacket(db_session, test_user)

        async with session_maker() as other:
            await WearService(other).begin(test_user)
            item_id, user_id = extra.id, test_user.id
            response = await patch_item(client, auth_headers, extra, type="belt", name="New")

        assert response.status_code == 409, response.text
        assert response.json()["detail"]["error_code"] == "REGROUP_BUSY"
        row = await db_session.get(ClothingItem, item_id, populate_existing=True)
        assert (row.type, row.name) == ("jacket", None)
        held = await db_session.scalars(select(Outfit.id).where(Outfit.user_id == user_id))
        assert len(held.all()) == 2

    async def test_the_first_type_of_an_unknown_item_and_back_regroups(
        self, client, auth_headers, db_session, test_user
    ):
        shirt, pants, extra = await closet(db_session, test_user, "shirt", "pants", "unknown")
        for pieces, days in (([shirt, pants, extra], 0), ([shirt, pants], 1)):
            outfit_id = await keyed(db_session, test_user, pieces)
            await wear(db_session, test_user, outfit_id, pieces, DAY.replace(day=DAY.day + days))
        await db_session.commit()

        merged = await patch_item(client, auth_headers, extra, type="belt")
        split = await patch_item(client, auth_headers, extra, type="unknown")

        assert merged.json()["outfits_combined"] == 1
        assert split.json()["outfits_split"] == 1
        assert len(await outfits(db_session, test_user)) == 2

    async def test_a_settings_preview_open_across_a_type_change_is_refused(
        self, client, auth_headers, db_session, test_user
    ):
        extra = await two_outfits_apart_by_a_jacket(db_session, test_user)
        types = {"outfit_identity_types": {"belt": True}}
        preview = await client.post(
            f"{PREFERENCES}/outfit-types/preview", json=types, headers=auth_headers
        )
        await patch_item(client, auth_headers, extra, type="belt")

        response = await client.post(
            f"{PREFERENCES}/outfit-types/apply",
            json={**types, "token": preview.json()["token"]},
            headers=auth_headers,
        )

        assert response.json()["detail"]["error_code"] == "REGROUP_PLAN_CHANGED"


class Stored(dict):
    """The few Redis calls the tagger makes."""

    async def get(self, key):
        return dict.get(self, key)

    async def set(self, key, value, ex=None):
        self[key] = value

    async def delete(self, key):
        self.pop(key, None)


@pytest.fixture
def tagger(session_maker, tmp_path):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"jpg")
    ctx = {"db_session_factory": session_maker, "redis": Stored(), "job_id": "job-1", "job_try": 1}

    async def run(item, analysis, **options):
        with patch.object(AIService, "analyze_image", analysis):
            return await tag_item_image(ctx, str(item.id), str(photo), **options)

    run.ctx = ctx
    return run


def says(kind):
    return AsyncMock(return_value=ClothingTags(type=kind, material="wool", confidence=0.9))


async def waiting_item_in_two_outfits(db, user):
    """An unknown item: tagging it a belt folds its outfit into the one without it."""
    shirt, pants, extra = await closet(db, user, "shirt", "pants", "unknown")
    extra.status = ItemStatus.processing
    extra.tagging_status = TaggingStatus.pending
    for pieces, days in (([shirt, pants, extra], 0), ([shirt, pants], 1)):
        outfit_id = await keyed(db, user, pieces, rating=4)
        await wear(db, user, outfit_id, pieces, DAY.replace(day=DAY.day + days))
    await db.commit()
    return extra


class TestTagger:
    async def test_regroups_a_worn_outfit(self, db_session, test_user, tagger):
        extra = await waiting_item_in_two_outfits(db_session, test_user)

        result = await tagger(extra, says("belt"))

        assert result["status"] == "success"
        row = await stored(db_session, extra)
        assert (row.type, row.status) == ("belt", ItemStatus.ready)
        assert [outfit.rating for outfit in await outfits(db_session, test_user)] == [4]

    async def test_busy_retries_without_a_second_analysis(
        self, db_session, test_user, tagger, session_maker, quick_lock
    ):
        extra = await waiting_item_in_two_outfits(db_session, test_user)
        analysis = says("belt")

        async with session_maker() as other:
            await WearService(other).begin(test_user)
            with pytest.raises(Retry):
                await tagger(extra, analysis)
        tagger.ctx["job_try"] = 2
        await tagger(extra, analysis)

        assert analysis.await_count == 1
        assert (await stored(db_session, extra)).type == "belt"
        assert len(await outfits(db_session, test_user)) == 1
        assert not tagger.ctx["redis"]

    async def test_still_busy_on_the_last_try_keeps_the_tags_without_the_type(
        self, db_session, test_user, tagger, session_maker, quick_lock
    ):
        extra = await waiting_item_in_two_outfits(db_session, test_user)
        tagger.ctx["job_try"] = 3

        async with session_maker() as other:
            await WearService(other).begin(test_user)
            await tagger(extra, says("belt"))

        row = await stored(db_session, extra)
        assert (row.type, row.material, row.status) == ("unknown", "wool", ItemStatus.ready)
        assert len(await outfits(db_session, test_user)) == 2

    async def test_leaves_a_type_the_person_set(self, db_session, test_user, tagger):
        extra = await two_outfits_apart_by_a_jacket(db_session, test_user)

        await tagger(extra, says("belt"), replace=False)

        assert (await stored(db_session, extra)).type == "jacket"
        assert len(await outfits(db_session, test_user)) == 2

    async def test_a_failed_relearn_does_not_run_the_job_again(self, db_session, test_user, tagger):
        extra = await waiting_item_in_two_outfits(db_session, test_user)

        with patch.object(LearningService, "relearn", AsyncMock(side_effect=RuntimeError)) as again:
            result = await tagger(extra, says("belt"))

        again.assert_awaited_once()
        assert result["status"] == "success"
        assert len(await outfits(db_session, test_user)) == 1

    async def test_a_cancelled_analysis_keeps_the_type_and_regroups_nothing(
        self, client, auth_headers, db_session, test_user, tagger
    ):
        extra = await waiting_item_in_two_outfits(db_session, test_user)

        async def cancelled_meanwhile(*_args, **_kwargs):
            response = await client.post(
                f"/api/v1/items/{extra.id}/cancel-analysis", headers=auth_headers
            )
            assert response.status_code == 200, response.text
            return ClothingTags(type="belt", material="wool", confidence=0.9)

        await tagger(extra, AsyncMock(side_effect=cancelled_meanwhile))

        row = await stored(db_session, extra)
        assert (row.type, row.material) == ("unknown", "wool")
        assert len(await outfits(db_session, test_user)) == 2

    @pytest.mark.parametrize("broken", ["get", "set", "delete"])
    async def test_a_redis_error_does_not_touch_the_tagging(
        self, db_session, test_user, tagger, broken
    ):
        extra = await waiting_item_in_two_outfits(db_session, test_user)
        analysis = says("belt")

        with patch.object(Stored, broken, AsyncMock(side_effect=ConnectionError)):
            result = await tagger(extra, analysis)

        assert result["status"] == "success"
        assert analysis.await_count == 1
        assert (await stored(db_session, extra)).type == "belt"

    async def test_a_save_that_fails_for_another_reason_asks_the_model_again(
        self, db_session, test_user, tagger
    ):
        extra = await waiting_item_in_two_outfits(db_session, test_user)
        too_long = AsyncMock(
            return_value=ClothingTags(type="belt", subtype="x" * 200, confidence=0.9)
        )

        with pytest.raises(Retry):
            await tagger(extra, too_long)
        assert not tagger.ctx["redis"]
        tagger.ctx["job_try"] = 2
        analysis = says("belt")
        await tagger(extra, analysis)

        assert analysis.await_count == 1
        assert (await stored(db_session, extra)).type == "belt"

    async def test_an_item_archived_meanwhile_still_gets_its_type(
        self, client, auth_headers, db_session, test_user, tagger
    ):
        extra = await waiting_item_in_two_outfits(db_session, test_user)

        item_id = extra.id

        async def archived_meanwhile(*_args, **_kwargs):
            # Or the route sees the row from before the tagger marked it as started.
            db_session.expire_all()
            response = await client.post(
                f"/api/v1/items/{item_id}/archive", json={}, headers=auth_headers
            )
            assert response.status_code == 200, response.text
            await db_session.commit()
            return ClothingTags(type="belt", confidence=0.9)

        waiting = SimpleNamespace(id=item_id)
        await tagger(waiting, AsyncMock(side_effect=archived_meanwhile))

        row = await db_session.get(ClothingItem, item_id, populate_existing=True)
        assert (row.type, row.status) == ("belt", ItemStatus.archived)


async def test_the_lock_timeout_is_read_when_the_wait_starts(db_session, monkeypatch):
    monkeypatch.setattr(outfit_regroup_service, "LOCK_TIMEOUT", "100ms")
    async with outfit_regroup_service.busy_if_locked(db_session):
        assert await db_session.scalar(text("SHOW lock_timeout")) == "100ms"
