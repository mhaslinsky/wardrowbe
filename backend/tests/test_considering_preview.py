from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion, OutfitWear
from app.services.studio_service import StudioService
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today

pytestmark = pytest.mark.asyncio
PATH = "/api/v1/considering"


@pytest.fixture(autouse=True)
async def remove_test_account(db_session, test_user):
    from app.models.user import User

    user_id = test_user.id
    yield
    await db_session.rollback()
    await db_session.execute(delete(User).where(User.id == user_id))
    await db_session.commit()


async def fixture_items(db, user):
    items = [
        ClothingItem(user_id=user.id, type=kind, image_path="fixture.png", status=ItemStatus.ready)
        for kind in ("shirt", "underwear", "pants", "shoes", "shirt")
    ]
    db.add_all(items)
    await db.flush()
    db.add_all([ItemPurchase(item_id=item.id) for item in items[:2]])
    items[4].needs_wash = True
    await db.commit()
    return items


async def test_direct_preview_membership_and_lifecycle(client, auth_headers, db_session, test_user):
    anchor, underwear, pants, shoes, dirty = await fixture_items(db_session, test_user)
    for selected, companions in ((anchor, []), (underwear, []), (anchor, [pants, shoes, dirty])):
        response = await client.post(
            f"{PATH}/{selected.id}/outfits",
            headers=auth_headers,
            json={"companion_ids": [str(item.id) for item in companions]},
        )
        assert response.status_code == 201, response.text
        saved = response.json()
        assert {item["id"] for item in saved["items"]} == {
            str(selected.id),
            *(str(item.id) for item in companions),
        }
        assert saved["unowned_item_ids"] == [str(selected.id)]
        outfit_id = saved["id"]
    for action, body in (("passed", {"reason": "Fit"}), ("restore", None), ("bought", None)):
        assert (
            await client.post(f"{PATH}/{anchor.id}/{action}", headers=auth_headers, json=body)
        ).status_code == 200
        saved = (await client.get(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)).json()
        assert saved["unowned_item_ids"] == ([] if action == "bought" else [str(anchor.id)])
    listing = (await client.get("/api/v1/outfits", headers=auth_headers)).json()["outfits"]
    assert next(row for row in listing if row["id"] == outfit_id)["unowned_item_ids"] == []


@pytest.mark.parametrize(
    "invalid",
    [
        "duplicate",
        "anchor",
        "shelf",
        "missing",
        "malformed",
        "unready",
        "archived",
        "passed",
        "foreign",
        "too_many",
    ],
)
async def test_direct_preview_rejects_invalid_companions(
    client, auth_headers, db_session, test_user, invalid
):
    from app.models.user import User
    from tests.identity_helpers import add_users_with_identities

    anchor, shelf, companion, _, _ = await fixture_items(db_session, test_user)
    ids = [str(companion.id)]
    if invalid == "duplicate":
        ids *= 2
    elif invalid == "anchor":
        ids = [str(anchor.id)]
    elif invalid == "shelf":
        ids = [str(shelf.id)]
    elif invalid == "missing":
        ids = [str(uuid4())]
    elif invalid == "malformed":
        ids = ["bad-id"]
    elif invalid == "too_many":
        ids = [str(uuid4()) for _index in range(20)]
    elif invalid == "unready":
        companion.status = ItemStatus.processing
    elif invalid == "archived":
        companion.is_archived = True
    elif invalid == "passed":
        db_session.add(ItemPurchase(item_id=companion.id, state="passed"))
    elif invalid == "foreign":
        other = User(id=uuid4(), email=f"{uuid4()}@example.invalid", display_name="Other")
        other.external_id = str(other.id)
        await add_users_with_identities(db_session, other)
        companion.user_id = other.id
    await db_session.commit()
    before = await db_session.scalar(
        select(func.count()).select_from(Outfit).where(Outfit.user_id == test_user.id)
    )
    response = await client.post(
        f"{PATH}/{anchor.id}/outfits", headers=auth_headers, json={"companion_ids": ids}
    )
    assert response.status_code == 422, response.text
    assert (
        await db_session.scalar(
            select(func.count()).select_from(Outfit).where(Outfit.user_id == test_user.id)
        )
        == before
    )


