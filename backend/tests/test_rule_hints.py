"""The hints Build gets for a person's own rules, and the pieces that would mend them."""

import pytest
from sqlalchemy import event

from app.models.item import ItemStatus
from tests.test_item_rules import HAT, JEANS, _shelve
from tests.test_item_rules import add as add
from tests.test_item_rules import listed as listed
from tests.test_outfit_hints import _hints
from tests.test_sock_suggestions import CHINOS_30, TEE, _save, socks


class TestHints:
    async def _codes(self, client, headers, *pieces):
        hints = await _hints(client, headers, [piece.id for piece in pieces])
        return [(hint["code"], hint["asked_by"], hint["broken_by"]) for hint in hints]

    async def test_never_offers_pieces_worn_in_the_same_place(
        self, client, db_session, test_user, auth_headers, add
    ):
        tee, jeans, chinos, washing, hat, banned = await _save(
            db_session,
            test_user,
            *(TEE, JEANS, {"type": "chinos"}, {"type": "chinos", "needs_wash": True}, HAT),
            {"type": "skirt"},
        )
        await add(tee, "never", jeans)
        await add(banned, "never", tee)
        (hint,) = await _hints(client, auth_headers, [jeans.id, tee.id])
        assert (hint["code"], hint["asked_by"]) == ("never_with", str(tee.id))
        assert (hint["broken_by"], hint["socks"]) == (str(jeans.id), [])
        assert [piece["id"] for piece in hint["fixes"]] == [str(chinos.id)]

    async def test_with_offers_its_clean_owned_targets(
        self, client, db_session, test_user, auth_headers, add
    ):
        tee, jeans, *hats = await _save(
            db_session,
            test_user,
            *(TEE, JEANS, HAT, HAT),
            *({**HAT, **state} for state in ({"needs_wash": True}, {"indoor_only": True})),
            {**HAT, "status": ItemStatus.processing},
        )
        await _shelve(db_session, hats[1])
        await add(tee, "with", "hat")
        (hint,) = await _hints(client, auth_headers, [tee.id, jeans.id])
        assert (hint["code"], hint["asked_by"]) == ("wear_with", str(tee.id))
        assert (hint["broken_by"], hint["socks"]) == (None, [])
        assert [piece["id"] for piece in hint["fixes"]] == [str(hats[0].id)]
        assert await self._codes(client, auth_headers, tee, hats[2]) == []

    @pytest.mark.parametrize("kind", ["hat", "tie", "underwear"])
    async def test_a_piece_worn_beside_others_must_go_with_the_one_of_its_kind(
        self, client, db_session, test_user, auth_headers, add, kind
    ):
        tee, worn, banned, free = await _save(db_session, test_user, TEE, *[{"type": kind}] * 3)
        for target in (banned, free):
            await add(tee, "with", target)
        await add(banned, "never", worn)
        (hint,) = await _hints(client, auth_headers, [tee.id, worn.id])
        assert [piece["id"] for piece in hint["fixes"]] == [str(free.id)]

    async def test_a_piece_worn_in_one_place_may_be_swapped_for_one_it_never_goes_with(
        self, client, db_session, test_user, auth_headers, add
    ):
        tee, jeans, chinos = await _save(db_session, test_user, TEE, JEANS, {"type": "chinos"})
        await add(tee, "with", chinos)
        await add(chinos, "never", jeans)
        (hint,) = await _hints(client, auth_headers, [tee.id, jeans.id])
        assert [piece["id"] for piece in hint["fixes"]] == [str(chinos.id)]

    @pytest.mark.parametrize(
        ("breaking", "other"), [("sweater", "t-shirt"), ("t-shirt", "sweater")]
    )
    async def test_a_sweater_and_a_tee_do_not_stand_in_for_each_other(
        self, client, db_session, test_user, auth_headers, add, breaking, other
    ):
        jeans, worn, same, _ = await _save(
            db_session, test_user, JEANS, *({"type": kind} for kind in (breaking, breaking, other))
        )
        await add(jeans, "never", worn)
        (hint,) = await _hints(client, auth_headers, [jeans.id, worn.id])
        assert [piece["id"] for piece in hint["fixes"]] == [str(same.id)]

    @pytest.mark.parametrize(("worn", "wanted"), [("shirt", "sweater"), ("sweater", "shirt")])
    async def test_a_sweater_must_go_with_the_top_it_is_worn_over(
        self, client, db_session, test_user, auth_headers, add, worn, wanted
    ):
        jeans, kept, same, banned, free = await _save(
            db_session,
            test_user,
            JEANS,
            *({"type": kind} for kind in (worn, wanted) + (wanted,) * 2),
        )
        await add(jeans, "with", wanted)
        await add(banned, "never", kept)
        await add(free, "never", same)
        (hint,) = await _hints(client, auth_headers, [jeans.id, kept.id])
        assert {piece["id"] for piece in hint["fixes"]} == {str(same.id), str(free.id)}

    async def test_a_named_piece_without_a_known_type_is_offered_while_it_is_clean(
        self, client, db_session, test_user, auth_headers, add
    ):
        tee, untyped, _ = await _save(db_session, test_user, TEE, *[{"type": "unknown"}] * 2)
        await add(tee, "with", untyped)
        (hint,) = await _hints(client, auth_headers, [tee.id])
        assert [piece["id"] for piece in hint["fixes"]] == [str(untyped.id)]
        untyped.needs_wash = True
        await db_session.commit()
        (hint,) = await _hints(client, auth_headers, [tee.id])
        assert hint["fixes"] == []

    @pytest.mark.parametrize("gone", ["archived", "wishlist"])
    async def test_a_target_out_of_the_closet_is_not_asked_for(
        self, client, db_session, test_user, auth_headers, add, listed, gone
    ):
        tee, jeans, chinos = await _save(db_session, test_user, TEE, JEANS, {"type": "chinos"})
        await add(tee, "with", jeans)
        (hint,) = await _hints(client, auth_headers, [tee.id])
        assert (hint["code"], [piece["id"] for piece in hint["fixes"]]) == (
            "wear_with",
            [str(jeans.id)],
        )
        if gone == "archived":
            jeans.is_archived = True
            await db_session.commit()
        else:
            await _shelve(db_session, jeans)
        assert await self._codes(client, auth_headers, tee) == []
        assert len(await listed(tee)) == 1
        # The alternative that is left is still asked for.
        await add(tee, "with", chinos)
        assert await self._codes(client, auth_headers, tee) == [("wear_with", str(tee.id), None)]

    async def test_a_persons_rule_silences_the_sock_rule_it_disagrees_with(
        self, client, db_session, test_user, auth_headers, add
    ):
        test_user.body_measurements = {"inseam": 81.3}
        chinos, low, crew = await _save(
            db_session, test_user, CHINOS_30, socks("no-show"), socks("crew")
        )
        (hint,) = await _hints(client, auth_headers, [chinos.id, low.id])
        assert hint["code"] == "cropped_bottom"
        assert hint["socks"] == hint["fixes"] and hint["fixes"][0]["id"] == str(crew.id)
        await add(chinos, "with", low)
        assert await _hints(client, auth_headers, [chinos.id, low.id]) == []

    async def test_more_rules_and_pieces_cost_no_more_queries(
        self, client, db_session, async_engine, test_user, auth_headers, add
    ):
        async def count(pieces):
            statements = []

            def note(_connection, _cursor, statement, *_rest):
                statements.append(statement)

            event.listen(async_engine.sync_engine, "before_cursor_execute", note)
            try:
                hints = await _hints(client, auth_headers, [piece.id for piece in pieces])
            finally:
                event.remove(async_engine.sync_engine, "before_cursor_execute", note)
            return len(hints), len(statements)

        tee, jeans, hat, belt, *_ = await _save(
            db_session, test_user, TEE, JEANS, HAT, {"type": "belt"}, *[JEANS, HAT] * 5
        )
        await add(tee, "never", jeans)
        found, few = await count([tee, jeans])
        assert found == 1
        await add(tee, "never", "hat")
        await add(belt, "with", "scarf")
        await add(belt, "never", jeans)
        assert await count([tee, jeans, hat, belt]) == (4, few)
