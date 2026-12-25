"""The hints Build shows: which rule the picked pieces break, and the socks that would mend it."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from app.models.considering import ItemPurchase
from app.models.item import ItemStatus
from app.models.preference import UserPreference
from tests.test_family_feed import family_viewer
from tests.test_sock_suggestions import CHINOS_30, SNEAKERS, TEE, _save, socks

URL = "/api/v1/outfit-hints"
CROPPED = {"type": "pants", "name": "Cropped pants"}
SHORTS = {"type": "shorts"}
BOOTS = {"type": "boots"}
OXFORDS = {"type": "shoes", "name": "Oxford"}


async def _hints(client, headers, ids, **params):
    response = await client.get(
        URL, params={"items": [str(item_id) for item_id in ids], **params}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["hints"]


def _pairs(hint):
    return [pair["id"] for pair in hint["socks"]]


@pytest.mark.parametrize(
    ("code", "asking", "others", "worn", "fits", "wrong"),
    [
        ("cropped_bottom", CROPPED, [TEE], "no-show", ["crew", "knee-high"], "ankle"),
        ("boots", BOOTS, [TEE], "ankle", ["crew", "knee-high"], "no-show"),
        ("dress_shoes", OXFORDS, [TEE], "ankle", ["crew", "knee-high"], "no-show"),
        ("shorts_low_sneakers", SHORTS, [SNEAKERS], "crew", ["ankle", "no-show"], "knee-high"),
    ],
)
async def test_each_rule_names_its_pieces_and_offers_only_socks_that_fit(
    client, db_session, test_user, auth_headers, code, asking, others, worn, fits, wrong
):
    asks, pair, *rest = await _save(
        db_session, test_user, asking, socks(worn), *others, *map(socks, fits), socks(wrong)
    )
    picked = [asks, pair, *rest[: len(others)]]
    fitting = rest[len(others) : -1]
    (hint,) = await _hints(client, auth_headers, [piece.id for piece in picked])
    assert (hint["code"], hint["asked_by"], hint["broken_by"]) == (
        code,
        str(asks.id),
        str(pair.id),
    )
    assert set(_pairs(hint)) == {str(piece.id) for piece in fitting}
    assert hint["socks"][0]["image_url"]


async def test_no_socks_or_socks_that_fit_give_no_hint(client, db_session, test_user, auth_headers):
    boots, crew = await _save(db_session, test_user, BOOTS, socks("crew"))
    assert await _hints(client, auth_headers, [boots.id]) == []
    assert await _hints(client, auth_headers, [boots.id, crew.id]) == []


async def test_ids_that_are_unknown_or_somebody_elses_are_left_out(
    client, db_session, test_user, auth_headers
):
    stranger = await family_viewer(db_session, test_user, name="Stranger", own_family=True)
    foreign_boots, _ = await _save(db_session, stranger, BOOTS, socks("crew"))
    boots, low = await _save(db_session, test_user, BOOTS, socks("ankle"))
    assert await _hints(client, auth_headers, [foreign_boots.id, uuid4(), low.id]) == []
    (hint,) = await _hints(client, auth_headers, [foreign_boots.id, uuid4(), low.id, boots.id])
    assert hint["asked_by"] == str(boots.id)
    assert _pairs(hint) == []


async def test_a_family_members_closet_is_read_with_their_own_inseam(
    client, db_session, test_user, auth_headers
):
    test_user.body_measurements = {"inseam": 76.2}
    member = await family_viewer(db_session, test_user, name="Member")
    member.body_measurements = {"inseam": 81.3}
    await _save(db_session, test_user, socks("crew"))
    chinos, low, crew = await _save(db_session, member, CHINOS_30, socks("ankle"), socks("crew"))
    picked = [chinos.id, low.id]
    assert await _hints(client, auth_headers, picked) == []
    (hint,) = await _hints(client, auth_headers, picked, family_member_id=str(member.id))
    assert hint["code"] == "cropped_bottom"
    assert _pairs(hint) == [str(crew.id)]

    member.body_measurements = {"inseam": 76.2}
    await db_session.commit()
    assert await _hints(client, auth_headers, picked, family_member_id=str(member.id)) == []


async def test_a_closet_outside_the_family_is_refused(client, db_session, test_user, auth_headers):
    stranger = await family_viewer(db_session, test_user, name="Stranger", own_family=True)
    response = await client.get(
        URL,
        params={"items": str(uuid4()), "family_member_id": str(stranger.id)},
        headers=auth_headers,
    )
    assert response.status_code == 403
    assert (await client.get(URL, params={"items": str(uuid4())})).status_code == 401


async def test_only_clean_owned_usable_socks_are_offered(
    client, db_session, test_user, auth_headers
):
    boots, low, clean, wished, unwanted, *_ = await _save(
        db_session,
        test_user,
        BOOTS,
        socks("ankle"),
        *[socks("crew")] * 3,
        socks("crew", needs_wash=True),
        socks("crew", is_archived=True),
        socks("crew", indoor_only=True),
        socks("crew", status=ItemStatus.processing),
        {"type": "tights", "subtype": "crew"},
    )
    db_session.add(ItemPurchase(item_id=wished.id, state="considering"))
    db_session.add(UserPreference(user_id=test_user.id, excluded_item_ids=[unwanted.id]))
    await db_session.commit()
    (hint,) = await _hints(client, auth_headers, [boots.id, low.id])
    assert _pairs(hint) == [str(clean.id)]


async def test_the_best_six_pairs_come_first(client, db_session, test_user, auth_headers):
    worn = [
        (90, None),
        (50, "very-casual"),
        (1, "formal"),
        (3, "formal"),
        (2, "formal"),
        (7, "casual"),
        (8, "casual"),
    ]
    # The most worn pairs get the last ids, so that the order cannot come from the ids.
    ids = dict(zip(sorted(worn), sorted(uuid4() for _ in worn), strict=True))
    oxfords, low, *pairs = await _save(
        db_session,
        test_user,
        {**OXFORDS, "formality": "formal"},
        socks("ankle"),
        *(socks("crew", id=ids[pair], wear_count=pair[0], formality=pair[1]) for pair in worn),
    )
    (hint,) = await _hints(client, auth_headers, [oxfords.id, low.id])
    assert _pairs(hint) == [str(pairs[place].id) for place in (3, 4, 2, 6, 5, 1)]


async def test_a_hint_writes_nothing(client, db_session, async_engine, test_user, auth_headers):
    boots, low, _ = await _save(db_session, test_user, BOOTS, socks("ankle"), socks("crew"))
    statements = []

    def note(_connection, _cursor, statement, *_rest):
        statements.append(statement.lstrip().split()[0].upper())

    event.listen(async_engine.sync_engine, "before_cursor_execute", note)
    try:
        assert await _hints(client, auth_headers, [boots.id, low.id])
    finally:
        event.remove(async_engine.sync_engine, "before_cursor_execute", note)
    assert "SELECT" in statements
    assert set(statements) <= {"SELECT", "SAVEPOINT", "RELEASE"}
