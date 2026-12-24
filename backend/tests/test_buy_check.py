import copy
import json
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import yaml
from sqlalchemy import delete, select

from app.config import get_settings
from app.models.ai_call import AICall
from app.models.considering import ItemPurchase
from app.models.fit_profile import UserFitProfile
from app.models.item import ClothingItem, ItemStatus
from app.models.notification import NotificationSettings
from app.models.preference import UserPreference
from app.services import buy_check_service as service
from app.services import buy_check_state as state_service
from app.services.ai_call_query_service import AICallQueryService
from app.services.ai_telemetry_service import _enqueue
from app.services.fit_evidence_service import get_fit_evidence
from tests.test_ai_telemetry import telemetry as telemetry
from tests.test_considering_preview import remove_test_account as remove_test_account
from tests.test_learning_prompt import insight, learned_profile

pytestmark = pytest.mark.asyncio
FIXTURE = json.loads((Path(__file__).parent / "fixtures/buy_check_score.json").read_text())


@pytest.fixture
async def shelf(db_session, test_user):
    candidate = ClothingItem(
        user_id=test_user.id,
        type="shirt",
        brand="Example",
        primary_color="blue",
        status=ItemStatus.ready,
        image_path="fixture.png",
        tags={"material_detail": "100% cotton", "fit": "regular"},
        notes="Line: New | Size: M | Fit: regular | Fabric: 100% cotton",
    )
    db_session.add(candidate)
    await db_session.flush()
    db_session.add(ItemPurchase(item_id=candidate.id, planned_size="M"))
    for color, rating in [("green", "love"), ("red", "like")]:
        db_session.add(
            ClothingItem(
                user_id=test_user.id,
                type="shirt",
                brand="Example",
                primary_color=color,
                status=ItemStatus.ready,
                image_path="fixture.png",
                wear_count=40,
                tags={"material_detail": "100% cotton", "fit": "regular"},
                notes=f"Line: Old | Rating: {rating} | Fit: regular | Works: collar stays flat",
            )
        )
    db_session.add(
        NotificationSettings(
            user_id=test_user.id,
            channel="ntfy",
            config={"server": "http://capture.test", "topic": "stub-notices"},
        )
    )
    await db_session.commit()
    return candidate


@pytest.fixture
async def provider(monkeypatch, session_maker):
    from app.services import ai_telemetry_service as telemetry
    from app.services import buy_check_service as service

    settings = get_settings()
    monkeypatch.setattr(settings, "wardrowbe_openrouter_api_key", "stub-only")
    calls, records = [], []
    responses = []

    async def handle(request):
        calls.append(json.loads(request.content))
        status, body = responses.pop(0) if responses else (200, copy.deepcopy(FIXTURE))
        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        service,
        "AsyncClient",
        lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(handle), **kwargs),
    )
    monkeypatch.setattr(telemetry, "_enqueue", records.append)
    notify = AsyncMock(return_value={"success": True})
    monkeypatch.setattr(service.NtfyProvider, "send", notify)
    return calls, records, responses, notify