async def test_direct_preview_auth_anchor_and_wear_safeguards(
    client, auth_headers, db_session, test_user
):
    anchor, _, companion, _, _ = await fixture_items(db_session, test_user)
    route = f"{PATH}/{anchor.id}/outfits"
    assert (await client.post(route, json={})).status_code == 401
    assert (
        await client.post(f"{PATH}/{uuid4()}/outfits", headers=auth_headers, json={})
    ).status_code == 404
    response = await client.post(route, headers=auth_headers, json={})
    assert response.status_code == 201, response.text
    outfit_id = response.json()["id"]
    for suffix, payload in (
        ("wore", {"date": date.today().isoformat()}),
        ("feedback", {"worn": True, "accepted": True}),
    ):
        rejected = await client.post(
            f"/api/v1/outfits/{outfit_id}/{suffix}", headers=auth_headers, json=payload
        )
        assert rejected.status_code in (403, 422), rejected.text
    rejected = await client.post(
        "/api/v1/outfits/studio",
        headers=auth_headers,
        json={
            "items": [str(anchor.id), str(companion.id)],
            "occasion": "casual",
            "mark_worn": True,
        },
    )
    assert rejected.status_code in (403, 422), rejected.text
    await db_session.rollback()
    await db_session.refresh(test_user)
    await db_session.refresh(anchor)
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(UserFeedback)
            .join(Outfit)
            .where(Outfit.user_id == test_user.id, UserFeedback.worn_at.is_not(None))
        )
        == 0
    )
    assert (
        await client.post(
            f"{PATH}/{anchor.id}/passed", headers=auth_headers, json={"reason": "Fit"}
        )
    ).status_code == 200
    assert (await client.post(route, headers=auth_headers, json={})).status_code == 409


async def test_preview_learning_stays_unchanged_until_bought(
    client, auth_headers, db_session, test_user
):
    from app.models.learning import ItemPairScore, OutfitPerformance, UserLearningProfile
    from app.services.learning_service import LearningService

    anchor, _, companion, _, _ = await fixture_items(db_session, test_user)
    response = await client.post(
        f"{PATH}/{anchor.id}/outfits",
        headers=auth_headers,
        json={"companion_ids": [str(companion.id)]},
    )
    assert response.status_code == 201, response.text
    outfit_id = response.json()["id"]
    from uuid import UUID

    async def learning_rows():
        return [
            list(
                (
                    await db_session.execute(
                        select(model.__table__).where(model.user_id == test_user.id)
                    )
                ).all()
            )
            for model in (UserLearningProfile, OutfitPerformance, ItemPairScore)
        ]

    await db_session.commit()
    baseline = await learning_rows()
    for action in (None, "passed", "restore"):
        if action:
            transition = await client.post(
                f"{PATH}/{anchor.id}/{action}",
                headers=auth_headers,
                json={"reason": "Fit"} if action == "passed" else None,
            )
            assert transition.status_code == 200
            await db_session.commit()
        await LearningService(db_session).process_feedback(UUID(outfit_id), test_user.id)
        assert await learning_rows() == baseline
        missing_photo = await client.post(
            f"/api/v1/outfits/{outfit_id}/preview", headers=auth_headers
        )
        await db_session.refresh(test_user)
        await db_session.refresh(anchor)
        await db_session.refresh(companion)
        assert missing_photo.status_code == 409
        assert missing_photo.json()["detail"] == "NO_PREVIEW_PHOTO"
        assert await learning_rows() == baseline
    assert (
        await client.post(f"{PATH}/{anchor.id}/bought", headers=auth_headers)
    ).status_code == 200
    worn = await client.post(
        f"/api/v1/outfits/{outfit_id}/wear-today", headers=auth_headers, json={}
    )
    assert worn.status_code == 200, worn.text
    assert worn.json()["unowned_item_ids"] == []
    await db_session.refresh(anchor)
    await db_session.refresh(companion)
    assert anchor.wear_count == companion.wear_count == 1
    learned = await learning_rows()
    assert learned != baseline
    assert learned[0] and learned[1] and learned[2]


