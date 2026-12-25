"""The "wear with" and "never with" rules on a piece: the routes and the table."""

import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.considering import ItemPurchase
from app.models.item_rule import ItemRule
from app.models.outfit import Outfit, OutfitItem
from app.schemas.item_rule import ItemRuleCreate
from app.services.item_rule_service import ItemRuleService
from app.services.item_service import ItemService
from app.utils.timezone import get_user_today
from tests.migration_helpers import migration_downgrade
from tests.test_day_options import TEST_HANG_CEILING_SECONDS
from tests.test_family_feed import family_viewer
from tests.test_sock_suggestions import TEE, _save

JEANS, HAT = {"type": "jeans"}, {"type": "hat"}


def url(item, rule_id=None):
    return f"/api/v1/items/{item.id}/rules" + (f"/{rule_id}" if rule_id else "")


@pytest.fixture
def add(client, auth_headers):
    async def add_rule(item, kind, target, refused=None):
        named = {"target_type": target} if isinstance(target, str) else {}
        body = {"kind": kind, **(named or {"target_item_id": str(target.id)})}
        response = await client.post(url(item), json=body, headers=auth_headers)
        if refused is None:
            assert response.status_code == 201, response.text
        else:
            assert (response.status_code, response.json()["detail"]["error_code"]) == refused
        return response.json()

    return add_rule


@pytest.fixture
def listed(client, auth_headers):
    async def list_rules(item):
        response = await client.get(url(item), headers=auth_headers)
        assert response.status_code == 200, response.text
        rules = response.json()
        # The piece's own rules come first.
        assert [rule["theirs"] for rule in rules] == sorted(rule["theirs"] for rule in rules)
        return {
            (rule["kind"], rule["target_type"], (rule["piece"] or {}).get("id"), rule["theirs"])
            for rule in rules
        }

    return list_rules


async def _shelve(db_session, item, state="considering"):
    db_session.add(ItemPurchase(item_id=item.id, state=state))
    await db_session.commit()


async def _holders(db_session, *items):
    rules = select(ItemRule.item_id).where(ItemRule.item_id.in_([item.id for item in items]))
    return list(await db_session.scalars(rules))


async def test_a_never_is_listed_on_both_pieces_and_a_with_on_its_own_only(
    db_session, test_user, add, listed
):
    tee, jeans, hat = await _save(db_session, test_user, TEE, JEANS, HAT)
    created = await add(tee, "never", jeans)
    assert (created["item_id"], created["piece"]["id"]) == (str(tee.id), str(jeans.id))
    await add(tee, "with", hat)
    await add(tee, "with", "belt")
    await add(hat, "never", "jeans")
    assert await listed(tee) == {
        ("never", None, str(jeans.id), False),
        ("with", None, str(hat.id), False),
        ("with", "belt", None, False),
    }
    await add(jeans, "with", "belt")
    assert await listed(jeans) == {
        ("with", "belt", None, False),
        ("never", None, str(tee.id), True),
        ("never", "jeans", str(hat.id), True),
    }
    assert await listed(hat) == {("never", "jeans", None, False)}


async def test_a_listed_rule_says_whether_the_piece_at_the_other_end_is_archived(
    client, db_session, test_user, auth_headers, add
):
    tee, jeans, hat = await _save(db_session, test_user, TEE, JEANS, {**HAT, "is_archived": True})
    await add(tee, "never", jeans)
    await add(tee, "with", "belt")
    created = await add(tee, "with", hat)
    assert created["piece_archived"] is True

    async def archived(item):
        rules = (await client.get(url(item), headers=auth_headers)).json()
        return {(rule["piece"] or {}).get("id"): rule["piece_archived"] for rule in rules}

    assert await archived(tee) == {str(jeans.id): False, None: False, str(hat.id): True}
    tee.is_archived = True
    await db_session.commit()
    # The other end of a rule that another piece holds is that piece.
    assert await archived(jeans) == {str(tee.id): True}


async def test_only_an_owned_piece_lists_its_rules(
    client, db_session, test_user, auth_headers, add, listed
):
    tee, wished, passed, bought = await _save(db_session, test_user, TEE, JEANS, JEANS, JEANS)
    await add(tee, "never", "jeans")
    for item, state in ((wished, "considering"), (passed, "passed"), (bought, "bought")):
        await _shelve(db_session, item, state)
    for item in (wished, passed):
        response = await client.get(url(item), headers=auth_headers)
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["error_code"] == "RULE_PIECE_NOT_OWNED"
    assert await listed(bought) == {("never", "jeans", str(tee.id), True)}
    other = await family_viewer(db_session, test_user, name="Other")
    theirs = await _save(db_session, other, JEANS, JEANS)
    await _shelve(db_session, theirs[1])
    for item in theirs:
        assert (await client.get(url(item), headers=auth_headers)).status_code == 404