async def check(client, auth_headers, shelf):
    response = await client.post(f"/api/v1/considering/{shelf.id}/buy-check", headers=auth_headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_fallback_records_raw_answers_and_throttles_notice(
    client, auth_headers, shelf, provider
):
    calls, records, responses, notify = provider
    responses.extend([(404, {"error": {"message": "No endpoints found"}}), (200, FIXTURE)] * 2)
    for _attempt in range(2):
        result = await check(client, auth_headers, shelf)
        assert result["percentage"] == 98 and result["fallback_reason"] == "http_404"
        assert result["model_used"] == FIXTURE["model"]
    assert [call["model"] for call in calls] == ["baseten/elephant-1:free", "typesafe/jev-1.14"] * 2
    assert notify.await_count == 1
    assert len(records) == 4 and records[1]["fallback_reason"] == "http_404"
    assert records[1]["answer"]["structured"][0] == FIXTURE["answers"]
    assert "stub-only" not in json.dumps(result) and "stub-only" not in str(records)


@pytest.mark.parametrize("case", ["missing_key", "both_down", "malformed"])
async def test_clear_error_without_percentage(
    client, auth_headers, shelf, provider, monkeypatch, case
):
    calls, records, responses, _notify = provider
    if case == "missing_key":
        monkeypatch.setattr(get_settings(), "wardrowbe_openrouter_api_key", None)
    else:
        responses.extend([(503, {}) if case == "both_down" else (200, {"answers": {}})] * 2)
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "error" and result["percentage"] is None and result["error"]
    if case != "missing_key":
        assert len(calls) == 2 and records[1]["fallback_reason"] == (
            "http_503" if case == "both_down" else "invalid_answer"
        )
    assert "stub-only" not in json.dumps(result) and "stub-only" not in str(records)


@pytest.mark.parametrize("gate", ["skip", "wrong_size", "duplicate"])
async def test_hard_gates_replace_number(
    client, auth_headers, shelf, provider, db_session, test_user, gate
):
    if gate == "skip":
        db_session.add(
            UserFitProfile(
                user_id=test_user.id,
                profile={
                    "rev": "skip",
                    "skip_list": [{"brand": "Example", "reason": "Sleeves too short"}],
                },
            )
        )
    elif gate == "wrong_size":
        db_session.add(
            UserFitProfile(
                user_id=test_user.id,
                profile={"rev": "size", "brand_sizes": [{"brand": "Example", "size": "L"}]},
            )
        )
    else:
        db_session.add(
            ClothingItem(
                user_id=test_user.id,
                type="shirt",
                brand="Example",
                primary_color="blue",
                status=ItemStatus.ready,
                image_path="fixture.png",
                tags={"material_detail": "100% cotton"},
                notes="Line: New",
            )
        )
    await db_session.commit()
    result = await check(client, auth_headers, shelf)
    assert result["status"] == gate and result["percentage"] is None and result["minuses"]
    assert not provider[0]


async def test_cited_reasons_and_fiber_only_never_plus(
    client, auth_headers, shelf, provider, db_session, test_user
):
    result = await check(client, auth_headers, shelf)
    assert result["pluses"] and result["minuses"]
    for reason in result["pluses"] + result["minuses"] + result["unknowns"]:
        assert reason["citations"]
        assert all(
            "quote" in citation and "source_id" in citation for citation in reason["citations"]
        )
    for garment in await db_session.scalars(
        select(ClothingItem).where(
            ClothingItem.user_id == test_user.id, ClothingItem.id != shelf.id
        )
    ):
        garment.notes = "Rating: love | Fabric: 100% cotton"
        garment.tags = {"material_detail": "100% cotton"}
    await db_session.commit()
    payload = copy.deepcopy(FIXTURE)
    payload["answers"]["feel_and_quality"]["noul"] = 0.9
    provider[2].append((200, payload))
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "scored"
    assert not any(reason["kind"] == "feel_and_quality" for reason in result["pluses"])
    assert any(reason["kind"] == "feel_and_quality" for reason in result["unknowns"])


async def test_foreign_user_refused(client, auth_headers, provider, db_session, shelf):
    from datetime import date

    from app.models.item import ItemHistory
    from app.models.learning import UserLearningProfile
    from app.models.user import User

    other = User(
        id=uuid4(), external_id=str(uuid4()), email=f"{uuid4()}@example.test", display_name="Other"
    )
    other_id = other.id
    db_session.add(other)
    await db_session.flush()
    foreign_items = [
        ClothingItem(
            user_id=other.id,
            type="shirt",
            brand="Example",
            image_path="fixture.png",
            status=ItemStatus.ready,
            wear_count=40,
            notes="Rating: love | Fit: regular | Wear: private-foreign-notes",
        )
        for _index in range(2)
    ]
    db_session.add_all(foreign_items)
    await db_session.flush()
    db_session.add_all(
        [
            ItemPurchase(item_id=foreign_items[0].id),
            ItemHistory(item_id=foreign_items[1].id, worn_at=date.today()),
            UserLearningProfile(
                user_id=other.id,
                learned_color_scores={"private-foreign-color": 1},
                learned_style_scores={"private-foreign-style": 1},
            ),
        ]
    )
    await db_session.commit()
    try:
        response = await client.post(
            f"/api/v1/considering/{foreign_items[0].id}/buy-check", headers=auth_headers
        )
        assert response.status_code == 404 and not provider[0]
        assert (await check(client, auth_headers, shelf))["status"] == "scored"
        state = json.dumps(provider[0][0]["state"])
        assert "private-foreign" not in state and str(other.id) not in state
        assert all(str(item.id) not in state for item in foreign_items)
    finally:
        await db_session.rollback()
        await db_session.execute(delete(User).where(User.id == other_id))
        await db_session.commit()


@pytest.mark.parametrize("change", ["legend", "missing", "boolean", "sum", "nan", "noul"])
async def test_parser_rejects_invalid_answers(change):
    from app.services.buy_check_service import parse_answer

    payload = copy.deepcopy(FIXTURE)
    rating = payload["answers"]["predicted_rating"]
    if change == "legend":
        rating["legend"]["2"] = "love"
    if change == "missing":
        rating["probabilities"].pop("0")
    if change == "boolean":
        rating["probabilities"]["0"] = False
    if change == "sum":
        rating["probabilities"]["0"] = 0.9
    if change == "nan":
        rating["probabilities"]["0"] = float("nan")
    if change == "noul":
        payload["answers"]["fit_and_cut"]["noul"] = 1.1
    with pytest.raises(ValueError):
        parse_answer(payload)


async def test_failed_notice_releases_slot_and_records_failure(
    client, auth_headers, shelf, provider
):
    _calls, records, responses, notify = provider
    notify.side_effect = [{"success": False}, {"success": True}]
    responses.extend([(404, {}), (200, FIXTURE)] * 2)
    for _attempt in range(2):
        await check(client, auth_headers, shelf)
    assert notify.await_count == 2
    assert records[1]["answer"]["fallback_notice"] == "failed"
    assert records[3]["answer"]["fallback_notice"] == "sent"


async def test_configured_models_and_negative_content_never_fall_back(
    client, auth_headers, shelf, provider, monkeypatch
):
    monkeypatch.setattr(get_settings(), "buy_check_primary_model", "stub-primary")
    monkeypatch.setattr(get_settings(), "buy_check_fallback_model", "stub-fallback")
    payload = copy.deepcopy(FIXTURE)
    payload["answers"]["predicted_rating"]["probabilities"] = {"0": 0.9, "1": 0.1, "2": 0, "3": 0}
    provider[2].append((200, payload))
    result = await check(client, auth_headers, shelf)
    assert result["percentage"] == 0 and result["fallback_reason"] is None
    assert provider[0][0]["model"] == "stub-primary" and len(provider[0]) == 1
    assert not provider[3].called


@pytest.mark.parametrize("compose", ["docker-compose.yml", "docker-compose.prod.yml"])
async def test_compose_forwards_decision_settings(compose):
    config = yaml.safe_load((Path(__file__).resolve().parents[2] / compose).read_text())
    for key in (
        "WARDROWBE_OPENROUTER_API_KEY",
        "BUY_CHECK_PRIMARY_MODEL",
        "BUY_CHECK_FALLBACK_MODEL",
    ):
        assert config["x-backend-env"][key] == "${" + key + ":-}"
        for name in ("backend", "worker", "image-worker"):
            assert config["services"][name]["environment"][key] == "${" + key + ":-}"


@pytest.mark.parametrize("internal,text", [(False, True), (True, False)])
async def test_disabled_capability_never_constructs_client(
    client, auth_headers, shelf, provider, monkeypatch, internal, text
):
    monkeypatch.setattr(get_settings(), "ai_internal_enabled", internal)
    monkeypatch.setattr(get_settings(), "ai_text_enabled", text)

    def forbidden_client(**_kwargs):
        pytest.fail("Disabled AI constructed a provider client")

    monkeypatch.setattr(service, "AsyncClient", forbidden_client)
    result = await check(client, auth_headers, shelf)
    assert (
        result["status"] == "error"
        and result["error"] == "disabled"
        and result["percentage"] is None
    )
    assert not provider[0] and not provider[1]


# Every bounded field goes through number(); the parser tests cover each call site.
async def test_huge_integer_falls_back_and_records(client, auth_headers, shelf, provider):
    payload = copy.deepcopy(FIXTURE)
    payload["answers"]["predicted_rating"]["score"] = 10**400
    provider[2].extend([(200, payload), (200, FIXTURE)])
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "scored" and result["fallback_reason"] == "invalid_answer"
    assert [call["model"] for call in provider[0]] == [
        "baseten/elephant-1:free",
        "typesafe/jev-1.14",
    ]
    assert len(provider[1]) == 2 and provider[1][0]["error_kind"] == "invalid_answer"
    assert provider[1][1]["fallback_reason"] == "invalid_answer"


@pytest.mark.parametrize(
    "status,answers",
    [(200, "private raw text"), (503, {"private": "diagnostic"})],
)
async def test_error_diagnostics_are_not_stored(
    client, auth_headers, shelf, provider, status, answers
):
    payload = {"error": {"metadata": {"raw": "private prompt text"}}, "answers": answers}
    provider[2].extend([(status, payload), (200, FIXTURE)])
    assert (await check(client, auth_headers, shelf))["status"] == "scored"
    record = provider[1][0]
    assert record["answer"]["structured"] == []
    assert "private" not in str(record)
    assert record["error_kind"] == ("http_error" if status >= 400 else "invalid_answer")


async def test_restore_then_check_and_missing_purchase_state(
    client, auth_headers, shelf, provider, db_session, test_user
):
    base = f"/api/v1/considering/{shelf.id}"
    assert (
        await client.post(base + "/passed", headers=auth_headers, json={"reason": "Fit"})
    ).status_code == 200
    assert (await client.post(base + "/restore", headers=auth_headers)).status_code == 200
    assert (await check(client, auth_headers, shelf))["status"] == "scored"
    evidence = await get_fit_evidence(db_session, test_user.id, shelf.id)
    await db_session.execute(delete(ItemPurchase).where(ItemPurchase.item_id == shelf.id))
    await db_session.flush()
    state, _candidate, _neighbours = await state_service.build_state(
        db_session, test_user.id, evidence
    )
    assert state["candidate"]["planned_size"] is None


async def test_matching_fit_without_notes_stays_unknown(
    client, auth_headers, shelf, provider, db_session, test_user
):

    for item in await db_session.scalars(
        select(ClothingItem).where(
            ClothingItem.user_id == test_user.id, ClothingItem.id != shelf.id
        )
    ):
        item.notes = "Rating: love | Fabric: 100% cotton"
    await db_session.commit()
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "scored"
    assert any(reason["kind"] == "fit_and_cut" for reason in result["unknowns"])
    assert not any(
        reason["kind"] == "fit_and_cut" for key in ("pluses", "minuses") for reason in result[key]
    )


@pytest.mark.parametrize(
    "rating,probability,expected",
    [
        ("love", 0.2, "unknowns"),
        ("dislike", 0.8, "unknowns"),
        ("love", 0.8, "pluses"),
        ("mixed", 0.2, "minuses"),
    ],
)
async def test_reason_direction_requires_support(rating, probability, expected):

    from app.services.fit_evidence_parser import parse_item
    from app.services.fit_evidence_service import compare

    candidate, reference = [
        parse_item(ClothingItem(id=uuid4(), type="shirt", notes=notes))
        for notes in (
            "Fit: regular | Warmth: light",
            f"Rating: {rating} | Fit: regular | Warmth: light",
        )
    ]
    neighbour = {
        "close": True,
        "rating": rating,
        "record": reference,
        "comparisons": [compare(candidate, reference, name) for name in ("fit", "warmth")],
    }
    result = dict(
        zip(
            ("pluses", "minuses", "unknowns"),
            state_service.reasons(
                candidate, [neighbour], dict.fromkeys(state_service.DIMENSIONS, probability)
            ),
            strict=True,
        )
    )
    assert any(reason["kind"] == "fit_and_cut" for reason in result[expected])
    assert any(reason["kind"] == "feel_and_quality" for reason in result[expected])


async def test_works_is_not_feel_evidence():

    from app.services.fit_evidence_parser import parse_item
    from app.services.fit_evidence_service import compare

    candidate, reference = [
        parse_item(ClothingItem(id=uuid4(), notes=notes))
        for notes in ("Works: soft", "Works: soft | Rating: love")
    ]
    row = {
        "close": True,
        "rating": "love",
        "record": reference,
        "comparisons": [compare(candidate, reference, "works")],
    }
    pluses, _minuses, unknowns = state_service.reasons(
        candidate, [row], dict.fromkeys(state_service.DIMENSIONS, 0.9)
    )
    assert not any(reason["kind"] == "feel_and_quality" for reason in pluses)
    assert any(reason["kind"] == "feel_and_quality" for reason in unknowns)


async def test_configured_primary_notice_and_bounded_returned_model(
    client, auth_headers, shelf, provider, monkeypatch
):
    monkeypatch.setattr(get_settings(), "buy_check_primary_model", "configured-primary")
    payload = copy.deepcopy(FIXTURE)
    payload["model"] = "x" * 500
    provider[2].extend([(404, {}), (200, payload)])
    result = await check(client, auth_headers, shelf)
    assert len(result["model_used"]) == 120
    assert result["requested_model"] == "typesafe/jev-1.14"
    assert "configured-primary" in provider[3].call_args.args[0].message


async def test_openapi_describes_buy_check_response(client):
    response = await client.get("/openapi.json")
    operation = response.json()["paths"]["/api/v1/considering/{item_id}/buy-check"]["post"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/BuyCheckResponse"
    )


async def test_few_outfits_cites_count(client, auth_headers, shelf, provider):
    result = await check(client, auth_headers, shelf)
    reason = next(reason for reason in result["minuses"] if reason["kind"] == "few_outfits")
    assert reason["citations"][0]["field"] == "closet.outfits_completed.count"
    assert reason["citations"][0]["value"] == result["outfits"]["count"]


@pytest.fixture
async def recording(provider, telemetry, monkeypatch):
    monkeypatch.setattr(telemetry, "_enqueue", _enqueue)
    return telemetry


async def test_underwear_with_close_ratings_has_no_outfit_minus(
    client, auth_headers, shelf, provider, db_session, test_user
):
    for item in await db_session.scalars(
        select(ClothingItem).where(ClothingItem.user_id == test_user.id)
    ):
        item.type = "underwear"
    await db_session.commit()
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "scored" and result["outfits"]["status"] == "not_applicable"
    assert not any(reason["kind"] == "few_outfits" for reason in result["minuses"])


@pytest.mark.parametrize("literal", ["1e400", "NaN"])
async def test_nonfinite_primary_persists_through_real_writer(
    client, auth_headers, shelf, provider, recording, db_session, test_user, monkeypatch, literal
):
    payload = copy.deepcopy(FIXTURE)
    payload["answers"]["predicted_rating"]["probabilities"]["0"] = "overflow"
    wire = json.dumps(payload).replace('"overflow"', literal)

    async def handle(request):
        primary = json.loads(request.content)["model"] == "baseten/elephant-1:free"
        return httpx.Response(200, content=wire) if primary else httpx.Response(200, json=FIXTURE)

    monkeypatch.setattr(
        service,
        "AsyncClient",
        lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(handle), **kwargs),
    )
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "scored" and result["fallback_reason"] == "invalid_answer"
    await recording.drain_recordings()
    rows = list(
        await db_session.scalars(
            select(AICall).where(AICall.user_id == test_user.id).order_by(AICall.created_at)
        )
    )
    assert len(rows) == 2
    primary, fallback = rows
    assert primary.error_kind == "invalid_answer" and primary.outcome == "error"
    assert primary.answer["structured"][0]["predicted_rating"]["probabilities"]["0"] == "non-finite"
    assert fallback.previous_call_id == primary.id and fallback.fallback_reason == "invalid_answer"
    assert not provider[1]