@pytest.mark.parametrize("state", ["bought", "passed", "unready", "archived"])
async def test_direct_preview_rejects_unavailable_anchor(
    client, auth_headers, db_session, test_user, state
):
    anchor, *_rest = await fixture_items(db_session, test_user)
    if state in ("bought", "passed"):
        purchase = await db_session.get(ItemPurchase, anchor.id)
        purchase.state = state
    elif state == "unready":
        anchor.status = ItemStatus.processing
    else:
        anchor.is_archived = True
    await db_session.commit()
    response = await client.post(f"{PATH}/{anchor.id}/outfits", headers=auth_headers, json={})
    assert response.status_code == (409 if state in ("bought", "passed") else 422)


@pytest.mark.parametrize(
    "action",
    [
        "wore",
        "wore-instead",
        "feedback",
        "accept",
        "reject",
        "feedback-accept",
        "skip",
        "wear-today",
        "selfie",
    ],
)
async def test_unowned_source_refuses_wear_overrides_and_acceptance(
    client, auth_headers, db_session, test_user, action
):
    from uuid import UUID

    from app.utils.timezone import get_user_today

    anchor, _, companion, *_rest = await fixture_items(db_session, test_user)
    user_id, anchor_id = test_user.id, anchor.id
    created = await client.post(f"{PATH}/{anchor.id}/outfits", headers=auth_headers, json={})
    outfit_id = created.json()["id"]
    await db_session.commit()
    payload = {
        "wore": {"date": get_user_today(test_user).isoformat(), "item_ids": [str(anchor.id)]},
        "wore-instead": {"items": [str(anchor.id)]},
        "feedback": {"actually_worn": False, "wore_instead_items": [str(anchor.id)]},
        "feedback-accept": {"accepted": True},
        "wear-today": {},
        "selfie": {"request_id": str(uuid4()), "item_ids": [str(anchor.id)]},
    }.get(action, {})
    suffix = "feedback" if action == "feedback-accept" else action
    endpoint = (
        "/api/v1/selfie/confirm" if action == "selfie" else f"/api/v1/outfits/{outfit_id}/{suffix}"
    )
    response = await client.post(endpoint, headers=auth_headers, json=payload)
    assert response.status_code == (
        403 if action in ("wore", "wore-instead", "feedback", "wear-today", "selfie") else 422
    ), response.text
    assert (await db_session.get(Outfit, UUID(outfit_id))).status == "pending"
    assert (
        await db_session.scalar(
            select(func.count()).select_from(Outfit).where(Outfit.user_id == user_id)
        )
        == 1
    )
    await db_session.refresh(companion)
    assert companion.wear_count == 0
    assert (
        await client.post(f"{PATH}/{anchor_id}/bought", headers=auth_headers)
    ).status_code == 200
    allowed = await client.post(endpoint, headers=auth_headers, json=payload)
    assert allowed.status_code == 200, allowed.text


async def test_suggest_options_batches_purchase_queries(
    client, auth_headers, db_session, test_user
):
    from unittest.mock import AsyncMock, patch

    from sqlalchemy import event

    _, _, companion, *_rest = await fixture_items(db_session, test_user)
    outfits = [
        await StudioService(db_session).create_from_scratch(
            test_user, [companion.id], "casual", None, None, False, None
        )
        for _index in range(3)
    ]
    await db_session.commit()
    outfits = [await StudioService(db_session).get_full_outfit(outfit.id) for outfit in outfits]
    membership_queries = []

    def observe(_connection, _cursor, _statement, _parameters, context, _executemany):
        statement = context.compiled.statement if context.compiled else None
        if getattr(statement, "is_select", False) and any(
            getattr(source, "name", None) == "item_purchases"
            for source in statement.get_final_froms()
        ):
            membership_queries.append(statement)

    event.listen(db_session.bind.sync_engine, "before_cursor_execute", observe)
    try:
        counts = []
        for count in (1, 3):
            membership_queries.clear()
            with patch(
                "app.services.recommendation_service.RecommendationService.generate_recommendations",
                AsyncMock(return_value=outfits[:count]),
            ):
                response = await client.post(
                    "/api/v1/outfits/suggest-options",
                    headers=auth_headers,
                    json={"occasion": "casual"},
                )
            assert response.status_code == 200, response.text
            counts.append(len(membership_queries))
        assert counts == [1, 1]
    finally:
        event.remove(db_session.bind.sync_engine, "before_cursor_execute", observe)


