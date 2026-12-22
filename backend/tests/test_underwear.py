import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.api.trips import TripRequest
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import OutfitSource
from app.models.outfit_record import OutfitSuggestion
from app.services.ai_service import TextGenerationResult
from app.services.learning_service import slot_composition
from app.services.preview_service import snapshot
from app.services.recommendation_service import (
    RECOMMENDATION_PROMPT,
    RECOMMENDATION_PROMPT_WITH_UNDERWEAR,
    RecommendationService,
)
from app.services.trip_service import TripService
from app.utils.clothing import (
    _slots_for_type,
    canonical_item_order,
    keep_one_underwear,
    remove_legwear,
)
from app.utils.garment_vocabulary import DEFAULT_WASH_INTERVALS, ITEM_ROLE, ROLES, TYPES
from app.utils.timezone import get_user_today
from tests.recommendation_helpers import generation_fakes
from tests.test_day_options import day_generation as day_generation
from tests.test_day_options import forecast as forecast
from tests.test_day_options import prepare
from tests.test_item_scorer import _weather
from tests.test_selfie import _jpeg


def garment(kind):
    return SimpleNamespace(
        id=uuid4(),
        type=kind,
        subtype=None,
        needs_wash=False,
        indoor_only=False,
        medium_path=None,
        image_path=f"{kind}.jpg",
        notes=None,
        colors=[],
        primary_color=None,
        tags={},
    )


def test_underwear_vocabulary_and_tights_are_distinct():
    assert "underwear" in TYPES and "underwear" in ROLES
    assert ITEM_ROLE["underwear"] == "underwear"
    assert DEFAULT_WASH_INTERVALS["underwear"] == 1
    assert ITEM_ROLE["tights"] == "legwear"
    assert DEFAULT_WASH_INTERVALS["tights"] == 1


def test_tagging_prompt_keeps_athletic_underwear_out_of_tights():
    prompt = (Path(__file__).parents[1] / "app/prompts/clothing_analysis.txt").read_text()
    assert "Classify as underwear only garments made as undergarments:" in prompt
    assert "This rule takes precedence over the length rules below." in prompt
    assert (
        "Pantyhose and sheer, opaque or thermal tights stay tights; leggings stay leggings"
        in prompt
    )


def test_underwear_has_no_outfit_slot_or_learning_signal():
    underwear, tights = garment("underwear"), garment("tights")
    assert _slots_for_type("underwear") == frozenset()
    assert slot_composition([None, "", "underwear", "UNDERWEAR", "tights"]) == {"legwear": "tights"}
    assert slot_composition(["underwear"]) == {}
    types = {underwear.id: underwear.type, tights.id: tights.type}
    assert canonical_item_order(list(types), types) == [tights.id, underwear.id]
    assert remove_legwear(list(types), types, set()) == [underwear.id]


def test_preview_includes_underwear_images_records_and_cache_inputs():
    underwear = garment("underwear")
    shirt = garment("shirt")
    links = [
        SimpleNamespace(item_id=item.id, item=item, layer_type="base")
        for item in [underwear, shirt]
    ]
    outfit = SimpleNamespace(items=links, style_notes=None)
    with patch("app.services.preview_service.ImageService") as images:
        images.return_value.get_image_path.return_value.is_file.return_value = True
        with patch(
            "app.services.preview_service.jpeg", side_effect=lambda path, size: path.encode()
        ) as encode:
            key, photos, records = snapshot(outfit)
            ordered = sorted(links, key=lambda link: str(link.item_id))
            assert [entry.args for entry in encode.call_args_list] == [
                (link.item.image_path, 800) for link in ordered
            ]
            assert photos == [link.item.image_path.encode() for link in ordered]
            assert [record["type"] for record in records] == [link.item.type for link in ordered]
            outfit.items = [links[1]]
            assert snapshot(outfit)[0] != key
            outfit.items = [links[0]]
            underwear_key, underwear_photos, underwear_records = snapshot(outfit)
            assert underwear_key != key
            assert underwear_photos == [b"underwear.jpg"]
            assert [record["type"] for record in underwear_records] == ["underwear"]


async def test_trip_uses_candidates_without_underwear(db_session, test_user):
    wardrobe = [
        ClothingItem(
            user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
        )
        for kind in ["shirt", "jeans", "underwear", "tights"]
    ]
    db_session.add_all(wardrobe)
    await db_session.commit()
    underwear_id = wardrobe[2].id
    weather = _weather()

    test_user.preferences = None

    async def provider(self, prompt, **kwargs):
        assert "underwear" not in prompt.lower()
        numbers = [int(number) for number in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        return TextGenerationResult(
            content=json.dumps({"items": numbers}), model="stub", endpoint="stub"
        )

    request = TripRequest(
        destination="Paris",
        start_date=date(2027, 5, 1),
        end_date=date(2027, 5, 1),
        occasions=["casual"],
    )
    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(return_value=[(weather, "forecast")]),
        ),
        patch("app.services.trip_service.get_user_today", return_value=date(2026, 10, 26)),
        patch("app.services.ai_service.AIService.generate_text", provider),
    ):
        trip = await TripService(db_session).plan(test_user, request)
    assert str(underwear_id) not in {entry["item_id"] for entry in trip.packing}


