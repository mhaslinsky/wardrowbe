"""Tests for tag-preservation across updates and AI re-analysis.

Covers three related fixes:

1. ``ItemTags`` carries user-owned keys (size, care_instructions, source_url)
   that the AI never emits.
2. ``ItemService.update`` merges the tags JSONB instead of replacing it, and
   the column mirror follows what the caller actually sent, so clearing a tag
   also clears its column.
3. ``tagging.tag_item_image`` merges rather than replaces, drops empty AI
   values so a null cannot erase a real one, and re-syncs mirrored columns
   into the JSONB so the two cannot disagree.

Split these classes into test_items.py (1 and 2) and test_tagging_worker.py
(3) if you'd rather not add a file.
"""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from httpx import AsyncClient
from PIL import Image
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem, ItemStatus
from app.schemas.item import USER_TAG_KEYS, ItemTags, ItemUpdate
from app.services.ai_service import ClothingTags
from app.services.item_service import ItemService
from app.workers import tagging
from app.workers.tagging import _ai_may_set

# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


async def _make_item(db_session: AsyncSession, test_user, **kwargs) -> ClothingItem:
    item = ClothingItem(
        user_id=test_user.id,
        type=kwargs.pop("type", "sweater"),
        image_path=kwargs.pop("image_path", "test/image.jpg"),
        status=kwargs.pop("status", ItemStatus.ready),
        tags=kwargs.pop("tags", {}),
        **kwargs,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)
    return item


def _ai_tags(**overrides) -> ClothingTags:
    """A ClothingTags the stub AI returns. Trim fields if the model differs."""
    base = {
        "type": "sweater",
        "subtype": "turtleneck",
        "primary_color": "black",
        "colors": ["black"],
        "pattern": "solid",
        # the AI often cannot tell fibre content from a photo
        "material": None,
        "style": ["classic"],
        "season": ["all-season"],
        "formality": "casual",
        "fit": None,
        "confidence": 0.9,
        "description": "A black turtleneck sweater.",
    }
    base.update(overrides)
    return ClothingTags(**base)


class _StubAI:
    """Stands in for AIService; returns fixed tags without calling a model."""

    returns: ClothingTags = None  # set per test

    def __init__(self, *args, **kwargs):
        pass

    async def analyze_image(self, path, *, locale):
        return type(self).returns


@pytest.fixture
def stub_ai(monkeypatch):
    def _install(tags: ClothingTags):
        _StubAI.returns = tags
        monkeypatch.setattr(tagging, "AIService", _StubAI)
        # the real budget helper inspects the service's endpoints
        monkeypatch.setattr(tagging, "_tagging_call_budget", lambda _svc: 30)

    return _install


@pytest.fixture
def item_image(tmp_path):
    p = tmp_path / "item.jpg"
    Image.new("RGB", (64, 64), "black").save(p)
    return p


# --------------------------------------------------------------------------
# 1. schema
# --------------------------------------------------------------------------


class TestItemTagsUserFields:
    def test_accepts_user_owned_keys(self):
        tags = ItemTags(
            material="100% Cotton",
            size="L",
            care_instructions="Machine wash cold, lay flat",
            source_url="https://example.invalid/product/1",
        )
        assert tags.size == "L"
        assert tags.care_instructions == "Machine wash cold, lay flat"
        assert tags.source_url == "https://example.invalid/product/1"

    def test_user_keys_are_optional(self):
        tags = ItemTags(material="100% Wool")
        assert tags.size is None
        assert tags.care_instructions is None

    def test_material_detail_is_bounded_and_user_owned(self):
        assert (
            ItemTags(material_detail="80% cotton, 20% linen").model_dump()["material_detail"]
            == "80% cotton, 20% linen"
        )
        assert "material_detail" in USER_TAG_KEYS
        with pytest.raises(ValidationError):
            ItemTags(material_detail="x" * 1001)
        assert ItemTags().model_dump().get("material_detail") is None


# --------------------------------------------------------------------------
# 2. ItemService.update
# --------------------------------------------------------------------------