@pytest.mark.parametrize("failure", ["transport", "malformed_reply"])
async def test_transport_failure_answer_is_readable(
    client, auth_headers, shelf, provider, recording, db_session, test_user, monkeypatch, failure
):
    async def handle(request):
        if json.loads(request.content)["model"] == "baseten/elephant-1:free":
            return httpx.Response(503, json={"error": "unavailable"})
        if failure == "malformed_reply":
            return httpx.Response(200, content="not JSON")
        raise httpx.ConnectError("stub transport failure", request=request)

    monkeypatch.setattr(
        service,
        "AsyncClient",
        lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(handle), **kwargs),
    )
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "error" and result["notice_status"] == "sent"
    await recording.drain_recordings()
    row = await db_session.scalar(
        select(AICall).where(
            AICall.user_id == test_user.id, AICall.requested_model == "typesafe/jev-1.14"
        )
    )
    assert row is not None
    expected = {"structured": [], "text": [], "images": [], "fallback_notice": "sent"}
    assert (await AICallQueryService(db_session).get(test_user.id, row.id)).answer == expected
    response = await client.get(f"/api/v1/ai-calls/{row.id}", headers=auth_headers)
    assert response.status_code == 200 and response.json()["answer"] == expected


@pytest.mark.parametrize(
    "detail,expected", [("Cotton jersey knit", ["Cotton jersey knit"]), ("100% cotton", None)]
)
async def test_candidate_prose_material_detail_reaches_state(
    client, auth_headers, shelf, provider, db_session, detail, expected
):
    shelf.tags = {"fit": "regular", "material_detail": detail}
    await db_session.commit()
    assert (await check(client, auth_headers, shelf))["status"] == "scored"
    assert provider[0][0]["state"]["candidate"]["fabric_detail"] == expected


