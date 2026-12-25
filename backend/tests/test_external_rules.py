"""An outside agent's outfit is refused when a "never with" rule keeps two pieces apart."""

from sqlalchemy import func, select

from app.models.item_rule import ItemRule
from app.models.outfit_record import OutfitSuggestion
from tests.test_external_never import suggest
from tests.test_item_rules import JEANS
from tests.test_sock_suggestions import SNEAKERS, TEE, _save


async def test_an_outside_agent_cannot_break_a_never_but_may_miss_a_with(
    client, db_session, test_user, auth_headers
):
    tee, jeans, shoes, belt = await _save(
        db_session, test_user, {**TEE, "name": "Navy tee"}, JEANS, SNEAKERS, {"type": "belt"}
    )
    db_session.add_all(
        [
            ItemRule(item_id=tee.id, kind="with", target_item_id=belt.id),
            ItemRule(item_id=belt.id, kind="never", target_type="hat"),
        ]
    )
    await db_session.commit()
    pieces = [str(item.id) for item in (jeans, tee, shoes)]
    allowed = await suggest(client, auth_headers, pieces)
    assert allowed.status_code == 201, allowed.text
    db_session.add(ItemRule(item_id=tee.id, kind="never", target_type="jeans"))
    await db_session.commit()
    refused = await suggest(client, auth_headers, pieces)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        {
            "error_code": "OUTFIT_BREAKS_RULE",
            "message": '"Navy tee" is never worn with jeans',
            "item_ids": [str(tee.id), str(jeans.id)],
        },
    )
    stored = select(func.count()).where(OutfitSuggestion.user_id == test_user.id)
    assert await db_session.scalar(stored) == 1