class TestTagsMergeOnUpdate:
    @pytest.mark.asyncio
    async def test_update_preserves_keys_not_sent(self, db_session, test_user):
        item = await _make_item(
            db_session,
            test_user,
            tags={"size": "L", "care_instructions": "Hand wash", "material": "100% Cotton"},
        )
        service = ItemService(db_session)

        updated = await service.update(item, ItemUpdate(tags=ItemTags(pattern="solid")))

        assert updated.tags["size"] == "L"
        assert updated.tags["care_instructions"] == "Hand wash"
        assert updated.tags["material"] == "100% Cotton"
        assert updated.tags["pattern"] == "solid"

    @pytest.mark.asyncio
    async def test_update_overwrites_keys_that_are_sent(self, db_session, test_user):
        item = await _make_item(db_session, test_user, tags={"material": "cotton"})
        service = ItemService(db_session)

        updated = await service.update(item, ItemUpdate(tags=ItemTags(material="linen")))

        assert updated.tags["material"] == "linen"

    @pytest.mark.asyncio
    async def test_explicit_null_clears_one_key(self, db_session, test_user):
        item = await _make_item(
            db_session,
            test_user,
            tags={"size": "L", "pattern": "striped"},
            pattern="striped",
        )
        service = ItemService(db_session)

        updated = await service.update(item, ItemUpdate.model_validate({"tags": {"pattern": None}}))

        assert "pattern" not in updated.tags
        assert updated.tags["size"] == "L", "clearing one key must not drop the others"

    @pytest.mark.asyncio
    async def test_clearing_a_tag_clears_its_column(self, db_session, test_user):
        """The mirror follows what was sent, not the merged result."""
        item = await _make_item(
            db_session,
            test_user,
            tags={"pattern": "striped"},
            pattern="striped",
        )
        service = ItemService(db_session)

        updated = await service.update(item, ItemUpdate.model_validate({"tags": {"pattern": None}}))

        assert updated.pattern is None

    @pytest.mark.asyncio
    async def test_setting_a_tag_sets_its_column(self, db_session, test_user):
        item = await _make_item(db_session, test_user)
        service = ItemService(db_session)

        updated = await service.update(item, ItemUpdate(tags=ItemTags(material="silk")))

        assert updated.material == "silk"
        assert updated.tags["material"] == "silk"


# --------------------------------------------------------------------------
# 3. tagging worker
# --------------------------------------------------------------------------