@pytest.mark.parametrize("shelf_state", ["considering", "passed"])
@pytest.mark.parametrize("signal", ["accepted", "rejected", "feedback", "worn", "none"])
async def test_patch_shelf_membership_preserves_prior_signals(
    client, auth_headers, db_session, test_user, shelf_state, signal
):
    from app.services.learning_service import LearningService

    anchor, _, owned, *_rest = await fixture_items(db_session, test_user)
    owned.primary_color = "navy"
    purchase = await db_session.get(ItemPurchase, anchor.id)
    purchase.state = shelf_state
    outfit = Outfit(
        user_id=test_user.id,
        occasion="casual",
        source=OutfitSource.manual,
        status=OutfitStatus(signal) if signal in ("accepted", "rejected") else OutfitStatus.pending,
    )
    db_session.add(outfit)
    await db_session.flush()
    db_session.add(OutfitItem(outfit_id=outfit.id, item_id=owned.id, position=0))
    if signal in ("feedback", "worn"):
        db_session.add(
            UserFeedback(
                outfit_id=outfit.id,
                accepted=True,
                worn_at=date.today() if signal == "worn" else None,
            )
        )
    await db_session.commit()
    profile = await LearningService(db_session).recompute_learning_profile(test_user.id)
    before = (profile.feedback_count, profile.learned_color_scores)
    response = await client.patch(
        f"/api/v1/outfits/{outfit.id}", headers=auth_headers, json={"items": [str(anchor.id)]}
    )
    if signal == "none":
        assert response.status_code == 200, response.text
        assert response.json()["unowned_item_ids"] == [str(anchor.id)]
    else:
        assert response.status_code == 409, response.text
        assert "copy" in response.text.lower()
        saved = await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)
        assert [item["id"] for item in saved.json()["items"]] == [str(owned.id)]
        rebuilt = await LearningService(db_session).recompute_learning_profile(test_user.id)
        assert (rebuilt.feedback_count, rebuilt.learned_color_scores) == before


async def outfit_rows(db, user_id):
    rows = await db.scalars(
        select(Outfit).where(Outfit.user_id == user_id).execution_options(populate_existing=True)
    )
    return list(rows)