async def test_doesnt_note_does_not_become_style_reason():

    from app.services.fit_evidence_parser import parse_item
    from app.services.fit_evidence_service import compare

    candidate, reference = [
        parse_item(ClothingItem(id=uuid4(), notes=notes))
        for notes in ("Doesnt: pinches", "Doesnt: pinches | Rating: love")
    ]
    neighbour = {
        "close": True,
        "rating": "love",
        "record": reference,
        "comparisons": [compare(candidate, reference, "doesnt")],
    }
    _pluses, minuses, unknowns = state_service.reasons(
        candidate, [neighbour], dict.fromkeys(state_service.DIMENSIONS, 0.2)
    )
    assert [reason["kind"] for reason in minuses] == ["fit_and_cut"]
    assert any(reason["kind"] == "style_and_look" for reason in unknowns)


@pytest.mark.parametrize("excerpt", ["   ", "pinches"])
async def test_doesnt_requires_text_for_fit_minus(
    client, auth_headers, shelf, provider, db_session, test_user, excerpt
):
    shelf.notes = "Line: New | Size: M | Doesnt:"
    for garment in await db_session.scalars(
        select(ClothingItem).where(
            ClothingItem.user_id == test_user.id, ClothingItem.id != shelf.id
        )
    ):
        garment.notes = f"Rating: love | Doesnt: {excerpt}"
    await db_session.commit()
    payload = copy.deepcopy(FIXTURE)
    payload["answers"]["fit_and_cut"]["noul"] = 0.2
    provider[2].append((200, payload))
    result = await check(client, auth_headers, shelf)
    assert result["status"] == "scored"
    assert any(reason["kind"] == "fit_and_cut" for reason in result["minuses"]) == bool(
        excerpt.strip()
    )
    assert any(reason["kind"] == "fit_and_cut" for reason in result["unknowns"]) == (
        not excerpt.strip()
    )
    for reason in result["pluses"] + result["minuses"]:
        for citation in reason["citations"]:
            if citation["field"].startswith("notes."):
                assert isinstance(citation["quote"], str) and citation["quote"].strip()


