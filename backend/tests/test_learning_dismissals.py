"""Learning reads "Not today" answers as weak negatives and never-suggest as a rejection."""

from datetime import UTC, date, datetime

import pytest

from app.models.outfit_record import OutfitSuggestion
from app.services.learning_service import LearningService
from tests.learning_records import pair_snapshot, seed_items, seed_record

pytestmark = pytest.mark.asyncio


async def test_two_not_today_answers_lower_a_worn_pair(db_session, test_user):
    user_id = test_user.id
    items = list((await seed_items(db_session, user_id, ("navy", "black"))).values())
    await seed_record(db_session, user_id, items, wears=[{"day": 1}, {"day": 2}])
    other = await seed_record(db_session, user_id, items)
    for day in (3, 4):
        db_session.add(
            OutfitSuggestion(
                user_id=user_id,
                outfit_id=other.id,
                suggested_for=date(2026, 3, day),
                origin="on_demand",
                status="not_today",
                proposed_items=[
                    {"item_id": str(item.id), "layer_type": None, "position": position}
                    for position, item in enumerate(items)
                ],
                responded_at=datetime.now(UTC),
            )
        )
    await db_session.commit()

    await LearningService(db_session).recompute_learning_profile(user_id)

    pair = (await pair_snapshot(db_session, user_id))["black+navy"]
    assert pair["score"] == 0.24
    assert pair["rejected"] == 0