async def test_a_rule_is_deleted_on_the_piece_that_holds_it(
    client, db_session, test_user, auth_headers, add, listed
):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    rule_id = (await add(tee, "never", jeans))["id"]
    assert (await client.delete(url(jeans, rule_id), headers=auth_headers)).status_code == 404
    assert (await client.delete(url(tee, rule_id), headers=auth_headers)).status_code == 204
    assert await listed(tee) == await listed(jeans) == set()
    assert (await client.delete(url(tee, rule_id), headers=auth_headers)).status_code == 404


async def test_only_owned_pieces_can_be_named(db_session, test_user, add):
    other = await family_viewer(db_session, test_user, name="Other")
    (theirs,) = await _save(db_session, other, JEANS)
    tee, wished, archived = await _save(
        db_session, test_user, TEE, JEANS, {**JEANS, "is_archived": True}
    )
    await _shelve(db_session, wished)
    for target in (theirs, wished):
        await add(tee, "with", target, refused=(422, "RULE_TARGET_NOT_OWNED"))
    await add(tee, "never", tee, refused=(422, "RULE_ON_ITSELF"))
    await add(tee, "with", archived)
    for target in ("hat", tee):
        await add(wished, "never", target, refused=(422, "RULE_PIECE_NOT_OWNED"))


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "never", "target_type": "spaceship"},
        {"kind": "never", "target_type": "Jeans"},
        {"kind": "maybe", "target_type": "jeans"},
        {"kind": "with"},
        {"kind": "with", "target_type": "jeans", "target_item_id": str(uuid4())},
    ],
)
async def test_a_malformed_rule_is_refused(client, db_session, test_user, auth_headers, body):
    (tee,) = await _save(db_session, test_user, TEE)
    assert (await client.post(url(tee), json=body, headers=auth_headers)).status_code == 422


async def test_another_persons_rules_are_out_of_reach(client, db_session, test_user, auth_headers):
    # In the same family, who may see each other's pieces elsewhere.
    other = await family_viewer(db_session, test_user, name="Other")
    (theirs,) = await _save(db_session, other, TEE)
    rule = ItemRule(item_id=theirs.id, kind="never", target_type="jeans")
    db_session.add(rule)
    await db_session.commit()
    body = {"kind": "never", "target_type": "hat"}
    answers = [
        await client.get(url(theirs), headers=auth_headers),
        await client.post(url(theirs), json=body, headers=auth_headers),
        await client.delete(url(theirs, rule.id), headers=auth_headers),
    ]
    assert [answer.status_code for answer in answers] == [404, 404, 404]
    assert await _holders(db_session, theirs) == [theirs.id]


async def test_the_same_rule_twice_is_refused(db_session, test_user, add):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    for kind, target in (("never", jeans), ("with", "hat")):
        await add(tee, kind, target)
        await add(tee, kind, target, refused=(409, "RULE_EXISTS"))
    # "Never" already holds both ways.
    await add(jeans, "never", tee, refused=(409, "RULE_EXISTS"))


@pytest.mark.parametrize("with_first", [True, False])
@pytest.mark.parametrize(
    ("wanted", "banned"),
    [
        (("tee", "jeans"), ("tee", "jeans")),
        (("tee", "jeans"), ("jeans", "tee")),
        (("tee", "jeans"), ("tee", "type:jeans")),
        (("tee", "jeans"), ("jeans", "type:t-shirt")),
        (("tee", "type:jeans"), ("tee", "type:jeans")),
    ],
)
async def test_a_with_and_a_never_that_cannot_both_hold_are_refused(
    db_session, test_user, add, wanted, banned, with_first
):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    pieces = {"tee": tee, "jeans": jeans}
    rules = [
        (pieces[holder], kind, pieces.get(target, target.removeprefix("type:")))
        for kind, (holder, target) in (("with", wanted), ("never", banned))
    ]
    first, second = rules if with_first else reversed(rules)
    await add(*first)
    await add(*second, refused=(409, "RULE_CONFLICT"))


async def test_a_rule_waits_for_one_being_added_that_it_disagrees_with(
    db_session, session_maker, test_user
):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    wanted = ItemRuleCreate(kind="with", target_item_id=jeans.id)
    banned = ItemRuleCreate(kind="never", target_type="t-shirt")
    async with session_maker() as holding, session_maker() as rival:
        await ItemRuleService(holding).add(test_user.id, tee.id, wanted)
        holder, waiter = [
            await session.scalar(text("SELECT pg_backend_pid()")) for session in (holding, rival)
        ]
        second = asyncio.create_task(ItemRuleService(rival).add(test_user.id, jeans.id, banned))
        async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
            while not second.done() and not await db_session.scalar(
                text("SELECT CAST(:holder AS integer) = ANY(pg_blocking_pids(:waiter))"),
                {"holder": holder, "waiter": waiter},
            ):
                await asyncio.sleep(0)
        await holding.commit()
        with pytest.raises(HTTPException) as refusal:
            await second
    assert refusal.value.detail["error_code"] == "RULE_CONFLICT"


