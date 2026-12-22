import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import delete, select, update

from app.api.auth import create_access_token
from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import InspirationImport, OutfitSuggestion
from app.models.preference import UserPreference
from app.models.user import User
from app.services.ai_service import AIService
from app.services.inspiration_service import InspirationService, match_slots, parse_analysis
from app.services.weather_service import WeatherData, WeatherService, WeatherServiceError
from app.utils.timezone import get_user_today
from tests.identity_helpers import add_users_with_identities
from tests.photo_helpers import backend_url


def garment(matched_id=None, **values):
    return {
        "type": "shirt",
        "color": "blue",
        "fit": "regular",
        "pattern": "solid",
        "item_id": str(matched_id) if matched_id else None,
        "match_strength": 0.9,
        **values,
    }


def analysis(slots, items):
    return parse_analysis(
        json.dumps({"slots": slots, "allowed_item_ids": [str(item.id) for item in items]})
    )


def item(kind="shirt", subtype=None):
    return SimpleNamespace(id=uuid4(), type=kind, subtype=subtype)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{}",
        '{"slots":[],"allowed_item_ids":[]}',
        "null",
        '{"slots":[{}],"allowed_item_ids":[]}',
    ],
)
def test_reject_missing_empty_malformed_analysis(text):
    with pytest.raises(ValidationError):
        parse_analysis(text)


def test_parse_fenced_garments_and_strength():
    shirt = item()
    parsed = analysis([garment(shirt.id)], [shirt])
    assert parse_analysis("```json\n" + parsed.model_dump_json() + "\n```") == parsed
    slots, chosen = match_slots(parsed, [shirt])
    assert chosen == [shirt.id]
    assert slots[0].match_strength == 0.9 and not slots[0].no_match


@pytest.mark.parametrize(
    "change",
    [{"match_strength": 0.49}, {"no_match": True}, {"item_id": str(uuid4())}, {"type": "jeans"}],
)
def test_bad_matches_become_explicit_gaps(change):
    shirt = item()
    slots, chosen = match_slots(analysis([garment(shirt.id, **change)], [shirt]), [shirt])
    assert chosen == []
    assert slots[0].no_match and slots[0].item_id is None and slots[0].match_strength == 0


def test_no_wardrobe_and_rule_exclusions_are_gaps():
    shirt = item()
    for candidates in [[], [shirt]]:
        slots, chosen = match_slots(analysis([garment(shirt.id)], []), candidates)
        assert not chosen and slots[0].no_match


def test_layering_adds_base_and_prevents_reuse():
    sweater, base = item("sweater"), item("t-shirt")
    slots, chosen = match_slots(
        analysis(
            [garment(sweater.id, type="sweater"), garment(sweater.id, type="sweater")],
            [sweater, base],
        ),
        [sweater, base],
    )
    assert set(chosen) == {sweater.id, base.id}
    assert slots[1].no_match


def test_removed_layer_match_becomes_a_gap():
    jeans, pants = item("jeans"), item("pants")
    slots, chosen = match_slots(
        analysis(
            [garment(jeans.id, type="jeans"), garment(pants.id, type="pants")], [jeans, pants]
        ),
        [jeans, pants],
    )
    assert chosen == [jeans.id]
    assert slots[1].no_match and slots[1].item_id is None


