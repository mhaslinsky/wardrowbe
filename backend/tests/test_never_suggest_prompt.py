from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.services.recommendation_service import AIRecommendationError, RecommendationService
from app.utils.timezone import get_user_today
from tests.recommendation_helpers import generation_fakes, weather
from tests.test_outfit_read_api import suggest

NEVER_LINE = "- Outfits the user marked Never"


@pytest.fixture
async def wardrobe(db_session, test_user):
    pieces = {
        number: ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=kind,
            image_path=f"test/{number}.jpg",
            status=ItemStatus.ready,
            primary_color="navy",
        )
        for number, kind in enumerate(("jeans", "sneakers", "socks", *("t-shirt",) * 16), start=1)
    }
    db_session.add_all(pieces.values())
    await db_session.commit()
    return pieces


async def seed_outfit(db, user, pieces, top_number, never_at=None):
    suggestion = await suggest(
        db,
        user,
        [pieces[number] for number in (1, 2, 3, top_number)],
        get_user_today(user) - timedelta(days=2),
    )
    outfit = await db.get(Outfit, suggestion.outfit_id)
    outfit.never_at = never_at
    await db.commit()
    return outfit


async def capture_prompt(db, user, pieces):
    await db.refresh(user, ["preferences"])
    service = RecommendationService(db)
    number_map = {number: item.id for number, item in pieces.items() if number != 3}
    with generation_fakes(service, {"items": []}, number_map) as (ai, _, _):
        with pytest.raises(AIRecommendationError, match="AI did not select any valid items"):
            await service.generate_recommendations(user, "casual", weather_override=weather())
    return ai.generate_text.call_args.args[0]


async def test_prompt_lists_only_never_combinations_by_candidate_number(
    db_session, test_user, wardrobe
):
    await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))
    await seed_outfit(db_session, test_user, wardrobe, 5)

    prompt = await capture_prompt(db_session, test_user, wardrobe)

    (line,) = [line for line in prompt.splitlines() if line.startswith(NEVER_LINE)]
    assert line.endswith(": [1, 2, 4]")


async def test_prompt_is_unchanged_with_no_never_marks(db_session, test_user, wardrobe):
    outfit = await seed_outfit(db_session, test_user, wardrobe, 4)
    before = await capture_prompt(db_session, test_user, wardrobe)
    outfit.never_at = datetime.now(UTC)
    await db_session.commit()
    assert NEVER_LINE in await capture_prompt(db_session, test_user, wardrobe)

    outfit.never_at = None
    await db_session.commit()
    after = await capture_prompt(db_session, test_user, wardrobe)

    assert NEVER_LINE not in before
    assert after == before


async def test_prompt_caps_never_combinations_to_the_fifteen_newest(
    db_session, test_user, wardrobe
):
    now = datetime.now(UTC)
    for top_number in range(4, 20):
        await seed_outfit(
            db_session, test_user, wardrobe, top_number, now + timedelta(seconds=top_number)
        )

    prompt = await capture_prompt(db_session, test_user, wardrobe)

    (line,) = [line for line in prompt.splitlines() if line.startswith(NEVER_LINE)]
    assert line.split(": ", 1)[1] == ", ".join(
        f"[1, 2, {top_number}]" for top_number in range(19, 4, -1)
    )
