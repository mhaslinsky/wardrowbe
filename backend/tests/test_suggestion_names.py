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


async def record(db, user, items, origin="on_demand", **named):
    proposed = [
        {"item_id": str(items[number].id), "layer_type": None, "position": position}
        for position, number in enumerate(PIECES)
    ]
    suggestion = await SuggestionService(db).record(
        user, proposed, origin, get_user_today(user), None, "casual", None, None, **named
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
async def test_an_unnamed_outfit_is_filled(
    db_session, test_user, items, session_maker, origin, empty
):
    outfit = await unnamed_outfit(db_session, test_user, items, empty)

    view = await suggest(db_session, test_user, items, origin, headline="Navy layers")

    assert view.id == outfit.id
    assert (view.name, outfit.name) == ("Navy layers", "Navy layers")
    assert await stored_name(session_maker, outfit.id) == "Navy layers"


@pytest.mark.parametrize("origin", ORIGINS)
async def test_an_existing_name_is_kept(db_session, test_user, items, session_maker, origin):
    outfit = await unnamed_outfit(db_session, test_user, items, "Mine")

    view = await suggest(db_session, test_user, items, origin, headline="Navy layers")

    assert (view.id, view.name, outfit.name) == (outfit.id, "Mine", "Mine")
    assert await stored_name(session_maker, outfit.id) == "Mine"


async def test_a_rename_saved_after_the_outfit_was_loaded_wins(
    db_session, test_user, items, session_maker
):
    outfit = await unnamed_outfit(db_session, test_user, items)
    async with session_maker() as other:
        (await other.get(Outfit, outfit.id)).name = "Renamed"
        await other.commit()
    assert outfit.name is None

    await record(db_session, test_user, items, suggested_name="Navy layers")

    assert outfit.name == "Renamed"
    assert await stored_name(session_maker, outfit.id) == "Renamed"


@pytest.mark.parametrize(
    ("kept", "expected"), [(None, "Navy layers"), ("Theirs", "Theirs")], ids=["unnamed", "named"]
)
async def test_the_outfit_that_won_the_race_is_named_only_if_unnamed(
    db_session, test_user, items, session_maker, kept, expected
):
    winner = await unnamed_outfit(db_session, test_user, items, kept)
    missed_then_found = AsyncMock(side_effect=[None, winner])

    with patch.object(SuggestionService, "find_keyed_outfit", missed_then_found):
        suggestion = await record(db_session, test_user, items, suggested_name="Navy layers")

    assert missed_then_found.await_count == 2
    assert suggestion.outfit_id == winner.id
    assert winner.name == expected
    assert await stored_name(session_maker, winner.id) == expected


@pytest.mark.parametrize(
    "text",
    [
        {},
        {"reasoning": "A longer explanation"},
        {"headline": None},
        {"headline": ""},
        {"headline": "   "},
        {"headline": '""'},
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
    suggestion = await record(db_session, test_user, items, suggested_name=headline)

    assert (await db_session.get(Outfit, suggestion.outfit_id)).name is None