class TestTagsMergeOnAnalysis:
    @pytest.mark.asyncio
    async def test_analysis_preserves_user_tag_keys(
        self, db_session, test_user, stub_ai, item_image
    ):
        item = await _make_item(
            db_session,
            test_user,
            image_path=str(item_image),
            tags={"size": "L", "care_instructions": "Hand wash cold"},
        )
        stub_ai(_ai_tags())

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.tags["size"] == "L"
        assert item.tags["care_instructions"] == "Hand wash cold"
        assert item.tags["pattern"] == "solid", "AI values must still be written"

    @pytest.mark.asyncio
    async def test_empty_ai_value_does_not_erase_existing(
        self, db_session, test_user, stub_ai, item_image
    ):
        """The model returns material=None; a real material must survive it."""
        item = await _make_item(
            db_session,
            test_user,
            image_path=str(item_image),
            tags={"material": "100% Leather"},
            material="100% Leather",
        )
        stub_ai(_ai_tags(material=None))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.material == "100% Leather"
        assert item.tags["material"] == "100% Leather"

    @pytest.mark.asyncio
    async def test_tags_and_columns_agree_after_analysis(
        self, db_session, test_user, stub_ai, item_image
    ):
        """A user-set column is kept; the JSONB must reflect the kept value."""
        item = await _make_item(
            db_session,
            test_user,
            image_path=str(item_image),
            tags={"style": ["casual"]},
            style=["casual"],
        )
        stub_ai(_ai_tags(style=["modern"]))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert list(item.style) == ["casual"], "column guard must keep the user's style"
        assert list(item.tags["style"]) == ["casual"], "tags must hold the kept value, not the AI's"

    @pytest.mark.asyncio
    async def test_analysis_fills_empty_fields(self, db_session, test_user, stub_ai, item_image):
        """The merge must not stop the AI populating genuinely empty fields."""
        item = await _make_item(db_session, test_user, image_path=str(item_image))
        stub_ai(_ai_tags())

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.pattern == "solid"
        assert item.formality == "casual"
        assert item.tags["pattern"] == "solid"
        assert item.ai_processed is True

    @pytest.mark.asyncio
    async def test_reanalysis_is_idempotent_for_user_keys(
        self, db_session, test_user, stub_ai, item_image
    ):
        """Running analysis twice must not erode user keys on the second pass."""
        item = await _make_item(
            db_session,
            test_user,
            image_path=str(item_image),
            tags={"size": "M", "care_instructions": "Dry clean"},
        )
        stub_ai(_ai_tags())

        for _ in range(2):
            with (
                patch("app.workers.tagging.get_db_session", return_value=db_session),
                patch.object(db_session, "close", new_callable=AsyncMock),
            ):
                await tagging.tag_item_image({}, str(item.id), str(item_image))
            await db_session.refresh(item)

        assert item.tags["size"] == "M"
        assert item.tags["care_instructions"] == "Dry clean"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("latest", [0.95, None], ids=["new-score", "no-score"])
    async def test_reanalysis_replaces_logprobs_confidence(
        self, db_session, test_user, stub_ai, item_image, latest
    ):
        item = await _make_item(
            db_session,
            test_user,
            image_path=str(item_image),
            tags={"logprobs_confidence": 0.4},
        )
        stub_ai(_ai_tags(logprobs_confidence=latest))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.tags.get("logprobs_confidence") == latest

    @pytest.mark.asyncio
    async def test_user_set_fit_survives_analysis(self, db_session, test_user, stub_ai, item_image):
        """`fit` has no mirrored column, so only the JSONB merge protects it."""
        item = await _make_item(
            db_session, test_user, image_path=str(item_image), tags={"fit": "relaxed"}
        )
        stub_ai(_ai_tags(fit="slim"))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.tags["fit"] == "relaxed"

    @pytest.mark.asyncio
    async def test_a_tag_cleared_by_hand_stays_cleared(
        self, db_session, test_user, stub_ai, item_image
    ):
        item = await _make_item(
            db_session,
            test_user,
            image_path=str(item_image),
            tags={"user_edited_keys": ["pattern"]},
        )
        stub_ai(_ai_tags(pattern="solid", formality="casual"))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert "pattern" not in item.tags
        assert item.pattern is None
        assert item.tags["formality"] == "casual", "an empty key nobody edited is still filled"
        assert item.formality == "casual"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("ai_type", "subtype"),
        [("t-shirt", None), ("blouse", "crew-neck")],
        ids=["other-type", "same-type"],
    )
    async def test_a_subtype_is_only_taken_from_an_analysis_that_saw_the_items_type(
        self, db_session, test_user, stub_ai, item_image, ai_type, subtype
    ):
        # The state a type change that dropped the old subtype leaves behind.
        item = await _make_item(
            db_session,
            test_user,
            type="blouse",
            image_path=str(item_image),
            tags={"user_edited_keys": ["type"]},
        )
        stub_ai(_ai_tags(type=ai_type, subtype="crew-neck"))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.type == "blouse"
        assert item.subtype == subtype

    @pytest.mark.asyncio
    async def test_reanalysis_adds_extra_colours_when_only_the_primary_was_set_by_hand(
        self, db_session, test_user, stub_ai, item_image
    ):
        # The first analysis found no colours; the person then set only the primary.
        item = await _make_item(db_session, test_user, image_path=str(item_image))
        await ItemService(db_session).update(item, ItemUpdate(primary_color="navy"))
        await db_session.commit()
        stub_ai(_ai_tags(primary_color="black", colors=["black", "white", "red"]))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            await tagging.tag_item_image({}, str(item.id), str(item_image))

        await db_session.refresh(item)
        assert item.primary_color == "navy"
        assert item.colors == ["navy", "white", "red"]
        assert item.tags["colors"] == ["navy", "white", "red"]


# --------------------------------------------------------------------------
# re-analyse and replace: the AI overwrites its own earlier tags, never a person's edits
# --------------------------------------------------------------------------

