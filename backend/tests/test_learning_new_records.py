"""Learning reads one rating per outfit and each wear from the new records."""

import pytest

from app.services.learning_service import LearningService
from tests.learning_records import (
    pair_snapshot,
    profile_snapshot,
    seed_items,
    seed_record,
)

pytestmark = pytest.mark.asyncio


async def test_three_wears_count_three_times_and_the_rating_once(db_session, test_user):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black"))
    await seed_record(
        db_session,
        user_id,
        list(items.values()),
        wears=[{"day": day} for day in (1, 2, 3)],
        rating=5,
    )

    await LearningService(db_session).recompute_learning_profile(user_id)

    pair = (await pair_snapshot(db_session, user_id))["black+navy"]
    assert (pair["paired"], pair["accepted"], pair["wear_bonus"]) == (3, 3, 0.3)
    assert (pair["rating_sum"], pair["rating_count"]) == (5, 1)
    profile = await profile_snapshot(db_session, user_id)
    assert (profile["feedback_count"], profile["outfits_rated"], profile["rating"]) == (1, 1, 5.0)