async def preview(client, headers, anchor, *companions):
    response = await client.post(
        f"{PATH}/{anchor.id}/outfits",
        headers=headers,
        json={"companion_ids": [str(item.id) for item in companions]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def key_of(*items):
    return ",".join(sorted(str(item.id) for item in items))


async def test_direct_preview_returns_the_matching_outfit_unchanged(
    client, auth_headers, db_session, test_user
):
    anchor, _, pants, *_rest = await fixture_items(db_session, test_user)
    record = Outfit(
        user_id=test_user.id,
        occasion="work",
        name="Fridays",
        source=OutfitSource.external,
        status=OutfitStatus.rejected,
        scheduled_for=date(2026, 1, 5),
        identity_key=key_of(anchor, pants),
        items=[OutfitItem(item_id=item.id, position=0) for item in (anchor, pants)],
    )
    db_session.add(record)
    await db_session.commit()

    async def snapshot():
        [row] = await outfit_rows(db_session, test_user.id)
        return {column.name: getattr(row, column.name) for column in Outfit.__table__.columns}

    before = await snapshot()
    assert (await preview(client, auth_headers, anchor, pants))["id"] == str(record.id)
    assert await snapshot() == before


async def test_direct_preview_twice_is_one_unsaved_keyed_row(
    client, auth_headers, db_session, test_user
):
    anchor, _, pants, *_rest = await fixture_items(db_session, test_user)
    first = await preview(client, auth_headers, anchor, pants)
    assert (await preview(client, auth_headers, anchor, pants))["id"] == first["id"]
    [row] = await outfit_rows(db_session, test_user.id)
    assert row.identity_key == key_of(anchor, pants)
    assert (row.source, row.source_item_id) == (OutfitSource.manual, anchor.id)
    assert (row.scheduled_for, row.saved_at) == (None, None)


@pytest.mark.parametrize("later", ["save", "wear"])
async def test_bought_preview_stays_unsaved_until_the_same_row_is_used(
    client, auth_headers, db_session, test_user, later
):
    anchor, _, pants, *_rest = await fixture_items(db_session, test_user)
    preview_id = (await preview(client, auth_headers, anchor, pants))["id"]
    bought = await client.post(f"{PATH}/{anchor.id}/bought", headers=auth_headers)
    assert bought.status_code == 200, bought.text

    async def listed(query):
        response = await client.get(f"/api/v1/outfits?{query}", headers=auth_headers)
        assert response.status_code == 200, response.text
        return [row["id"] for row in response.json()["outfits"]]

    assert await listed("is_lookbook=true") == []
    records = await client.get("/api/v1/outfit-records", headers=auth_headers)
    assert records.status_code == 200, records.text
    assert records.json()["total"] == 0

    if later == "save":
        await db_session.refresh(test_user)
        saved = await StudioService(db_session).create_from_scratch(
            test_user, [anchor.id, pants.id], "casual", None, None, False, None, save=True
        )
        await db_session.commit()
        assert str(saved.id) == preview_id
        assert await listed("is_lookbook=true") == [preview_id]
    else:
        response = await client.post(
            "/api/v1/outfits/studio",
            headers=auth_headers,
            json={
                "items": [str(anchor.id), str(pants.id)],
                "occasion": "casual",
                "mark_worn": True,
            },
        )
        assert response.status_code == 201, response.text
        wear = await db_session.scalar(select(OutfitWear).where(OutfitWear.user_id == test_user.id))
        assert str(wear.outfit_id) == preview_id


async def considering(db, user, *kinds):
    """One new item per kind, each on the Considering shelf."""
    items = [
        ClothingItem(user_id=user.id, type=kind, image_path="fixture.png", status=ItemStatus.ready)
        for kind in kinds
    ]
    db.add_all(items)
    await db.flush()
    db.add_all([ItemPurchase(item_id=item.id) for item in items])
    await db.commit()
    return items


async def test_owned_pieces_stay_wearable_after_a_ride_along_preview(
    client, auth_headers, db_session, test_user
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    preview_id = (await preview(client, auth_headers, socks, pants, shoes))["id"]

    async def snapshot():
        row = await db_session.scalar(
            select(Outfit)
            .where(Outfit.id == UUID(preview_id))
            .execution_options(populate_existing=True)
        )
        return {column.name: getattr(row, column.name) for column in Outfit.__table__.columns}

    before = await snapshot()
    await db_session.refresh(test_user)
    suggestion = await SuggestionService(db_session).record(
        test_user,
        [
            {"item_id": str(item.id), "layer_type": None, "position": position}
            for position, item in enumerate((pants, shoes))
        ],
        "on_demand",
        get_user_today(test_user),
        None,
        "casual",
        None,
        None,
    )
    suggestion_id = suggestion.id
    await db_session.commit()

    worn = await client.post(
        f"/api/v1/suggestions/{suggestion_id}/wear", headers=auth_headers, json={}
    )
    assert worn.status_code == 200, worn.text
    wear = await db_session.scalar(select(OutfitWear).where(OutfitWear.user_id == test_user.id))
    assert str(wear.outfit_id) != preview_id
    stored = await db_session.get(OutfitSuggestion, suggestion_id, populate_existing=True)
    assert stored.outfit_id == wear.outfit_id
    assert await snapshot() == before


async def test_a_belt_preview_always_holds_its_belt(client, auth_headers, db_session, test_user):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    brown, black = await considering(db_session, test_user, "belt", "belt")
    db_session.add(
        Outfit(
            user_id=test_user.id,
            occasion="work",
            identity_key=key_of(pants, shoes),
            items=[OutfitItem(item_id=item.id, position=0) for item in (pants, shoes)],
        )
    )
    await db_session.commit()

    first = await preview(client, auth_headers, brown, pants, shoes)
    again = await preview(client, auth_headers, brown, pants, shoes)
    other = await preview(client, auth_headers, black, pants, shoes)

    assert first["id"] == again["id"] != other["id"]
    for reply, belt in ((first, brown), (other, black)):
        assert {item["id"] for item in reply["items"]} == {
            str(item.id) for item in (belt, pants, shoes)
        }
    assert len(await outfit_rows(db_session, test_user.id)) == 3


async def keyed(db, user, pieces, key_pieces=None):
    row = Outfit(
        user_id=user.id,
        occasion="casual",
        identity_key=key_of(*(key_pieces or pieces)),
        items=[OutfitItem(item_id=item.id, position=place) for place, item in enumerate(pieces)],
    )
    db.add(row)
    await db.commit()
    return row


async def held(db, outfit_id):
    return set(
        await db.scalars(select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit_id))
    )


async def test_a_suggestion_on_an_outfit_with_unowned_socks_is_worn_without_them(
    client, auth_headers, db_session, test_user
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    record = await keyed(db_session, test_user, [pants, shoes, socks], [pants, shoes])
    record_id, everything = record.id, {pants.id, shoes.id, socks.id}
    await db_session.refresh(test_user)
    suggestion = await SuggestionService(db_session).record(
        test_user,
        [
            {"item_id": str(item.id), "layer_type": None, "position": place}
            for place, item in enumerate((pants, shoes))
        ],
        "on_demand",
        get_user_today(test_user),
        None,
        "casual",
        None,
        None,
    )
    assert suggestion.outfit_id == record_id
    suggestion_id = suggestion.id
    worn_socks = {"item_ids": [str(pants.id), str(shoes.id), str(socks.id)]}
    await db_session.commit()
    url = f"/api/v1/suggestions/{suggestion_id}/wear"

    refused = await client.post(url, headers=auth_headers, json=worn_socks)
    assert refused.status_code == 403, refused.text
    refused = await client.post(
        f"/api/v1/outfits/{record_id}/wear-today", headers=auth_headers, json={}
    )
    assert refused.status_code == 403, refused.text

    worn = await client.post(url, headers=auth_headers, json={})
    assert worn.status_code == 200, worn.text
    wear = await db_session.scalar(select(OutfitWear).where(OutfitWear.user_id == test_user.id))
    assert wear.outfit_id == record_id
    assert await held(db_session, record_id) == everything


@pytest.mark.parametrize("existing", [True, False], ids=["outfit-exists", "no-outfit"])
async def test_saving_a_bought_preview_never_makes_a_second_outfit_of_its_pieces(
    client, auth_headers, db_session, test_user, existing
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    preview_id = UUID((await preview(client, auth_headers, socks, pants, shoes))["id"])
    other_id = (await keyed(db_session, test_user, [pants, shoes])).id if existing else None
    normal_key = key_of(pants, shoes)
    bought = await client.post(f"{PATH}/{socks.id}/bought", headers=auth_headers)
    assert bought.status_code == 200, bought.text
    target = other_id if existing else preview_id
    # The purchase itself leaves one outfit of these pieces.
    [row] = await outfit_rows(db_session, test_user.id)
    assert (row.id, row.identity_key) == (target, normal_key)

    response = await client.post(
        f"/api/v1/outfits/{target}/clone-to-lookbook",
        headers=auth_headers,
        json={"name": "Kept"},
    )

    assert response.status_code in (200, 201), response.text
    assert response.json()["id"] == str(target)
    saved = [row for row in await outfit_rows(db_session, test_user.id) if row.saved_at is not None]
    assert [(row.id, row.identity_key) for row in saved] == [(target, normal_key)]


async def test_similar_outfits_leave_out_outfits_with_unowned_pieces(
    client, auth_headers, db_session, test_user
):
    _, _, pants, shoes, shirt = await fixture_items(db_session, test_user)
    boots = ClothingItem(
        user_id=test_user.id, type="shoes", image_path="fixture.png", status=ItemStatus.ready
    )
    db_session.add(boots)
    [unowned] = await considering(db_session, test_user, "shoes")
    viewed = await keyed(db_session, test_user, [shirt, pants, shoes])
    viewed_id = viewed.id
    owned_id = (await keyed(db_session, test_user, [shirt, pants, boots])).id
    await keyed(db_session, test_user, [shirt, pants, unowned])

    response = await client.get(f"/api/v1/outfit-records/{viewed_id}", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["similar"]] == [str(owned_id)]


async def buy(client, headers, item):
    response = await client.post(f"{PATH}/{item.id}/bought", headers=headers)
    assert response.status_code == 200, response.text


async def saved_outfits(db, user_id):
    return {row.id: row for row in await outfit_rows(db, user_id) if row.saved_at is not None}


async def test_buying_a_piece_gives_its_outfits_their_normal_key(
    client, auth_headers, db_session, test_user
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    preview_id = UUID((await preview(client, auth_headers, socks, pants, shoes))["id"])
    normal_key = key_of(pants, shoes)

    await buy(client, auth_headers, socks)

    [row] = await outfit_rows(db_session, test_user.id)
    assert (row.id, row.identity_key) == (preview_id, normal_key)


@pytest.mark.parametrize("edit", ["name", "name-and-items"])
async def test_renaming_a_bought_preview_edits_the_outfit_of_its_pieces(
    client, auth_headers, db_session, test_user, edit
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    preview_id = UUID((await preview(client, auth_headers, socks, pants, shoes))["id"])
    twin_id = (await keyed(db_session, test_user, [pants, shoes])).id
    body = {"name": "Office"}
    if edit == "name-and-items":
        body["items"] = [str(item.id) for item in (socks, pants, shoes)]
    await buy(client, auth_headers, socks)

    followed = await client.get(f"/api/v1/outfits/{preview_id}", headers=auth_headers)
    assert followed.json()["id"] == str(twin_id)

    response = await client.patch(f"/api/v1/outfits/{twin_id}", headers=auth_headers, json=body)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(twin_id)
    names = {row.id: row.name for row in await outfit_rows(db_session, test_user.id)}
    assert names == {twin_id: "Office"}


@pytest.mark.parametrize("deleted", [False, True], ids=["bought", "bought-then-deleted"])
async def test_saving_an_agents_outfit_after_buying_keeps_one_saved_outfit_of_its_pieces(
    client, auth_headers, db_session, test_user, deleted
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    authored = await client.post(
        "/api/v1/outfits/suggestions",
        headers=auth_headers,
        json={"items": [str(item.id) for item in (socks, pants, shoes)], "occasion": "casual"},
    )
    assert authored.status_code == 201, authored.text
    authored_id = authored.json()["id"]
    await db_session.commit()
    twin_id = (await keyed(db_session, test_user, [pants, shoes])).id
    await client.post(f"/api/v1/outfits/{twin_id}/save", headers=auth_headers)
    await buy(client, auth_headers, socks)
    if deleted:
        removed = await client.delete(f"/api/v1/items/{socks.id}", headers=auth_headers)
        assert removed.status_code in (200, 204), removed.text

    response = await client.post(f"/api/v1/outfits/{authored_id}/save", headers=auth_headers)

    # The purchase merged the two at once, and only reading follows an old ID.
    assert response.status_code == 404, response.text
    redirect = await db_session.get(OutfitIdMap, UUID(authored_id), populate_existing=True)
    assert redirect.new_outfit_id == twin_id
    followed = await client.get(f"/api/v1/outfits/{authored_id}", headers=auth_headers)
    assert followed.json()["id"] == str(twin_id)
    assert list(await saved_outfits(db_session, test_user.id)) == [twin_id]


async def test_saving_after_the_considered_item_is_deleted_takes_the_normal_key(
    client, auth_headers, db_session, test_user
):
    _, _, pants, shoes, _ = await fixture_items(db_session, test_user)
    [socks] = await considering(db_session, test_user, "socks")
    preview_id = UUID((await preview(client, auth_headers, socks, pants, shoes))["id"])
    normal_key = key_of(pants, shoes)
    removed = await client.delete(f"/api/v1/items/{socks.id}", headers=auth_headers)
    assert removed.status_code in (200, 204), removed.text

    response = await client.post(f"/api/v1/outfits/{preview_id}/save", headers=auth_headers)

    assert response.status_code == 200, response.text
    saved = await saved_outfits(db_session, test_user.id)
    assert [(row.id, row.identity_key) for row in saved.values()] == [(preview_id, normal_key)]