@pytest.fixture
async def inspiration(client, test_user, auth_headers, db_session, monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_path", str(tmp_path))
    monkeypatch.setattr(settings, "ai_internal_enabled", True)
    monkeypatch.setattr(settings, "ai_vision_enabled", True)
    test_user.location_lat, test_user.location_lon = 40, -74
    db_session.add(UserPreference(user_id=test_user.id, standing_rules=["No hats"]))
    await db_session.commit()
    weather = AsyncMock(
        return_value=WeatherData(20, 20, 50, 0, 0, 0, "clear", 0, True, 0, datetime.now(UTC))
    )
    original_weather = WeatherService.get_current_weather
    monkeypatch.setattr(WeatherService, "get_current_weather", weather)
    state = SimpleNamespace(
        original_weather=original_weather,
        text=None,
        prompts=[],
        weather=weather,
        path=tmp_path,
        user=test_user,
    )
    state.text = json.dumps({"slots": [slot()], "allowed_item_ids": []})

    async def vision(self, messages, task_name, **kwargs):
        state.prompts.append(messages)
        return state.text, None, None

    async def upload(data=None, content_type="image/png"):
        if data is None:
            buffer = BytesIO()
            Image.new("RGB", (30, 40), "blue").save(buffer, format="PNG")
            data = buffer.getvalue()
        return await client.post(
            "/api/v1/inspiration",
            files={"image": ("look", data, content_type)},
            headers=auth_headers,
        )

    monkeypatch.setattr(AIService, "_call_with_fallback", vision)
    state.upload = upload
    return state


def slot(item_id=None, **changes):
    return {
        "type": "shirt",
        "color": "blue",
        "fit": "regular",
        "pattern": "solid",
        "item_id": str(item_id) if item_id else None,
        "match_strength": 0.9,
        **changes,
    }


def clothing(user_id, color="blue"):
    return ClothingItem(
        user_id=user_id,
        type="shirt",
        primary_color=color,
        image_path=f"test/{uuid4()}.jpg",
        status=ItemStatus.ready,
        tags={},
    )


async def upload_look(inspiration):
    response = await inspiration.upload()
    assert response.status_code == 201, response.text
    return response.json()


async def match_shirt(inspiration, db_session):
    shirt = clothing(inspiration.user.id)
    db_session.add(shirt)
    await db_session.commit()
    inspiration.text = json.dumps({"slots": [slot(shirt.id)], "allowed_item_ids": [str(shirt.id)]})
    return shirt


async def test_import_writes_explicit_image_and_inspiration_suggestion(inspiration, db_session):
    shirt = await match_shirt(inspiration, db_session)
    response = await upload_look(inspiration)
    look = await db_session.get(InspirationImport, UUID(response["id"]))
    outfit = await db_session.get(Outfit, look.outfit_id)
    assert outfit.id == UUID(response["outfit_id"])
    assert outfit.saved_at is not None
    assert outfit.image_path == look.image_path
    assert (inspiration.path / look.image_path).is_file()
    assert look.payload["slots"][0]["item_id"] == str(shirt.id)
    suggestion = await db_session.scalar(
        select(OutfitSuggestion).where(OutfitSuggestion.outfit_id == outfit.id)
    )
    assert suggestion.origin == "inspiration"
    assert suggestion.proposed_items == [
        {"item_id": str(shirt.id), "position": 0, "layer_type": None}
    ]


async def test_same_pieces_resolve_to_one_outfit_and_two_imports(inspiration, db_session):
    await match_shirt(inspiration, db_session)
    first = await upload_look(inspiration)
    second = await upload_look(inspiration)
    assert first["id"] != second["id"]
    assert first["outfit_id"] == second["outfit_id"]
    outfit_ids = await db_session.scalars(
        select(Outfit.id).where(Outfit.user_id == inspiration.user.id)
    )
    assert list(outfit_ids) == [UUID(first["outfit_id"])]
    imports = list(
        await db_session.scalars(
            select(InspirationImport).where(InspirationImport.outfit_id == UUID(first["outfit_id"]))
        )
    )
    assert {str(look.id) for look in imports} == {first["id"], second["id"]}
    assert len({look.image_path for look in imports}) == 2


@pytest.mark.usefixtures("before_cutover")
async def test_merged_import_keeps_its_original_list_entry_and_image(
    inspiration, client, auth_headers, db_session
):
    shirt = await match_shirt(inspiration, db_session)
    original = await upload_look(inspiration)
    original_outfit_id = UUID(original["outfit_id"])
    survivor = Outfit(
        user_id=inspiration.user.id,
        occasion="casual",
        identity_key=str(shirt.id),
        items=[OutfitItem(item_id=shirt.id, position=0)],
    )
    db_session.add(survivor)
    await db_session.flush()
    survivor_id = survivor.id
    look = await db_session.get(InspirationImport, UUID(original["id"]))
    stored_image = inspiration.path / look.image_path
    preserved_image = stored_image.with_name("preserved.jpg")
    stored_image.rename(preserved_image)
    look.image_path = preserved_image.relative_to(inspiration.path).as_posix()
    look.outfit_id = survivor_id
    await db_session.execute(
        update(OutfitSuggestion)
        .where(OutfitSuggestion.outfit_id == original_outfit_id)
        .values(outfit_id=survivor_id)
    )
    await db_session.execute(delete(Outfit).where(Outfit.id == original_outfit_id))
    await db_session.commit()

    listing = await client.get("/api/v1/inspiration", headers=auth_headers)
    assert listing.status_code == 200
    by_id = {listed["id"]: listed for listed in listing.json()}
    assert by_id[original["id"]] == {**original, "outfit_id": str(survivor_id)}
    image = await client.get(backend_url(original["image_url"]), headers=auth_headers)
    assert image.status_code == 200
    assert image.content == preserved_image.read_bytes()


async def test_delete_last_import_keeps_outfit_saved(inspiration, client, auth_headers, db_session):
    response = await upload_look(inspiration)
    import_id = UUID(response["id"])
    outfit_id = UUID(response["outfit_id"])
    saved_at = (await db_session.get(Outfit, outfit_id)).saved_at
    look = await db_session.get(InspirationImport, import_id)
    path = inspiration.path / look.image_path

    result = await client.delete(f"/api/v1/inspiration/{import_id}", headers=auth_headers)
    assert result.status_code == 204, result.text
    assert await db_session.get(InspirationImport, import_id) is None
    outfit = await db_session.get(Outfit, outfit_id, populate_existing=True)
    assert outfit.saved_at == saved_at and saved_at is not None
    assert not path.exists()
    assert (
        await client.get(backend_url(response["image_url"]), headers=auth_headers)
    ).status_code == 404


async def test_user_delete_cleans_images_owned_by_imports(inspiration, db_session):
    await match_shirt(inspiration, db_session)
    await upload_look(inspiration)
    await upload_look(inspiration)
    relative_paths = await db_session.scalars(
        select(InspirationImport.image_path).where(InspirationImport.user_id == inspiration.user.id)
    )
    paths = [inspiration.path / stored_path for stored_path in relative_paths]
    assert len(paths) == 2
    assert all(path.is_file() for path in paths)

    await db_session.delete(inspiration.user)
    await db_session.commit()

    assert all(not path.exists() for path in paths)


async def test_external_suggestion_endpoint_resolves_outfit_without_overwriting_it(
    inspiration, client, auth_headers, db_session
):
    shirt = await match_shirt(inspiration, db_session)
    look = await upload_look(inspiration)
    result = await client.post(
        "/api/v1/outfits/suggestions",
        headers=auth_headers,
        json={
            "items": [str(shirt.id)],
            "occasion": "dinner",
            "name": "Dinner look",
            "reasoning": "Light layers",
        },
    )
    assert result.status_code == 201, result.text
    body = result.json()
    assert (body["name"], body["occasion"], body["source"]) == (
        "Dinner look",
        "dinner",
        "external",
    )
    outfit = await db_session.get(Outfit, UUID(look["outfit_id"]), populate_existing=True)
    assert outfit.name == "Inspiration"
    suggestion = await db_session.scalar(
        select(OutfitSuggestion).where(
            OutfitSuggestion.outfit_id == outfit.id,
            OutfitSuggestion.origin == "external",
        )
    )
    assert suggestion.reasoning == "Light layers"
    assert suggestion.proposed_items[0]["item_id"] == str(shirt.id)


async def test_external_suggestion_lists_on_its_date_after_resolving_existing_outfit(
    inspiration, client, auth_headers, db_session
):
    shirt = await match_shirt(inspiration, db_session)
    look = await upload_look(inspiration)
    day = (get_user_today(inspiration.user) + timedelta(days=1)).isoformat()
    created = await client.post(
        "/api/v1/outfits/suggestions",
        headers=auth_headers,
        json={"items": [str(shirt.id)], "occasion": "dinner", "scheduled_for": day},
    )
    assert created.status_code == 201, created.text
    listed = await client.get("/api/v1/suggestions", headers=auth_headers, params={"date": day})
    assert listed.status_code == 200, listed.text
    (dated,) = listed.json()
    assert dated["outfit_id"] == created.json()["id"]
    assert dated["outfit_id"] == look["outfit_id"]
    assert dated["occasion"] == "dinner"


async def test_import_does_not_appear_in_pending_outfits(inspiration, client, auth_headers):
    look = await upload_look(inspiration)
    listed = await client.get("/api/v1/outfits", headers=auth_headers, params={"status": "pending"})
    assert listed.status_code == 200, listed.text
    assert look["outfit_id"] not in {outfit["id"] for outfit in listed.json()["outfits"]}


async def test_matched_external_outfit_stays_pending_after_import_and_delete(
    inspiration, client, auth_headers, db_session
):
    shirt = await match_shirt(inspiration, db_session)
    created = await client.post(
        "/api/v1/outfits/suggestions",
        headers=auth_headers,
        json={"items": [str(shirt.id)], "occasion": "casual"},
    )
    assert created.status_code == 201, created.text
    outfit_id = created.json()["id"]
    look = await upload_look(inspiration)
    assert look["outfit_id"] == outfit_id

    listed = await client.get("/api/v1/outfits", headers=auth_headers, params={"status": "pending"})
    assert listed.status_code == 200, listed.text
    assert outfit_id in {outfit["id"] for outfit in listed.json()["outfits"]}

    deleted = await client.delete(f"/api/v1/inspiration/{look['id']}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    listed = await client.get("/api/v1/outfits", headers=auth_headers, params={"status": "pending"})
    assert listed.status_code == 200, listed.text
    assert outfit_id in {outfit["id"] for outfit in listed.json()["outfits"]}


async def test_a_look_matching_a_never_outfit_links_to_it_and_suggests_nothing(
    inspiration, client, auth_headers, db_session
):
    shirt = await match_shirt(inspiration, db_session)
    created = await client.post(
        "/api/v1/outfits/suggestions",
        headers=auth_headers,
        json={"items": [str(shirt.id)], "occasion": "casual"},
    )
    assert created.status_code == 201, created.text
    outfit_id = UUID(created.json()["id"])
    suggestion_id = await db_session.scalar(
        select(OutfitSuggestion.id).where(OutfitSuggestion.outfit_id == outfit_id)
    )
    dismissed = await client.post(
        f"/api/v1/suggestions/{suggestion_id}/never", headers=auth_headers
    )
    assert dismissed.status_code == 200, dismissed.text

    response = await upload_look(inspiration)

    assert response["outfit_id"] == str(outfit_id)
    look = await db_session.get(InspirationImport, UUID(response["id"]))
    assert look.outfit_id == outfit_id
    assert list(
        await db_session.scalars(
            select(OutfitSuggestion.id).where(OutfitSuggestion.user_id == inspiration.user.id)
        )
    ) == [suggestion_id]
    day = await client.get("/api/v1/suggestions", headers=auth_headers)
    assert day.json() == []
    outfit = await db_session.get(Outfit, outfit_id, populate_existing=True)
    assert outfit.never_at is not None


async def test_deleting_one_import_keeps_other_import_image(
    inspiration, client, auth_headers, db_session
):
    await match_shirt(inspiration, db_session)
    first = await upload_look(inspiration)
    second = await upload_look(inspiration)
    assert first["outfit_id"] == second["outfit_id"]
    first_import = await db_session.get(InspirationImport, UUID(first["id"]))
    first_path = inspiration.path / first_import.image_path
    assert first_path.is_file()
    second_url = backend_url(second["image_url"])
    before = await client.get(second_url, headers=auth_headers)
    assert before.status_code == 200
    deleted = await client.delete(f"/api/v1/inspiration/{first['id']}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert not first_path.exists()
    after = await client.get(second_url, headers=auth_headers)
    assert after.status_code == 200
    assert after.content == before.content


async def test_deleting_original_import_keeps_shared_outfit_out_of_pending(
    inspiration, client, auth_headers, db_session
):
    await match_shirt(inspiration, db_session)
    original = await upload_look(inspiration)
    second = await upload_look(inspiration)
    outfit_id = original["outfit_id"]
    assert original["id"] == outfit_id == second["outfit_id"]
    assert second["id"] != original["id"]

    deleted = await client.delete(f"/api/v1/inspiration/{original['id']}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    pending = await client.get(
        "/api/v1/outfits", headers=auth_headers, params={"status": "pending"}
    )
    assert pending.status_code == 200, pending.text
    assert outfit_id not in {outfit["id"] for outfit in pending.json()["outfits"]}

    listed = await client.get("/api/v1/inspiration", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json() == [second]
    opened = await client.get(f"/api/v1/outfits/{second['outfit_id']}", headers=auth_headers)
    assert opened.status_code == 200, opened.text
    assert opened.json()["id"] == outfit_id


async def test_unmarked_original_import_keeps_outfit_out_of_pending(
    inspiration, client, auth_headers, db_session
):
    look = await upload_look(inspiration)
    assert look["id"] == look["outfit_id"]
    outfit = await db_session.get(Outfit, UUID(look["outfit_id"]))
    outfit.source_payload = {"inspiration": {"items": [], "slots": []}}
    await db_session.commit()

    pending = await client.get(
        "/api/v1/outfits", headers=auth_headers, params={"status": "pending"}
    )
    assert pending.status_code == 200, pending.text
    assert look["outfit_id"] not in {outfit["id"] for outfit in pending.json()["outfits"]}


async def test_legacy_import_remains_accessible_after_wear(
    inspiration, client, auth_headers, db_session
):
    shirt = await match_shirt(inspiration, db_session)
    legacy = Outfit(
        user_id=inspiration.user.id,
        occasion="casual",
        ai_raw_response={"inspiration": {"items": [], "slots": []}},
        items=[OutfitItem(item_id=shirt.id, position=0)],
    )
    db_session.add(legacy)
    await db_session.commit()
    path = InspirationService(db_session).image_path(inspiration.user.id, legacy.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"legacy image")
    worn = await client.post(
        f"/api/v1/outfits/{legacy.id}/feedback", headers=auth_headers, json={"worn": True}
    )
    assert worn.status_code == 200, worn.text
    await db_session.refresh(legacy)
    assert legacy.identity_key == str(shirt.id)
    matching_import = await upload_look(inspiration)
    assert matching_import["outfit_id"] == str(legacy.id)
    listed = await client.get("/api/v1/inspiration", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    by_id = {look["id"]: look for look in listed.json()}
    assert set(by_id) == {str(legacy.id), matching_import["id"]}
    look = by_id[str(legacy.id)]
    image = await client.get(backend_url(look["image_url"]), headers=auth_headers)
    assert image.status_code == 200
    assert image.content == b"legacy image"
    deleted = await client.delete(f"/api/v1/inspiration/{legacy.id}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert not path.exists()
    assert await db_session.get(Outfit, legacy.id, populate_existing=True) is not None
    remaining = await client.get("/api/v1/inspiration", headers=auth_headers)
    assert remaining.status_code == 200, remaining.text
    assert remaining.json() == [matching_import]


async def test_all_gap_look_is_saved_and_can_be_compared(
    inspiration, client, auth_headers, db_session
):
    response = await inspiration.upload()
    assert response.status_code == 201, response.text
    look = response.json()
    assert look["slots"][0]["no_match"] and look["slots"][0]["item_id"] is None
    assert look["slots"][0]["match_strength"] == 0
    assert look["items"] == []
    saved = await db_session.get(Outfit, UUID(look["id"]))
    assert saved.scheduled_for is None
    assert saved.identity_key == str(saved.id)
    another = await upload_look(inspiration)
    assert another["outfit_id"] != look["outfit_id"]
    second = await db_session.get(Outfit, UUID(another["outfit_id"]))
    assert second.identity_key == str(second.id)
    assert (
        await client.get(backend_url(look["image_url"]), headers=auth_headers)
    ).status_code == 200
    listing = await client.get("/api/v1/inspiration", headers=auth_headers)
    assert {listed["id"] for listed in listing.json()} == {look["id"], another["id"]}


async def test_inspiration_uses_user_active_hours(
    inspiration, client, auth_headers, monkeypatch, openmeteo_http, weather_cache
):
    from app.services import inspiration_service

    saved = await client.patch(
        "/api/v1/users/me/preferences",
        headers=auth_headers,
        json={"active_start_hour": 10, "active_end_hour": 17},
    )
    assert saved.status_code == 200
    monkeypatch.setattr(WeatherService, "get_current_weather", inspiration.original_weather)
    openmeteo_http.payload = {
        "current": {"time": "2026-10-29T07:00", "temperature_2m": 6.8, "apparent_temperature": 5},
        "hourly": {
            "time": [f"2026-10-29T{hour:02d}:00" for hour in range(24)],
            "temperature_2m": [1] * 10 + [20] * 8 + [2] * 6,
            "apparent_temperature": [19] * 24,
        },
    }
    with patch.object(
        inspiration_service, "score_items", wraps=inspiration_service.score_items
    ) as score:
        response = await inspiration.upload()
    assert response.status_code == 201
    weather = score.call_args.args[1]
    assert (weather.window_min, weather.window_max) == (20, 20)
    assert (weather.window_start_hour, weather.window_end_hour) == (10, 17)
    assert (weather.temperature, weather.feels_like) == (20, 19)


async def test_full_eligible_wardrobe_reaches_vision(inspiration, db_session):
    items = [clothing(inspiration.user.id, "red") for _ in range(70)]
    blue = clothing(inspiration.user.id)
    db_session.add_all([*items, blue])
    await db_session.commit()
    inspiration.text = json.dumps({"slots": [slot(blue.id)], "allowed_item_ids": [str(blue.id)]})
    response = await inspiration.upload()
    assert str(blue.id) in str(inspiration.prompts)
    assert response.status_code == 201, response.text
    assert response.json()["slots"][0]["item_id"] == str(blue.id)


@pytest.mark.parametrize("bulk", [False, True])
async def test_generic_delete_removes_inspiration_image(
    inspiration, client, auth_headers, db_session, bulk
):
    outfit = Outfit(
        user_id=inspiration.user.id,
        occasion="casual",
        ai_raw_response={"inspiration": {"slots": [], "items": []}},
    )
    db_session.add(outfit)
    await db_session.commit()
    path = InspirationService(db_session).image_path(inspiration.user.id, outfit.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"image")
    if bulk:
        response = await client.post(
            "/api/v1/outfits/bulk/delete",
            json={"outfit_ids": [str(outfit.id)]},
            headers=auth_headers,
        )
        assert response.status_code == 200 and response.json()["deleted"] == 1
    else:
        response = await client.delete(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)
        assert response.status_code == 204
    assert not path.exists()


async def test_weather_failure_returns_502(inspiration):
    inspiration.weather.side_effect = WeatherServiceError("unavailable")
    response = await inspiration.upload()
    assert response.status_code == 502


@pytest.mark.parametrize("text", [None, "```"])
async def test_failed_analysis_returns_502_and_cleans_upload(inspiration, text):
    inspiration.text = text
    response = await inspiration.upload()
    assert response.status_code == 502
    assert not list(inspiration.path.rglob("*.jpg"))


async def test_foreign_item_and_nonowner_access_are_rejected(
    inspiration, client, auth_headers, db_session
):
    other = User(
        id=uuid4(), external_id=str(uuid4()), email=f"{uuid4()}@example.com", display_name="Other"
    )
    (identity,) = await add_users_with_identities(db_session, other)
    foreign = clothing(other.id)
    db_session.add(foreign)
    await db_session.commit()
    inspiration.text = json.dumps(
        {"slots": [slot(foreign.id)], "allowed_item_ids": [str(foreign.id)]}
    )
    response = await inspiration.upload()
    assert str(foreign.id) not in str(inspiration.prompts)
    assert response.status_code == 201, response.text
    look = response.json()
    assert look["slots"][0]["no_match"] and look["items"] == []
    headers = {"Authorization": f"Bearer {create_access_token(other.id, identity.id)}"}
    assert (
        await client.get(backend_url(look["image_url"].split("?")[0]), headers=headers)
    ).status_code == 401
    assert (
        await client.delete(f"/api/v1/inspiration/{look['id']}", headers=headers)
    ).status_code == 404
    assert (await client.get(backend_url(look["image_url"]))).status_code == 401
    assert (
        await client.delete(f"/api/v1/inspiration/{look['id']}", headers=auth_headers)
    ).status_code == 204
    assert not list(inspiration.path.rglob("*.jpg"))


async def test_vision_instructions_are_separate_from_image(inspiration, db_session):
    shirt = clothing(inspiration.user.id)
    db_session.add(shirt)
    await db_session.commit()
    inspiration.text = json.dumps(
        {"slots": [slot(shirt.id, type=" Shirt ")], "allowed_item_ids": [str(shirt.id)]}
    )
    response = await inspiration.upload()
    assert response.status_code == 201, response.text
    assert response.json()["slots"][0]["item_id"] == str(shirt.id)
    assert inspiration.prompts[0][0]["role"] == "system"
    assert "boots" in inspiration.prompts[0][0]["content"]
    assert "No hats" in inspiration.prompts[0][0]["content"]
    assert inspiration.prompts[0][1]["role"] == "user"


@pytest.mark.parametrize("content_type,status", [("image/bmp", 415), ("image/jpeg", 422)])
async def test_unsupported_format_is_rejected(inspiration, db_session, content_type, status):
    shirt = clothing(inspiration.user.id)
    db_session.add(shirt)
    await db_session.commit()
    inspiration.text = json.dumps({"slots": [slot(shirt.id)], "allowed_item_ids": [str(shirt.id)]})
    buffer = BytesIO()
    Image.new("RGB", (30, 40)).save(buffer, format="BMP")
    response = await inspiration.upload(buffer.getvalue(), content_type)
    assert response.status_code == status
    assert inspiration.prompts == []
    assert not list(inspiration.path.rglob("*.jpg"))
