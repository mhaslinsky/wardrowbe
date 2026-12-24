"""AI suggestions keep their headline as the outfit's name (WAR-301)."""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.recommendation_helpers import generation_fakes, weather
from tests.test_suggestion_eligibility import items as items

ORIGINS = ["on_demand", "scheduled"]
PIECES = (1, 2, 3)


async def suggest(db, user, items, origin="on_demand", **text):
    """One generated suggestion of the same three pieces, with the given AI text."""
    await db.refresh(user, ["preferences"])
    service = RecommendationService(db)
    payload = {"outfits": [{"items": list(PIECES), **text}]}
    numbers = {number: item.id for number, item in items.items()}
    with generation_fakes(service, payload, numbers):
        (view,) = await service.generate_recommendations(
            user, "casual", weather_override=weather(), origin=origin
        )
    return view


async def record(db, user, items, origin="on_demand", **text):
    """Record the same three pieces; any AI text also asks for its headline as the name."""
    proposed = [
        {"item_id": str(items[number].id), "layer_type": None, "position": position}
        for position, number in enumerate(PIECES)
    ]
    suggestion = await SuggestionService(db).record(
        user,
        proposed,
        origin,
        get_user_today(user),
        None,
        "casual",
        None,
        text or None,
        name_from_headline=bool(text),
    )
    await db.commit()
    return suggestion


async def unnamed_outfit(db, user, items, name=None):
    suggestion = await record(db, user, items)
    outfit = await db.get(Outfit, suggestion.outfit_id)
    outfit.name = name
    await db.commit()
    return outfit


async def stored_name(session_maker, outfit_id):
    async with session_maker() as session:
        return await session.scalar(select(Outfit.name).where(Outfit.id == outfit_id))


@pytest.mark.parametrize("origin", ORIGINS)
async def test_a_new_outfit_takes_the_cleaned_headline(
    db_session, test_user, items, session_maker, origin
):
    view = await suggest(db_session, test_user, items, origin, headline='"Relaxed navy layers."')

    assert view.name == "Relaxed navy layers"
    assert await stored_name(session_maker, view.id) == "Relaxed navy layers"
    assert view.reasoning == '"Relaxed navy layers."'


@pytest.mark.parametrize("empty", [None, ""], ids=["null", "blank"])
@pytest.mark.parametrize("origin", ORIGINS)
async def test_an_existing_unnamed_outfit_stays_unnamed(
    db_session, test_user, items, session_maker, origin, empty
):
    outfit = await unnamed_outfit(db_session, test_user, items, empty)

    view = await suggest(db_session, test_user, items, origin, headline="Navy layers")

    assert view.id == outfit.id
    assert await stored_name(session_maker, outfit.id) == empty


@pytest.mark.parametrize("origin", ORIGINS)
async def test_an_existing_name_is_kept(db_session, test_user, items, session_maker, origin):
    outfit = await unnamed_outfit(db_session, test_user, items, "Mine")

    view = await suggest(db_session, test_user, items, origin, headline="Navy layers")

    assert (view.id, view.name, outfit.name) == (outfit.id, "Mine", "Mine")
    assert await stored_name(session_maker, outfit.id) == "Mine"


@pytest.mark.parametrize("kept", [None, "Theirs"], ids=["unnamed", "named"])
async def test_the_outfit_that_won_the_race_keeps_its_name(
    db_session, test_user, items, session_maker, kept
):
    winner = await unnamed_outfit(db_session, test_user, items, kept)
    missed_then_found = AsyncMock(side_effect=[None, winner])

    with patch.object(SuggestionService, "find_keyed_outfit", missed_then_found):
        suggestion = await record(db_session, test_user, items, headline="Navy layers")

    assert missed_then_found.await_count == 2
    assert suggestion.outfit_id == winner.id
    assert await stored_name(session_maker, winner.id) == kept


@pytest.mark.parametrize(
    "text",
    [
        {},
        {"reasoning": "A longer explanation"},
        {"headline": None},
        {"headline": ""},
        {"headline": "   "},
        {"headline": '""'},
        {"headline": '"\t"'},
        {"headline": "'\u3000'"},
        {"headline": "Two\nlines"},
        {"headline": "x" * 61},
        {"headline": 0},
        {"headline": []},
    ],
    ids=repr,
)
async def test_an_unusable_headline_leaves_the_name_empty(db_session, test_user, items, text):
    view = await suggest(db_session, test_user, items, **text)

    assert view.name is None
    mine = select(OutfitSuggestion.outfit_id).where(OutfitSuggestion.user_id == test_user.id)
    assert list(await db_session.scalars(mine)) == [view.id]


@pytest.mark.parametrize("headline", [123, {"a": 1}, ["Navy"]], ids=repr)
async def test_record_ignores_a_name_that_is_not_text(db_session, test_user, items, headline):
    suggestion = await record(db_session, test_user, items, headline=headline)

    assert (await db_session.get(Outfit, suggestion.outfit_id)).name is None