EARLIER_GUESS = {
    "type": "t-shirt",
    "subtype": "crew",
    "primary_color": "white",
    "colors": ["white"],
    "pattern": "solid",
    "material": "cotton",
    "formality": "casual",
    "style": ["casual"],
    "season": ["summer"],
}

NEW_ANSWER = {
    "type": "shirt",
    "subtype": "oxford",
    "primary_color": "blue",
    "colors": ["blue", "white"],
    "pattern": "striped",
    "material": "linen",
    "formality": "smart-casual",
    "style": ["preppy"],
    "season": ["spring", "fall"],
    "fit": "slim",
}


async def _make_guessed_item(
    db_session: AsyncSession, test_user, image_path, **overrides
) -> ClothingItem:
    columns = {**EARLIER_GUESS}
    tags = {key: value for key, value in EARLIER_GUESS.items() if key not in ("type", "subtype")}
    tags.update(overrides.pop("tags", {}))
    status = overrides.pop("status", ItemStatus.ready)
    columns.update(overrides)
    item = ClothingItem(
        user_id=test_user.id,
        image_path=str(image_path),
        status=status,
        tags=tags,
        **columns,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)
    return item


class _AnswerStub:
    returns: ClothingTags = None

    def __init__(self, *args, **kwargs):
        pass

    async def analyze_image(self, path, *, locale):
        return type(self).returns


@pytest.fixture
def stub_answer(monkeypatch):
    def _install(**overrides):
        _AnswerStub.returns = ClothingTags(
            **{**NEW_ANSWER, "confidence": 0.9, "description": "A fresh description."},
            **overrides,
        )
        monkeypatch.setattr(tagging, "AIService", _AnswerStub)
        monkeypatch.setattr(tagging, "_tagging_call_budget", lambda _svc: 30)

    return _install


async def _analyse(db_session, item, image, *, replace: bool):
    with (
        patch("app.workers.tagging.get_db_session", return_value=db_session),
        patch.object(db_session, "close", new_callable=AsyncMock),
    ):
        await tagging.tag_item_image({}, str(item.id), str(image), replace=replace)
    await db_session.refresh(item)
    return item


# --------------------------------------------------------------------------
# the decision
# --------------------------------------------------------------------------

NOBODY = frozenset()


class TestAiMaySet:
    @pytest.mark.parametrize(
        ("field", "current", "expected"),
        [
            ("pattern", None, True),
            ("pattern", "", True),
            ("style", [], True),
            ("pattern", "solid", False),
            ("type", "unknown", True),
            ("type", "shirt", False),
            ("primary_color", "unknown", True),
        ],
    )
    def test_a_normal_analysis_only_fills_what_is_empty(self, field, current, expected):
        assert _ai_may_set(field, current, "x", replace=False, kept=NOBODY) is expected

    @pytest.mark.parametrize(
        ("field", "current"),
        [("pattern", "solid"), ("type", "shirt")],
    )
    def test_replacing_overwrites_the_earlier_answer(self, field, current):
        assert _ai_may_set(field, current, "x", replace=True, kept=NOBODY) is True

    def test_replacing_never_overwrites_an_edited_key(self):
        kept = frozenset({"pattern"})
        assert _ai_may_set("pattern", "solid", "striped", replace=True, kept=kept) is False
        assert _ai_may_set("fit", "slim", "relaxed", replace=True, kept=kept) is True

    @pytest.mark.parametrize("empty", [None, "", [], {}, "unknown"])
    def test_replacing_never_erases_with_nothing(self, empty):
        assert _ai_may_set("material", "cotton", empty, replace=True, kept=NOBODY) is False


# --------------------------------------------------------------------------
# the worker
# --------------------------------------------------------------------------


