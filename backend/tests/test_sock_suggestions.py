"""Sock heights and leg lengths on real items: responses, saved choices, prompts and suggestions."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import TimeOfDay
from app.services.ai_service import ClothingTags
from app.services.recommendation_service import (
    RECOMMENDATION_PROMPT,
    RecommendationService,
    suggestion_context,
    without_sock_text,
)
from app.utils.piece_rules import LOW_SOCKS, TALL_SOCKS
from app.workers import tagging
from tests.recommendation_helpers import fake_ai, generation_fakes, weather

WEATHER = weather(temp=18)
SOCK_TEXT = {
    "headline": "Striped socks steal it",
    "highlights": ["The striped socks pop.", "Navy chinos keep it calm."],
    "styling_tip": "Half tuck the tee. Let the socks show; keep the laces loose.",
}


async def _save(db_session, user, *specs):
    items = [
        ClothingItem(
            **{
                "id": uuid4(),
                "user_id": user.id,
                "image_path": f"test/{uuid4()}.jpg",
                "status": ItemStatus.ready,
                "primary_color": "navy",
                **spec,
            }
        )
        for spec in specs
    ]
    db_session.add_all(items)
    await db_session.commit()
    return items


TEE = {"type": "t-shirt"}
CHINOS_30 = {"type": "chinos", "notes": "Size: 38x30"}
SNEAKERS = {"type": "sneakers", "subtype": "low-top"}


def socks(height, **fields):
    return {"type": "socks", "subtype": height, **fields}


class TestSuggestionSwap:
    async def _suggest(
        self, db_session, user, specs, picked, include=(), cached=False, text=None, sock_ids=None
    ):
        user.preferences = None
        user.body_measurements = {"inseam": 81.3}
        items = await _save(db_session, user, *specs)
        number_map = {number: item.id for number, item in enumerate(items, 1)}
        option = {"items": picked, **(text or {})}
        cached_option = None
        if cached:
            cached_option = {
                **option,
                "_number_map": {
                    str(number): str(item_id) for number, item_id in number_map.items()
                },
                "_context": suggestion_context(
                    WEATHER, TimeOfDay.afternoon, None, user.body_measurements
                ),
            }
            if sock_ids is not None:
                cached_option["_sock_ids"] = [str(items[number - 1].id) for number in sock_ids]
            cached_option = json.loads(json.dumps(cached_option))
        service = RecommendationService(db_session)
        with generation_fakes(service, {"outfits": [option]}, number_map, cached_option) as fakes:
            (outfit,) = await service.generate_recommendations(
                user,
                "casual",
                weather_override=WEATHER,
                include_items=[items[number - 1].id for number in include],
                time_of_day=TimeOfDay.afternoon,
            )
        self.ai = fakes[0]
        numbers = {item.id: number for number, item in enumerate(items, 1)}
        return outfit, {numbers[link.item_id] for link in outfit.items}

    async def test_socks_that_are_too_low_are_swapped_for_a_pair_that_fits(
        self, db_session, test_user
    ):
        _, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("ankle"), socks("crew")],
            [1, 2, 3, 4],
        )
        assert worn == {1, 2, 3, 6}

    @pytest.mark.parametrize(
        "unavailable",
        [
            {"needs_wash": True},
            {"is_archived": True},
            {"indoor_only": True},
            {"status": ItemStatus.processing},
        ],
    )
    async def test_a_pair_that_cannot_be_worn_is_passed_over(
        self, db_session, test_user, unavailable
    ):
        _, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew", **unavailable)]
            + [socks("knee-high")],
            [1, 2, 3, 4],
        )
        assert worn == {1, 2, 3, 6}

    async def test_the_outfit_and_its_text_stay_when_no_pair_fits(self, db_session, test_user):
        outfit, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew", needs_wash=True)],
            [1, 2, 3, 4],
            text=SOCK_TEXT,
        )
        assert worn == {1, 2, 3, 4}
        assert outfit.reasoning == SOCK_TEXT["headline"]

    async def test_a_pair_the_person_asked_for_stays(self, db_session, test_user):
        _, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew")],
            [1, 2, 3, 4],
            include=[4],
        )
        assert worn == {1, 2, 3, 4}

    async def test_an_outfit_without_socks_stays_without_them(self, db_session, test_user):
        _, worn = await self._suggest(
            db_session, test_user, [TEE, CHINOS_30, SNEAKERS, socks("crew")], [1, 2, 3]
        )
        assert worn == {1, 2, 3}

    async def test_the_text_no_longer_praises_the_swapped_socks(self, db_session, test_user):
        outfit, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew")],
            [1, 2, 3, 4],
            text=SOCK_TEXT,
        )
        assert worn == {1, 2, 3, 5}
        assert outfit.reasoning is None
        assert outfit.style_notes == "Half tuck the tee. keep the laces loose."
        assert outfit.ai_raw_response["highlights"] == ["Navy chinos keep it calm."]
        assert outfit.name is None

    @pytest.mark.parametrize(("sock_ids", "expected"), [([5, 6], 5), ([6, 5], 6), (None, 5)])
    async def test_a_cached_option_is_swapped_in_its_saved_order(
        self, db_session, test_user, sock_ids, expected
    ):
        _, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew"), socks("knee-high")],
            [1, 2, 3, 4],
            cached=True,
            sock_ids=sock_ids,
        )
        assert worn == {1, 2, 3, expected}
        self.ai.generate_text.assert_not_called()

    async def test_a_cached_option_never_swaps_in_socks_now_in_the_wash(
        self, db_session, test_user
    ):
        _, worn = await self._suggest(
            db_session,
            test_user,
            [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew", needs_wash=True)],
            [1, 2, 3, 4],
            cached=True,
            sock_ids=[5],
        )
        assert worn == {1, 2, 3, 4}

    async def test_a_fitting_pair_below_the_prompts_cut_is_still_found(self, db_session, test_user):
        """The AI sees a limited list; the only crew socks can rank below it."""
        test_user.preferences = None
        test_user.body_measurements = {"inseam": 81.3}
        items = await _save(
            db_session,
            test_user,
            TEE,
            CHINOS_30,
            SNEAKERS,
            socks("no-show"),
            socks("crew", formality="very-formal", season=["winter"]),
            *[{"type": "t-shirt", "formality": "casual"} for _ in range(75)],
        )
        service = RecommendationService(db_session)
        lines = []

        async def answer(prompt, **_):
            listed = [line for line in prompt.splitlines() if line.startswith("[")]
            lines.extend(listed)

            def number(text):
                return next(line[1 : line.index("]")] for line in listed if text in line)

            picked = [number("t-shirt"), number("chinos"), number("sneakers"), number("no-show (")]
            return AsyncMock(
                content=json.dumps({"outfits": [{"items": picked}]}), model="m", endpoint="e"
            )

        ai = fake_ai({})
        ai.generate_text = AsyncMock(side_effect=answer)
        with (
            patch("app.services.recommendation_service.AIService", return_value=ai),
            patch(
                "app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)
            ),
            patch("app.services.recommendation_service.push_suggestions", AsyncMock()),
        ):
            (outfit,) = await service.generate_recommendations(
                test_user,
                "casual",
                weather_override=WEATHER,
                include_items=[item.id for item in items[1:3]],
                time_of_day=TimeOfDay.afternoon,
            )
        assert not any("crew (socks)" in line for line in lines)
        worn = {link.item_id for link in outfit.items}
        assert items[4].id in worn
        assert items[3].id not in worn


def test_text_without_socks_is_left_alone():
    answer = {"items": [1], "headline": "Calm navy", "styling_tip": "Half tuck."}
    assert without_sock_text(answer, ["Red"]) == answer


def test_the_prompt_lists_each_length_and_the_rules():
    chinos = ClothingItem(id=uuid4(), type="chinos", notes="Size: 38x30")
    crew = ClothingItem(id=uuid4(), type="socks", name="Navy", subtype="crew")
    plain = ClothingItem(id=uuid4(), type="socks", name="Plain")
    text, _ = RecommendationService(None)._format_items_for_prompt(
        [chinos, crew, plain], {}, datetime.now(UTC).date(), inseam_cm=81.3
    )
    first, second, third = text.splitlines()
    assert "cropped legs" in first
    assert "crew height" in second
    assert "height" not in third
    (rule,) = [line for line in RECOMMENDATION_PROMPT.splitlines() if "pair of socks" in line]
    assert f"need {' or '.join(TALL_SOCKS)} socks" in rule
    assert f"need {' or '.join(LOW_SOCKS)} socks" in rule


class TestItemResponses:
    async def _get(self, client, auth_headers, item):
        response = await client.get(f"/api/v1/items/{item.id}", headers=auth_headers)
        assert response.status_code == 200
        return response.json()

    async def test_the_guess_uses_the_owners_inseam(
        self, client, db_session, test_user, auth_headers
    ):
        (chinos,) = await _save(db_session, test_user, CHINOS_30)
        body = await self._get(client, auth_headers, chinos)
        assert body["leg_length"] == {"value": None, "guessed": True}
        assert body["sock_height"] is None

        response = await client.patch(
            "/api/v1/users/me", json={"body_measurements": {"inseam": 81.3}}, headers=auth_headers
        )
        assert response.status_code == 200
        # The tests share one session; a real request loads the item again.
        db_session.expunge(chinos)
        body = await self._get(client, auth_headers, chinos)
        assert body["leg_length"] == {"value": "cropped", "guessed": True}
        assert "owner_inseam_cm" not in body
        listed = await client.get("/api/v1/items", headers=auth_headers)
        assert listed.json()["items"][0]["leg_length"] == {"value": "cropped", "guessed": True}

    async def test_a_choice_is_saved_and_automatic_brings_the_guess_back(
        self, client, db_session, test_user, auth_headers
    ):
        (pair,) = await _save(
            db_session, test_user, socks("crew", tags={"size": "L", "pattern": "striped"})
        )
        url = f"/api/v1/items/{pair.id}"
        saved = await client.patch(
            url, json={"tags": {"sock_height": "long"}}, headers=auth_headers
        )
        assert saved.json()["sock_height"] == {"value": "long", "guessed": False}
        assert saved.json()["tags"] == {"size": "L", "pattern": "striped", "sock_height": "long"}

        # An edit of something else keeps the choice.
        edited = await client.patch(url, json={"tags": {"size": "M"}}, headers=auth_headers)
        assert edited.json()["sock_height"] == {"value": "long", "guessed": False}

        cleared = await client.patch(
            url, json={"tags": {"sock_height": None}}, headers=auth_headers
        )
        assert cleared.json()["sock_height"] == {"value": "crew", "guessed": True}
        assert "sock_height" not in cleared.json()["tags"]

    async def test_a_value_off_the_list_is_refused(
        self, client, db_session, test_user, auth_headers
    ):
        (pair,) = await _save(db_session, test_user, socks("crew"))
        response = await client.patch(
            f"/api/v1/items/{pair.id}", json={"tags": {"sock_height": "huge"}}, headers=auth_headers
        )
        assert response.status_code == 422


@pytest.mark.parametrize("replace", [False, True])
async def test_the_choice_survives_a_new_analysis(
    db_session, test_user, monkeypatch, tmp_path, replace
):
    (pair, chinos) = await _save(
        db_session,
        test_user,
        socks("crew", tags={"sock_height": "ankle"}),
        {"type": "chinos", "tags": {"leg_length": "full"}},
    )

    class StubAI:
        def __init__(self, *args, **kwargs):
            pass

        async def analyze_image(self, path, *, locale):
            return ClothingTags(type=kind, colors=["black"], pattern="solid", confidence=0.9)

    monkeypatch.setattr(tagging, "AIService", StubAI)
    monkeypatch.setattr(tagging, "_tagging_call_budget", lambda _service: 30)
    image = tmp_path / "item.jpg"
    image.write_bytes(b"photo")
    for item, key, value in ((pair, "sock_height", "ankle"), (chinos, "leg_length", "full")):
        kind = item.type
        item.ai_started_at = datetime.now(UTC)
        await db_session.commit()
        with (
            patch.object(tagging, "get_db_session", return_value=db_session),
            patch.object(db_session, "close", AsyncMock()),
        ):
            await tagging.tag_item_image({}, str(item.id), str(image), replace=replace)
        await db_session.refresh(item)
        assert item.tags["pattern"] == "solid"
        assert item.tags[key] == value
