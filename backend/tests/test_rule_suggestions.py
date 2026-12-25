"""Suggestions keep a person's "wear with" and "never with" rules."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import event, select, update

from app.models.item import ItemHistory
from app.models.item_rule import ItemRule
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.services.recommendation_service import (
    AIRecommendationError,
    RecommendationService,
    own_rules_line,
)
from app.utils.piece_rules import PieceRule
from app.utils.timezone import get_user_today
from tests import test_sock_suggestions
from tests.recommendation_helpers import fake_ai, weather
from tests.test_sock_suggestions import CHINOS_30, SNEAKERS, TEE, _save, socks

JEANS, HAT = {"type": "jeans"}, {"type": "hat"}
PANTS = {"type": "pants", "tags": {"leg_length": "full"}}
OUTFIT = [TEE, JEANS, SNEAKERS]
NEVER = (1, "never", 2)


@pytest.fixture
def suggest(db_session, test_user):
    harness = test_sock_suggestions.TestSuggestionSwap()

    async def run(specs, picked, rules, **options):
        outfit, worn = await harness._suggest(
            db_session, test_user, specs, picked, rules=rules, **options
        )
        return outfit, worn

    run.harness = harness
    return run


@pytest.mark.parametrize("cached", [False, True])
async def test_never_and_with_are_kept_in_fresh_and_cached_options(suggest, cached):
    rules = [NEVER, (1, "with", 5)]
    _, worn = await suggest([*OUTFIT, PANTS, HAT], [1, 2, 3], rules, cached=cached)
    assert worn == {1, 3, 4, 5}


async def test_the_piece_that_holds_a_never_gives_way_when_the_other_cannot(suggest):
    _, worn = await suggest([*OUTFIT, TEE], [1, 2, 3], [(1, "never", "jeans")])
    assert worn == {4, 2, 3}


async def test_an_option_that_cannot_keep_a_never_is_dropped(suggest):
    _, worn = await suggest([*OUTFIT, HAT], [1, 2, 3, 4], [NEVER], more_picks=[[2, 3, 4]])
    assert worn == {2, 3, 4}


async def test_no_suggestion_is_made_when_every_option_breaks_a_never(suggest):
    with pytest.raises(AIRecommendationError):
        await suggest(OUTFIT, [1, 2, 3], [NEVER])


async def test_a_piece_the_person_asked_for_stays(suggest):
    _, worn = await suggest([*OUTFIT, PANTS, TEE], [1, 2, 3], [NEVER], include=[2])
    assert worn == {5, 2, 3}


async def test_a_repaired_option_is_not_one_that_is_already_open(suggest, db_session, test_user):
    specs = [*OUTFIT, PANTS, PANTS]
    outfit, worn = await suggest(specs, [1, 2, 3], [NEVER], more_picks=[[1, 2, 3]])
    first = {link.item_id for link in outfit.items}
    items = suggest.harness.items
    assert worn < {1, 3, 4, 5}
    _, second = await _run(db_session, test_user, items[:3])
    assert second != first and second < {item.id for item in items}
    # Nothing else is left to try, and the day already has its options.
    with pytest.raises(AssertionError, match="no option"):
        await _run(db_session, test_user, items[:3])


async def test_a_repaired_option_marked_never_gives_way_to_the_next(suggest, db_session, test_user):
    specs = [*OUTFIT, PANTS, PANTS]
    outfit, _ = await suggest(specs, [1, 2, 3], [NEVER])
    stored = await db_session.get(Outfit, outfit.id)
    stored.never_at = datetime.now(UTC)
    await db_session.commit()
    _, second = await _run(db_session, test_user, suggest.harness.items[:3])
    assert second != {link.item_id for link in outfit.items}
    assert not {suggest.harness.items[1].id} & second


async def _refuse(db_session, outfit, **values):
    stored = await db_session.get(Outfit, outfit.id)
    for name, value in values.items():
        setattr(stored, name, value)
    # Closed, so that only the outfit's own mark can refuse it.
    await db_session.execute(
        update(OutfitSuggestion)
        .where(OutfitSuggestion.outfit_id == outfit.id)
        .values(status="skipped")
    )
    await db_session.commit()


@pytest.mark.parametrize("refusal", ["open", "never", "low", "three"])
async def test_a_refused_repair_never_drops_the_with_it_kept(
    suggest, db_session, test_user, refusal
):
    rules = [(1, "with", 4), (1, "with", 5)]
    outfit, _ = await suggest([*OUTFIT, PANTS, PANTS], [1, 2, 3], rules)
    tee, _, sneakers, *_ = suggest.harness.items
    base = {tee.id, sneakers.id}
    pants = {item.id for item in suggest.harness.items[3:]}
    marks = {"never": {"never_at": datetime.now(UTC)}, "low": {"rating": 1}, "three": {"rating": 3}}
    seen = {link.item_id for link in outfit.items} - base
    if refusal in marks:
        await _refuse(db_session, outfit, **marks[refusal])
    _, second = await _run(db_session, test_user, suggest.harness.items[:3])
    assert second == base | (pants - seen)
    assert len(seen) == 1


async def test_a_repair_is_refused_when_only_dropping_a_with_is_left(
    suggest, db_session, test_user
):
    outfit, worn = await suggest([*OUTFIT, HAT], [1, 2, 3], [(1, "with", 4)])
    assert worn == {1, 2, 3, 4}
    with pytest.raises(AssertionError, match="no option"):
        await _run(db_session, test_user, suggest.harness.items[:3])
    await _refuse(db_session, outfit, never_at=datetime.now(UTC))
    with pytest.raises(AIRecommendationError, match="No eligible outfit"):
        await _run(db_session, test_user, suggest.harness.items[:3])
    stored = select(OutfitSuggestion.proposed_items).where(OutfitSuggestion.user_id == test_user.id)
    assert len(list(await db_session.scalars(stored))) == 1


@pytest.mark.parametrize("three_star_first", [True, False])
async def test_a_three_star_repair_is_still_the_fallback_when_the_others_are_never(
    suggest, db_session, test_user, three_star_first
):
    specs = [*OUTFIT, PANTS, PANTS]
    marks = [{"rating": 3}, {"never_at": datetime.now(UTC)}]
    first, _ = await suggest(specs, [1, 2, 3], [NEVER])
    picked = suggest.harness.items[:3]
    await _refuse(db_session, first, **marks[not three_star_first])
    _, second = await _run(db_session, test_user, picked)
    other = await db_session.scalar(
        select(Outfit).where(Outfit.user_id == test_user.id, Outfit.id != first.id)
    )
    await _refuse(db_session, other, **marks[three_star_first])
    _, third = await _run(db_session, test_user, picked)
    assert third == ({link.item_id for link in first.items} if three_star_first else second)


async def test_options_kept_for_later_keep_the_order_of_the_spares(suggest):
    first, second = uuid4(), uuid4()
    specs = [*OUTFIT, {**PANTS, "id": first}, {**PANTS, "id": second}]
    await suggest(specs, [1, 2, 3], [NEVER], more_picks=[[2, 3]])
    ((_, _, (kept,)), _) = suggest.harness.push.call_args
    assert {str(first), str(second)} <= set(kept["_spare_ids"])
    # Both are left out of the prompt's list, so only the saved order can tell them apart.
    for best, other in ((3, 4), (4, 3)):
        specs = [*OUTFIT, *({**PANTS, "id": uuid4()} for _ in range(2))]
        ids = [str(specs[place]["id"]) for place in (best, other)]
        _, worn = await suggest(
            specs, [1, 2, 3], [NEVER], cached=True, text={"_spare_ids": ids}, offered=3
        )
        assert best + 1 in worn


async def test_a_coat_stays_when_it_is_cold(suggest):
    coat = {"type": "coat"}
    with patch("app.services.recommendation_service.needs_outerwear", return_value=True):
        with pytest.raises(AIRecommendationError):
            await suggest([*OUTFIT, coat], [1, 2, 3, 4], [(4, "never", 1)])


@pytest.mark.parametrize("change", [{"needs_wash": True}, {"is_archived": True}])
async def test_a_target_that_became_unusable_lets_the_outfit_pass(suggest, change):
    _, worn = await suggest([*OUTFIT, HAT], [1, 2, 3], [(1, "with", 4)], while_running={4: change})
    assert worn == {1, 2, 3}


async def test_the_text_no_longer_praises_the_piece_that_left(suggest):
    text = {
        "headline": "Jeans done right",
        "highlights": ["The jeans pop.", "White tee, calm mood."],
        "styling_tip": "Cuff the jeans. Half tuck the tee.",
    }
    outfit, _ = await suggest([*OUTFIT, PANTS], [1, 2, 3], [NEVER], text=text)
    assert (outfit.reasoning, outfit.name) == (None, None)
    assert outfit.style_notes == "Half tuck the tee."
    assert outfit.ai_raw_response["highlights"] == ["White tee, calm mood."]
    outfit, _ = await suggest([*OUTFIT, HAT], [1, 2, 3], [(1, "with", 4)], text=text)
    assert outfit.reasoning == text["headline"]


async def test_the_sock_swap_and_the_rules_settle_together(suggest):
    # The boots that a rule brings in ask for taller socks, but not for the first pair.
    boots = {"type": "boots"}
    specs = [TEE, PANTS, SNEAKERS, socks("no-show"), boots, socks("crew"), socks("crew")]
    _, worn = await suggest(specs, [1, 2, 3, 4], [(1, "with", 5), (6, "never", 1)])
    assert worn == {1, 2, 5, 7}
    specs = [TEE, CHINOS_30, SNEAKERS, socks("no-show"), socks("crew")]
    _, worn = await suggest(specs, [1, 2, 3, 4], [(2, "with", 4)])
    assert worn == {1, 2, 3, 4}


@pytest.mark.parametrize("worn_this_week", [0, 2])
async def test_a_target_below_the_prompts_cut_is_found_unless_it_was_worn_out(
    db_session, test_user, worn_this_week
):
    test_user.preferences = None
    boots = {"type": "boots", "formality": "very-formal", "season": ["winter"]}
    specs = [*OUTFIT, boots, *[SNEAKERS] * 6, *[TEE] * 75]
    items = await _save(db_session, test_user, *specs)
    tee, _, _, target, *_ = items
    today = get_user_today(test_user)
    db_session.add(ItemRule(item_id=tee.id, kind="with", target_item_id=target.id))
    db_session.add_all(
        ItemHistory(item_id=target.id, worn_at=today - timedelta(days=days))
        for days in range(worn_this_week)
    )
    await db_session.commit()
    prompt, worn = await _run(db_session, test_user, items[:3], include_items=[tee.id])
    assert "| very-formal |" not in prompt
    assert worn >= {tee.id, items[1].id}
    assert (target.id in worn) is (worn_this_week == 0)


async def _run(db_session, user, picked=None, **options):
    """The prompt and the pieces of a run whose model picks these, or the first three."""
    service = RecommendationService(db_session)
    number_maps = []
    build = service._format_items_for_prompt

    def format_items(*args, **kwargs):
        text, number_map = build(*args, **kwargs)
        number_maps.append(number_map)
        return text, number_map

    ai = fake_ai({})

    async def answer(prompt, **_kwargs):
        numbers = {item_id: number for number, item_id in number_maps[-1].items()}
        chosen = [numbers[item.id] for item in picked] if picked else [1, 2, 3]
        return fake_ai({"outfits": [{"items": chosen}]}).generate_text.return_value

    ai.generate_text.side_effect = answer
    with (
        patch("app.services.recommendation_service.AIService", return_value=ai),
        patch("app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)),
        patch("app.services.recommendation_service.push_suggestions", AsyncMock()),
        patch.object(service, "_format_items_for_prompt", side_effect=format_items),
        patch.object(
            service, "_get_recently_suggested_outfit_combinations", AsyncMock(return_value=set())
        ),
    ):
        outfits = await service.generate_recommendations(
            user, "casual", weather_override=weather(temp=18), **options
        )
        assert outfits, "no option"
        (outfit,) = outfits
    return ai.generate_text.call_args.args[0], {link.item_id for link in outfit.items}


async def test_the_prompt_changes_only_for_rules_between_offered_pieces(db_session, test_user):
    test_user.preferences = None
    tee, jeans, *_ = await _save(db_session, test_user, *OUTFIT, PANTS)
    plain, _ = await _run(db_session, test_user)
    db_session.add(ItemRule(item_id=tee.id, kind="never", target_type="belt"))
    await db_session.commit()
    assert (await _run(db_session, test_user))[0] == plain
    db_session.add(ItemRule(item_id=tee.id, kind="never", target_item_id=jeans.id))
    await db_session.commit()
    told = (await _run(db_session, test_user))[0].splitlines()
    added = [line for line in told if line not in plain.splitlines()]
    assert [line for line in added if line and "USER PREFERENCES" not in line] == [
        line for line in told if line.startswith("- The user's own rules")
    ]
    assert len([line for line in added if "never with [" in line]) == 1


def test_the_rules_are_told_in_few_words():
    tee, jeans, chinos, hat, unseen = (uuid4() for _ in range(5))
    number_map = dict(enumerate((tee, jeans, chinos, hat), 1))
    types = {tee: "t-shirt", jeans: "jeans", chinos: "chinos", hat: "hat", unseen: "belt"}
    rules = [
        PieceRule(tee, "with", "jeans", jeans),
        PieceRule(tee, "with", "chinos", chinos),
        PieceRule(tee, "with", "hat"),
        PieceRule(hat, "never", "jeans", jeans),
        PieceRule(hat, "never", "belt", unseen),
        PieceRule(unseen, "never", "hat"),
        PieceRule(hat, "never", "hat"),
    ]
    assert own_rules_line(rules, number_map, types) == (
        "- The user's own rules, which win over all others: "
        "[1] with [2] or [3]; [1] with any hat; [4] never with [2]"
    )
    assert own_rules_line(rules[4:], number_map, types) is None


async def test_matching_underwear_stays_together(suggest):
    specs = [*OUTFIT, *[{"type": "underwear"}] * 2]
    with patch("app.services.recommendation_service.suggests_underwear", return_value=True):
        _, worn = await suggest(specs, [1, 2, 3, 4, 5], [])
        assert worn == {1, 2, 3, 4}
        for picked in ([1, 2, 3, 4, 5], [1, 2, 3, 4]):
            _, worn = await suggest(specs, picked, [(4, "with", 5)])
            assert worn == {1, 2, 3, 4, 5}


async def test_rules_cost_one_query_however_many_there_are(
    suggest, db_session, test_user, async_engine
):
    async def count(rules):
        statements = []

        def note(_connection, _cursor, statement, *_rest):
            if "item_rules" in statement and statement.startswith("SELECT"):
                statements.append(statement)

        event.listen(async_engine.sync_engine, "before_cursor_execute", note)
        try:
            await suggest([*OUTFIT, PANTS, HAT], [1, 2, 3], rules)
        finally:
            event.remove(async_engine.sync_engine, "before_cursor_execute", note)
        return len(statements)

    assert await count([]) == await count([NEVER, (1, "with", 5), (5, "never", 2)]) == 1