class TestReplaceInTheWorker:
    @pytest.mark.asyncio
    async def test_replaces_every_earlier_guess(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert (item.type, item.subtype) == ("shirt", "oxford")
        assert item.primary_color == "blue"
        assert item.colors == ["blue", "white"]
        assert item.pattern == "striped"
        assert item.material == "linen"
        assert item.formality == "smart-casual"
        assert item.style == ["preppy"]
        assert item.season == ["spring", "fall"]
        assert item.tags["pattern"] == "striped"
        assert item.tags["fit"] == "slim"
        assert item.tags["colors"] == ["blue", "white"]

    @pytest.mark.asyncio
    async def test_a_normal_analysis_still_keeps_everything_that_is_set(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        stub_answer()

        await _analyse(db_session, item, item_image, replace=False)

        assert (item.type, item.subtype) == ("t-shirt", "crew")
        assert item.pattern == "solid"
        assert item.primary_color == "white"
        assert item.tags["pattern"] == "solid"
        assert item.tags["fit"] == "slim", "an empty key is still filled"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("replace", [False, True])
    async def test_keeps_a_chosen_leg_length_and_sock_height(
        self, db_session, test_user, stub_answer, item_image, replace
    ):
        chosen = {"leg_length": "full", "sock_height": "ankle"}
        item = await _make_guessed_item(db_session, test_user, item_image, tags=chosen)
        stub_answer()

        await _analyse(db_session, item, item_image, replace=replace)

        assert item.tags["fit"] == "slim"
        assert {key: item.tags[key] for key in chosen} == chosen

    @pytest.mark.asyncio
    async def test_keeps_what_a_person_edited(self, db_session, test_user, stub_answer, item_image):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            type="polo",
            subtype="piqué",
            pattern="plaid",
            tags={
                "pattern": "plaid",
                "fit": "relaxed",
                "user_edited_keys": ["type", "subtype", "pattern", "fit"],
            },
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert (item.type, item.subtype, item.pattern) == ("polo", "piqué", "plaid")
        assert item.tags["pattern"] == "plaid"
        assert item.tags["fit"] == "relaxed"
        # ...while the keys nobody edited were replaced
        assert item.material == "linen"
        assert item.style == ["preppy"]

    @pytest.mark.asyncio
    async def test_the_edit_list_and_user_owned_keys_survive(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            tags={
                "size": "M",
                "care_instructions": "Wash cold",
                "source_url": "https://example.invalid/p/1",
                "user_edited_keys": ["fit"],
            },
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert item.tags["size"] == "M"
        assert item.tags["care_instructions"] == "Wash cold"
        assert item.tags["source_url"] == "https://example.invalid/p/1"
        assert item.tags["user_edited_keys"] == ["fit"]

    @pytest.mark.asyncio
    async def test_an_empty_or_unknown_answer_does_not_erase(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        stub_answer()
        _AnswerStub.returns = ClothingTags(
            type="unknown",
            primary_color="unknown",
            material=None,
            pattern=None,
            colors=[],
            style=[],
            season=[],
            confidence=0.1,
            description="Unclear.",
        )

        await _analyse(db_session, item, item_image, replace=True)

        assert item.type == "t-shirt"
        assert item.primary_color == "white"
        assert item.material == "cotton"
        assert item.pattern == "solid"
        assert item.colors == ["white"]
        assert item.style == ["casual"]
        assert item.tags["material"] == "cotton"

    @pytest.mark.asyncio
    async def test_a_chosen_primary_colour_stays_in_the_new_colour_list(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            primary_color="navy",
            colors=["navy"],
            tags={"primary_color": "navy", "user_edited_keys": ["primary_color"]},
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert item.primary_color == "navy"
        assert item.colors == ["navy", "blue", "white"]
        assert item.tags["primary_color"] == "navy"

    @pytest.mark.asyncio
    async def test_a_chosen_primary_colour_moves_to_the_front_of_the_new_list(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            primary_color="navy",
            colors=["navy"],
            tags={"primary_color": "navy", "user_edited_keys": ["primary_color"]},
        )
        stub_answer()
        _AnswerStub.returns = _AnswerStub.returns.model_copy(
            update={"colors": ["blue", "navy", "white"]}
        )

        await _analyse(db_session, item, item_image, replace=True)

        assert item.primary_color == "navy"
        assert item.colors == ["navy", "blue", "white"]
        assert item.tags["colors"] == ["navy", "blue", "white"]

    @pytest.mark.asyncio
    async def test_a_chosen_primary_colour_is_listed_even_when_the_list_is_empty(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            primary_color="navy",
            colors=[],
            tags={"primary_color": "navy", "user_edited_keys": ["primary_color"]},
        )
        stub_answer()
        _AnswerStub.returns = _AnswerStub.returns.model_copy(update={"colors": []})

        await _analyse(db_session, item, item_image, replace=True)

        assert item.primary_color == "navy"
        assert item.colors == ["navy"]
        assert item.tags["colors"] == ["navy"]

    @pytest.mark.asyncio
    async def test_a_new_type_drops_the_old_types_subtype(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        stub_answer()
        _AnswerStub.returns = _AnswerStub.returns.model_copy(update={"subtype": None})

        await _analyse(db_session, item, item_image, replace=True)

        assert (item.type, item.subtype) == ("shirt", None)

    @pytest.mark.asyncio
    async def test_a_subtype_set_by_hand_keeps_its_type(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            type="polo",
            subtype="piqué",
            tags={"user_edited_keys": ["subtype"]},
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert (item.type, item.subtype) == ("polo", "piqué")
        assert item.material == "linen"

    @pytest.mark.asyncio
    async def test_an_unknown_type_is_replaced_despite_a_subtype_set_by_hand(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            type="unknown",
            subtype="kimono",
            tags={"user_edited_keys": ["subtype"]},
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert (item.type, item.subtype) == ("shirt", "kimono")

    @pytest.mark.asyncio
    async def test_a_kept_primary_colour_stays_listed_when_the_answer_is_unknown(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        stub_answer()
        _AnswerStub.returns = _AnswerStub.returns.model_copy(
            update={"primary_color": "unknown", "colors": ["blue"]}
        )

        await _analyse(db_session, item, item_image, replace=True)

        assert item.primary_color == "white"
        assert item.colors == ["white", "blue"]
        assert item.tags["colors"] == ["white", "blue"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("answer", "expected"), [("blue", "white"), ("red", "red")])
    async def test_a_colour_list_set_by_hand_bounds_the_new_primary(
        self, db_session, test_user, stub_answer, item_image, answer, expected
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            colors=["red", "white"],
            tags={"colors": ["red", "white"], "user_edited_keys": ["colors"]},
        )
        stub_answer()
        _AnswerStub.returns = _AnswerStub.returns.model_copy(update={"primary_color": answer})

        await _analyse(db_session, item, item_image, replace=True)

        assert item.primary_color == expected
        assert item.colors == ["red", "white"]

    @pytest.mark.asyncio
    async def test_columns_and_tags_agree_afterwards(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            tags={"pattern": "solid", "user_edited_keys": ["pattern"]},
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        for key in ("pattern", "material", "formality", "style", "season"):
            assert item.tags[key] == getattr(item, key), key

    @pytest.mark.asyncio
    async def test_an_existing_watch_band_keeps_its_type_when_the_ai_now_says_watch(
        self, db_session, test_user, stub_answer, item_image
    ):
        item = await _make_guessed_item(
            db_session, test_user, item_image, type="accessories", subtype="watch-band"
        )
        stub_answer()
        _AnswerStub.returns = _AnswerStub.returns.model_copy(
            update={"type": "watch", "subtype": None}
        )

        await _analyse(db_session, item, item_image, replace=False)

        assert (item.type, item.subtype) == ("accessories", "watch-band")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("replace", [False, True])
    async def test_the_description_and_confidence_always_refresh(
        self, db_session, test_user, stub_answer, item_image, replace
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            ai_description="An old description.",
            ai_confidence=0.2,
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=replace)

        assert item.ai_description == "A fresh description."
        assert float(item.ai_confidence) == pytest.approx(0.9)
        assert item.status == ItemStatus.ready

    @pytest.mark.asyncio
    async def test_an_item_never_edited_before_the_feature_is_fully_replaced(
        self, db_session, test_user, stub_answer, item_image
    ):
        # No user_edited_keys at all (edited before they were recorded): nothing is protected.
        item = await _make_guessed_item(db_session, test_user, item_image, pattern="plaid")
        assert "user_edited_keys" not in item.tags
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert item.pattern == "striped"


# --------------------------------------------------------------------------
# the endpoint
# --------------------------------------------------------------------------


def _queue():
    redis = AsyncMock()
    job = MagicMock()
    job.job_id = "job-1"
    redis.enqueue_job.return_value = job
    return redis


class TestAnalyzeEndpoint:
    @pytest.mark.asyncio
    async def test_replace_is_passed_to_the_job(
        self, client: AsyncClient, test_user, auth_headers, db_session, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        redis = _queue()

        with patch("app.api.items.create_pool", new_callable=AsyncMock, return_value=redis):
            response = await client.post(
                f"/api/v1/items/{item.id}/analyze?replace=true", headers=auth_headers
            )

        assert response.status_code == 200
        assert response.json()["status"] == "queued"
        _, kwargs = redis.enqueue_job.call_args
        assert kwargs["replace"] is True

    @pytest.mark.asyncio
    async def test_a_plain_analysis_enqueues_exactly_what_it_always_did(
        self, client: AsyncClient, test_user, auth_headers, db_session, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)
        redis = _queue()

        with patch("app.api.items.create_pool", new_callable=AsyncMock, return_value=redis):
            response = await client.post(f"/api/v1/items/{item.id}/analyze", headers=auth_headers)

        assert response.status_code == 200
        args, kwargs = redis.enqueue_job.call_args
        assert args[0] == "tag_item_image"
        assert "replace" not in kwargs

    @pytest.mark.asyncio
    async def test_replace_also_works_when_retrying_a_failed_item(
        self, client: AsyncClient, test_user, auth_headers, db_session, item_image
    ):
        item = await _make_guessed_item(
            db_session,
            test_user,
            item_image,
            status=ItemStatus.error,
            ai_failed_at=datetime.now(UTC) - timedelta(hours=1),
        )
        redis = _queue()

        with patch("app.api.items.create_pool", new_callable=AsyncMock, return_value=redis):
            response = await client.post(
                f"/api/v1/items/{item.id}/analyze?replace=true", headers=auth_headers
            )

        assert response.status_code == 200
        assert response.json()["status"] == "queued"
        _, kwargs = redis.enqueue_job.call_args
        assert kwargs["replace"] is True

    @pytest.mark.asyncio
    async def test_replace_must_be_a_boolean(
        self, client: AsyncClient, test_user, auth_headers, db_session, item_image
    ):
        item = await _make_guessed_item(db_session, test_user, item_image)

        response = await client.post(
            f"/api/v1/items/{item.id}/analyze?replace=maybe", headers=auth_headers
        )

        assert response.status_code == 422


class TestChoicesMadeAtUpload:
    async def _upload(self, client, auth_headers, db_session, **fields) -> ClothingItem:
        image = BytesIO()
        Image.new("RGB", (64, 64), "black").save(image, format="JPEG")
        response = await client.post(
            "/api/v1/items",
            files={"image": ("item.jpg", image.getvalue(), "image/jpeg")},
            data={**fields, "skip_ai": "true"},
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text
        return await db_session.get(ClothingItem, UUID(response.json()["id"]))

    @pytest.mark.asyncio
    async def test_a_type_and_colour_chosen_at_upload_survive_replace(
        self, client: AsyncClient, auth_headers, db_session, stub_answer, item_image
    ):
        item = await self._upload(
            client, auth_headers, db_session, type="sweater", primary_color="navy"
        )
        stub_answer()

        await _analyse(db_session, item, item_image, replace=True)

        assert item.type == "sweater"
        assert item.subtype is None, "the AI's subtype belongs to a shirt"
        assert item.primary_color == "navy"
        assert item.colors == ["navy", "blue", "white"]
        assert item.pattern == "striped", "fields not chosen are still replaced"

    @pytest.mark.asyncio
    async def test_an_upload_without_choices_takes_the_ais_values(
        self, client: AsyncClient, auth_headers, db_session, stub_answer, item_image
    ):
        item = await self._upload(client, auth_headers, db_session)
        assert "user_edited_keys" not in (item.tags or {})
        stub_answer()

        await _analyse(db_session, item, item_image, replace=False)

        assert (item.type, item.subtype) == ("shirt", "oxford")
        assert item.primary_color == "blue"
        assert item.colors == ["blue", "white"]
