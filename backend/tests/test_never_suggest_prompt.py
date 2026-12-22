from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.models.user import User
from app.services.recommendation_service import AIRecommendationError, RecommendationService
from app.utils.timezone import get_user_today
from tests.recommendation_helpers import fake_ai, generation_fakes, weather
from tests.test_outfit_read_api import suggest

NEVER_LINE = "- Outfits the user marked Never"


@pytest.fixture
async def wardrobe(db_session, test_user):
    pieces = {
        number: ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=kind,
            name=f"Wardrobe piece {number}",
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


async def generate_prompt(service, user):
    with pytest.raises(AIRecommendationError, match="AI did not select any valid items"):
        await service.generate_recommendations(user, "casual", weather_override=weather())


async def capture_prompt(db, user, pieces):
    await db.refresh(user, ["preferences"])
    service = RecommendationService(db)
    number_map = {number: item.id for number, item in pieces.items()}
    with generation_fakes(service, {"items": []}, number_map) as (ai, _, _):
        await generate_prompt(service, user)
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
    await seed_outfit(db_session, test_user, wardrobe, 4)
    actual = await capture_prompt(db_session, test_user, wardrobe)
    with patch.object(
        RecommendationService, "_never_suggest_prompt_sets", AsyncMock(return_value=[])
    ) as empty_helper:
        expected = await capture_prompt(db_session, test_user, wardrobe)

    empty_helper.assert_awaited_once()
    assert NEVER_LINE not in actual
    assert actual == expected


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


async def test_never_prompt_skips_outfit_with_shelf_piece(db_session, test_user, wardrobe):
    await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))
    db_session.add(ItemPurchase(item_id=wardrobe[3].id))
    await db_session.commit()

    prompt = await capture_prompt(db_session, test_user, wardrobe)

    assert NEVER_LINE not in prompt


async def test_never_prompt_limits_instruction_to_exact_defining_pieces(
    db_session, test_user, wardrobe
):
    await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))

    prompt = await capture_prompt(db_session, test_user, wardrobe)

    assert (
        "avoid these exact combinations of defining pieces, even with different ride-along pieces"
        in prompt
    )


async def test_unavailable_bans_do_not_use_prompt_slots(db_session, test_user, wardrobe):
    now = datetime.now(UTC)
    for top_number in range(4, 20):
        await seed_outfit(
            db_session, test_user, wardrobe, top_number, now + timedelta(seconds=top_number)
        )
    available = {number: wardrobe[number] for number in (1, 2, 4)}

    prompt = await capture_prompt(db_session, test_user, available)

    (line,) = [line for line in prompt.splitlines() if line.startswith(NEVER_LINE)]
    assert line.endswith(": [1, 2, 4]")


@pytest.mark.usefixtures("before_cutover")
async def test_never_prompt_uses_stored_pieces_for_legacy_outfit(db_session, test_user, wardrobe):
    outfit = await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))
    outfit.identity_key = None
    await db_session.commit()

    prompt = await capture_prompt(db_session, test_user, wardrobe)

    (line,) = [line for line in prompt.splitlines() if line.startswith(NEVER_LINE)]
    assert line.endswith(": [1, 2, 3, 4]")


async def test_never_prompt_skips_missing_counting_piece(db_session, test_user, wardrobe):
    await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))
    available = {number: item for number, item in wardrobe.items() if number != 4}

    prompt = await capture_prompt(db_session, test_user, available)

    assert NEVER_LINE not in prompt


async def test_never_prompt_skips_another_users_ban(db_session, test_user, wardrobe):
    other_user = User(email=f"{uuid4()}@example.test", display_name="Other")
    db_session.add(other_user)
    await db_session.flush()
    await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))

    service = RecommendationService(db_session)
    number_map = {number: item.id for number, item in wardrobe.items()}

    assert await service._never_suggest_prompt_sets(other_user.id, number_map) == []


async def test_never_prompt_numbers_match_rendered_candidates(db_session, test_user, wardrobe):
    await seed_outfit(db_session, test_user, wardrobe, 4, datetime.now(UTC))
    await db_session.refresh(test_user, ["preferences"])
    service = RecommendationService(db_session)
    ai = fake_ai({"items": []})
    with (
        patch("app.services.recommendation_service.AIService", return_value=ai),
        patch("app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)),
    ):
        await generate_prompt(service, test_user)

    lines = ai.generate_text.call_args.args[0].splitlines()
    (ban,) = [line for line in lines if line.startswith(NEVER_LINE)]
    expected_numbers = [
        int(line.split("]", 1)[0][1:])
        for line in lines
        if line.startswith("[")
        and any(f'"Wardrobe piece {number}"' in line for number in (1, 2, 4))
    ]
    assert len(expected_numbers) == 3
    assert ban.endswith(f": {sorted(expected_numbers)}")