async def built_learning(db_session, user_id, item_id):
    evidence = await get_fit_evidence(db_session, user_id, item_id)
    state, _candidate, _neighbours = await state_service.build_state(db_session, user_id, evidence)
    return state["learned"]


async def test_learned_colors_and_insights_respect_the_persons_choices(
    db_session, test_user, shelf
):
    db_session.add_all(
        [
            UserPreference(
                user_id=test_user.id,
                style_profile={"color_season": "warm-autumn"},
                color_favorites=["navy", "white"],
                color_avoid=["Forest Green", "red"],
            ),
            learned_profile(
                test_user.id,
                learned_color_scores={
                    "light-blue": 0.6,
                    "green": 0.5,
                    "white": 0.4,
                    "olive": 0.3,
                    "pink": -0.4,
                    "red": -0.5,
                    "navy": -0.6,
                },
            ),
            insight(test_user.id, "likes light blue", "color", "positive", {"color": "light-blue"}),
            insight(test_user.id, "gravitates towards minimalist styles"),
            insight(test_user.id, "wears 90% of suggestions", "overall", "positive"),
        ]
    )
    await db_session.commit()

    learned = await built_learning(db_session, test_user.id, shelf.id)

    assert learned["color_scores"] == {"white": 0.4, "olive": 0.3, "pink": -0.4, "red": -0.5}
    assert learned["insights"] == ["gravitates towards minimalist styles"]


async def test_learned_input_is_unchanged_without_learned_data(db_session, test_user, shelf):
    db_session.add(UserPreference(user_id=test_user.id, color_avoid=["red"]))
    await db_session.commit()

    assert await built_learning(db_session, test_user.id, shelf.id) == {
        "color_scores": None,
        "style_scores": None,
        "signal_counts": None,
        "weight": "weaker than direct garment experience",
    }