async def test_a_rule_does_not_wait_for_an_outfit_being_saved_with_its_pieces(
    db_session, session_maker, test_user
):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    owner_id = test_user.id
    outfit = Outfit(user_id=owner_id, occasion="casual")
    db_session.add(outfit)
    await db_session.commit()
    never = ItemRuleCreate(kind="never", target_item_id=jeans.id)
    async with session_maker() as saving, session_maker() as ruling:
        # Each holds what the other needs next, which would be a deadlock.
        saving.add(OutfitItem(outfit_id=outfit.id, item_id=tee.id, position=0))
        await saving.flush()
        async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
            await ItemRuleService(ruling).add(owner_id, tee.id, never)
            saving.add(OutfitItem(outfit_id=outfit.id, item_id=jeans.id, position=1))
            await saving.flush()
        await saving.commit()
        await ruling.commit()
    assert await _holders(db_session, tee) == [tee.id]
    worn = select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit.id)
    assert set(await db_session.scalars(worn)) == {tee.id, jeans.id}


async def test_wears_touch_their_pieces_in_the_order_a_rule_locks_them(db_session, test_user):
    ids = sorted((uuid4() for _ in range(4)), reverse=True)
    await _save(db_session, test_user, *({**TEE, "id": item_id} for item_id in ids))
    histories = await ItemService(db_session).record_wears(
        test_user.id, ids, get_user_today(test_user)
    )
    assert [history.item_id for history in histories] == ids[::-1]


async def test_never_with_one_piece_of_a_wanted_type_is_allowed(db_session, test_user, add):
    tee, jeans, other_tee = await _save(db_session, test_user, TEE, JEANS, TEE)
    await add(tee, "with", "jeans")
    await add(tee, "never", jeans)
    await add(other_tee, "with", jeans)


async def test_archiving_either_piece_keeps_the_rule(
    client, db_session, test_user, auth_headers, add
):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    await add(tee, "with", jeans)
    for item in (jeans, tee):
        response = await client.post(
            f"/api/v1/items/{item.id}/archive", json={}, headers=auth_headers
        )
        assert response.status_code == 200, response.text
        assert await _holders(db_session, tee) == [tee.id]


async def test_deleting_either_piece_removes_the_rule(
    client, db_session, test_user, auth_headers, add
):
    tee, jeans, hat = await _save(db_session, test_user, TEE, JEANS, HAT)
    await add(tee, "never", jeans)
    await add(jeans, "with", hat)
    await add(hat, "never", "belt")
    response = await client.delete(f"/api/v1/items/{jeans.id}", headers=auth_headers)
    assert response.status_code == 204, response.text
    assert await _holders(db_session, tee, jeans, hat) == [hat.id]


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "maybe", "target_type": "hat"},
        {"kind": "with"},
        {"item_id": "jeans", "kind": "with", "target_type": "hat", "target_item_id": "tee"},
        {"kind": "never", "target_item_id": "tee"},
        {"kind": "with", "target_item_id": "jeans"},
        {"kind": "never", "target_type": "belt"},
        {"item_id": "jeans", "kind": "never", "target_item_id": "tee"},
    ],
)
async def test_the_table_refuses_a_bad_rule(db_session, test_user, bad):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    ids = {"tee": tee.id, "jeans": jeans.id}
    db_session.add_all(
        [
            ItemRule(item_id=tee.id, kind="never", target_item_id=jeans.id),
            ItemRule(item_id=tee.id, kind="with", target_type="belt"),
        ]
    )
    await db_session.commit()
    values = {"item_id": "tee", **bad}
    db_session.add(ItemRule(**{key: ids.get(value, value) for key, value in values.items()}))
    with pytest.raises(IntegrityError, match="(ck|uq)_item_rules"):
        await db_session.flush()
    await db_session.rollback()


async def test_the_migration_goes_down_and_up(db_session, test_user, add, listed):
    tee, jeans = await _save(db_session, test_user, TEE, JEANS)
    await add(tee, "never", jeans)
    async with migration_downgrade(db_session, "e327a1b2c3d4"):
        assert await db_session.scalar(text("SELECT to_regclass('item_rules')")) is None
    for item in (tee, jeans):
        await db_session.refresh(item)
    assert await listed(tee) == set()
    await add(tee, "never", jeans)