async def test_materialized_outfit_drops_underwear_even_when_mandatory(db_session, test_user):
    items = [
        ClothingItem(
            user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
        )
        for kind in ["shirt", "jeans", "underwear"]
    ]
    db_session.add_all(items)
    await db_session.commit()
    outfit = await RecommendationService(db_session)._materialize_outfit(
        {"items": [1, 2, 3]},
        test_user,
        _weather(),
        "casual",
        OutfitSource.on_demand,
        {index: item.id for index, item in enumerate(items, 1)},
        mandatory_item_ids={items[2].id},
        origin=None,
    )
    assert {entry.item_id for entry in outfit.items} == {items[0].id, items[1].id}


async def test_saved_option_retyped_underwear_is_replaced(
    db_session, test_user, day_generation, forecast
):
    await prepare(db_session, test_user)
    day = get_user_today(test_user)
    service = RecommendationService(db_session)
    forecast(service, day)
    existing = await service.top_up_day(test_user, day, "casual")
    shirt = next(link.item for link in existing[0].items if link.item.type == "shirt")
    shirt.type = "underwear"
    await db_session.commit()
    assert await service._day_suggestions(test_user.id, day) == []
    shirt.type = "shirt"
    await db_session.commit()
    stale = existing[0]
    underwear = ClothingItem(
        user_id=test_user.id, type="underwear", image_path="test.jpg", status=ItemStatus.ready
    )
    db_session.add(underwear)
    await db_session.flush()
    option = await db_session.get(OutfitSuggestion, stale.suggestion_id)
    option.proposed_items = [
        *option.proposed_items,
        {"item_id": str(underwear.id), "layer_type": None, "position": 5},
    ]
    await db_session.commit()
    result = await service.top_up_day(test_user, day, "casual")
    assert len(result) == 3
    assert stale.suggestion_id not in {outfit.suggestion_id for outfit in result}
    assert day_generation[-1]["count"] == 1


async def test_selfie_candidates_never_include_underwear(
    client, test_user, auth_headers, db_session
):
    db_session.add_all(
        [
            ClothingItem(
                user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
            )
            for kind in ["shirt", "underwear"]
        ]
    )
    await db_session.commit()

    async def recognise(ai, photo, items):
        assert [item.type for item in items] == ["shirt"]
        return items

    with patch("app.api.selfie.match_selfie", recognise):
        response = await client.post(
            "/api/v1/selfie",
            headers=auth_headers,
            files={"image": ("selfie.jpg", _jpeg(), "image/jpeg")},
        )
    assert response.status_code == 200 and response.json()["considered"] == 1


def test_prompt_lists_underwear_only_when_switched_on():
    assert "underwear" not in RECOMMENDATION_PROMPT.lower()
    assert "at most ONE underwear piece (underwear)" in RECOMMENDATION_PROMPT_WITH_UNDERWEAR
    assert "<<" not in RECOMMENDATION_PROMPT_WITH_UNDERWEAR


def test_keep_one_underwear_keeps_first_or_mandatory():
    first, shirt, second = uuid4(), uuid4(), uuid4()
    types = {first: "underwear", shirt: "shirt", second: "underwear"}
    assert keep_one_underwear([first, shirt, second], types, set()) == [first, shirt]
    assert keep_one_underwear([first, shirt, second], types, {second}) == [shirt, second]


@pytest.mark.parametrize("switch", [False, True])
async def test_suggestion_follows_underwear_switch(
    client, auth_headers, db_session, test_user, switch
):
    response = await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"suggest_underwear": switch}
    )
    assert response.status_code == 200
    await db_session.refresh(test_user, ["preferences"])
    items = [
        ClothingItem(
            user_id=test_user.id,
            type=kind,
            image_path=f"test/{uuid4()}.jpg",
            status=ItemStatus.ready,
            primary_color="black",
        )
        for kind in ("t-shirt", "jeans", "sneakers", "underwear", " Underwear ")
    ]
    db_session.add_all(items)
    await db_session.commit()
    number_map = {number: item.id for number, item in enumerate(items, start=1)}
    service = RecommendationService(db_session)
    with generation_fakes(service, {"items": [1, 2, 3, 5, 4]}, number_map) as (ai, _, _):
        (outfit,) = await service.generate_recommendations(
            user=test_user, occasion="casual", weather_override=_weather(), single_outfit=True
        )
        scored = service._format_items_for_prompt.call_args.args[0]
    assert ("underwear" in {entry.item.type for entry in scored}) is switch
    assert ("underwear" in ai.generate_text.call_args.args[0]) is switch
    chosen_underwear = [
        link.item_id for link in outfit.items if link.item.type.strip().lower() == "underwear"
    ]
    assert chosen_underwear == ([items[4].id] if switch else [])
    saved = await service._day_suggestions(test_user.id, outfit.scheduled_for)
    assert [entry.id for entry in saved] == [outfit.id]
    if switch:
        await client.patch(
            "/api/v1/users/me/preferences", headers=auth_headers, json={"suggest_underwear": False}
        )
        assert await service._day_suggestions(test_user.id, outfit.scheduled_for) == []
