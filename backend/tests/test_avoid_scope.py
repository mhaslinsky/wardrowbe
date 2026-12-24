import json

import pytest

from app.models.fit_profile import UserFitProfile
from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.services.export_service import _profile_lines, render_json, render_skill
from app.services.item_scorer import ScoredItem, _preference_score
from app.services.recommendation_service import RecommendationService
from tests.test_buy_check import check, provider, shelf  # noqa: F401
from tests.test_considering_preview import remove_test_account as remove_test_account

URL = "/api/v1/users/me/preferences"
SOFT_RULE = "close in depth"


def preferences(avoid=None, near_face=None, season=None, favorites=None):
    style_profile = {"casual": 70}
    if season:
        style_profile["color_season"] = season
    if near_face is not None:
        style_profile["color_avoid_near_face"] = near_face
    return UserPreference(
        style_profile=style_profile, color_avoid=avoid or [], color_favorites=favorites or []
    )


def prompt(prefs):
    return RecommendationService(None)._format_preferences_for_prompt(prefs)


def black(item_type, **fields):
    return ClothingItem(type=item_type, primary_color="black", **fields)


@pytest.mark.parametrize(
    "item_type,near_face,everywhere",
    [("t-shirt", 0.7, 0.7), ("jeans", 1.0, 0.7), ("shoes", 1.0, 0.7), (None, 1.0, 0.7)],
)
def test_scope_decides_which_types_an_avoid_color_counts_against(item_type, near_face, everywhere):
    item = black(item_type)
    assert _preference_score(item, preferences(["black"], ["black"]), None) == near_face
    assert _preference_score(item, preferences(["black"]), None) == everywhere


@pytest.mark.parametrize(
    "fields,near_face",
    [
        ({"favorite": True}, 1.0),
        ({"notes": "Size: M | Rating: love"}, 1.0),
        ({"notes": "Rating: like"}, 1.0),
        ({"notes": "Rating: mixed"}, 0.7),
        ({"notes": "Rating: dislike"}, 0.7),
        ({"notes": "Rating: love | Rating: dislike"}, 0.7),
        ({"notes": "I love it"}, 0.7),
    ],
)
def test_a_liked_item_keeps_its_near_face_color(fields, near_face):
    item = black("t-shirt", **fields)
    assert _preference_score(item, preferences(["black"], ["black"]), None) == near_face
    assert _preference_score(item, preferences(["black"]), None) == 0.7


def test_a_liked_item_still_loses_points_for_a_color_avoided_everywhere():
    item = black("t-shirt", favorite=True, colors=["black", "red"])
    assert _preference_score(item, preferences(["black", "red"], ["black"]), None) == 0.7


@pytest.mark.parametrize("stored", [None, "black", 3, {"black": True}, [None, 3], ["red"]])
def test_malformed_or_stale_scopes_read_as_everywhere(stored):
    prefs = preferences(["black"], stored)
    assert _preference_score(black("jeans"), prefs, None) == 0.7
    assert "- Colors to avoid: black (everywhere)\n" in prompt(prefs)


def test_prompt_names_each_scope():
    rendered = prompt(preferences(["black", "red"], ["black"]))
    line = next(line for line in rendered.splitlines() if "Colors to avoid" in line)
    assert line.startswith("- Colors to avoid: black (near the face only), red (everywhere). ")
    assert "t-shirt" in line and "jeans" not in line
    assert line.endswith('on other types, and on an item listed as "liked in its color".')


@pytest.mark.parametrize(
    "season,expected",
    [("soft-summer", True), ("soft-autumn", True), ("cool-summer", False), (None, False)],
)
def test_only_soft_seasons_ask_for_close_depth(season, expected):
    rendered = prompt(preferences(season=season))
    assert (SOFT_RULE in rendered) == expected
    assert ("black and stark white" in rendered) == expected


def test_prompt_without_colors_is_unchanged():
    assert prompt(preferences()) == "\nUSER PREFERENCES:\n- Preferred styles: casual (70%)"


def test_item_list_marks_only_liked_items_in_a_near_face_color():
    items = [
        black("t-shirt", favorite=True),
        black("t-shirt"),
        black("jeans", favorite=True),
        ClothingItem(type="t-shirt", primary_color="blue", favorite=True),
    ]

    def listed(prefs):
        text, _numbers = RecommendationService(None)._format_items_for_prompt(
            [ScoredItem(item=item) for item in items], {}, None, preferences=prefs
        )
        return text.splitlines()

    marked = ["liked in its color" in line for line in listed(preferences(["black"], ["black"]))]
    assert marked == [True, False, False, False]
    assert listed(preferences(["black"])) == listed(preferences()) == listed(None)


async def saved(client, auth_headers, **patch):
    response = await client.patch(URL, headers=auth_headers, json=patch)
    assert response.status_code == 200, response.text
    reloaded = (await client.get(URL, headers=auth_headers)).json()
    for field in ("color_avoid", "color_avoid_scopes"):
        assert response.json()[field] == reloaded[field]
    assert "color_avoid_near_face" not in reloaded["style_profile"]
    return reloaded


async def existing(db_session, user, **fields):
    row = UserPreference(user_id=user.id, **fields)
    db_session.add(row)
    await db_session.commit()
    return row


async def test_an_existing_list_reads_as_everywhere_and_new_entries_as_near_the_face(
    client, auth_headers, db_session, test_user
):
    await existing(db_session, test_user, color_avoid=["black", "Charcoal"])
    loaded = (await client.get(URL, headers=auth_headers)).json()
    assert loaded["color_avoid_scopes"] == {"black": "everywhere", "Charcoal": "everywhere"}

    added = await saved(client, auth_headers, color_avoid=["black", "gray", "red"])
    assert added["color_avoid_scopes"] == {
        "black": "everywhere",
        "gray": "everywhere",
        "red": "near_face",
    }


async def test_a_scope_change_keeps_the_list_the_season_and_the_styles(
    client, auth_headers, db_session, test_user
):
    row = await existing(
        db_session,
        test_user,
        color_avoid=["black", "red"],
        style_profile={"casual": 80, "color_season": "soft-summer"},
    )
    before = row.updated_at
    changed = await saved(client, auth_headers, color_avoid_scopes={"Black": "near_face"})
    assert changed["color_avoid"] == ["black", "red"]
    assert changed["color_avoid_scopes"] == {"black": "near_face", "red": "everywhere"}
    assert changed["color_season"] == "soft-summer"
    # The cache of ready suggestions is keyed on this time.
    await db_session.refresh(row)
    assert row.updated_at > before

    styled = await saved(client, auth_headers, style_profile={"casual": 20}, color_season=None)
    assert styled["color_avoid_scopes"] == {"black": "near_face", "red": "everywhere"}
    back = await saved(client, auth_headers, color_avoid_scopes={"black": "everywhere"})
    assert back["color_avoid_scopes"] == {"black": "everywhere", "red": "everywhere"}
    await db_session.refresh(row)
    assert "color_avoid_near_face" not in row.style_profile


async def test_a_removed_color_forgets_its_scope(client, auth_headers, db_session, test_user):
    await existing(db_session, test_user, color_avoid=["black"])
    favorite = await saved(client, auth_headers, color_favorites=["black"])
    assert favorite["color_avoid"] == [] and favorite["color_avoid_scopes"] == {}
    again = await saved(
        client,
        auth_headers,
        color_avoid=["black", "red"],
        color_avoid_scopes={"red": "everywhere", "blue": "near_face"},
    )
    assert again["color_avoid_scopes"] == {"black": "near_face", "red": "everywhere"}


async def test_reset_clears_scopes_and_bad_scopes_are_refused(client, auth_headers):
    await saved(client, auth_headers, color_avoid=["black"])
    refused = await client.patch(
        URL, headers=auth_headers, json={"color_avoid_scopes": {"black": "sometimes"}}
    )
    assert refused.status_code == 422
    reset = (await client.post(f"{URL}/reset", headers=auth_headers)).json()
    assert reset["color_avoid"] == [] and reset["color_avoid_scopes"] == {}


def test_export_carries_the_scopes(test_user):
    prefs = preferences(["black", "red"], ["black"])
    assert "- Colors to avoid: black (near the face only), red" in _profile_lines(test_user, prefs)
    skill = render_skill([], _profile_lines(test_user, prefs), "today", "English")
    assert "avoided colors never" not in skill
    assert "avoid only on pieces worn near the face" in " ".join(skill.split())
    payload = json.loads(render_json([], test_user, prefs, True, test_user.created_at))
    assert payload["profile"]["color_avoid"] == ["black", "red"]
    assert payload["profile"]["color_avoid_scopes"] == {"black": "near_face", "red": "everywhere"}


async def bought(client, auth_headers, db_session, item, item_type):
    item.type, item.primary_color, item.favorite = item_type, "black", True
    await db_session.commit()
    return await check(client, auth_headers, item)


@pytest.mark.parametrize(
    "item_type,near_face,counted",
    [("t-shirt", True, True), ("shorts", True, False), ("shorts", False, True)],
)
async def test_buy_check_counts_an_avoid_color_by_scope(
    client,
    auth_headers,
    shelf,  # noqa: F811
    provider,  # noqa: F811
    db_session,
    test_user,
    item_type,
    near_face,
    counted,
):
    row = preferences(["black"], ["black"] if near_face else [], "soft-summer")
    row.user_id = test_user.id
    db_session.add(row)
    for garment in await owned(db_session, test_user, shelf):
        garment.type = item_type
    result = await bought(client, auth_headers, db_session, shelf, item_type)

    assert result["status"] == "scored"
    minuses = [reason for reason in result["minuses"] if reason["kind"] == "avoid_color"]
    assert [reason["citations"][0]["quote"] for reason in minuses] == (["black"] if counted else [])
    sent = provider[0][0]
    colors = sent["state"]["color_preferences"]
    assert colors["avoid_colors_on_this_item"] == (["black"] if counted else [])
    avoid_line, season_line = colors["settings"]
    assert avoid_line.startswith("- Colors to avoid: black (")
    assert "liked in its color" not in json.dumps(sent)
    assert season_line in prompt(row).splitlines()
    assert SOFT_RULE not in json.dumps(sent)
    for question in ("predicted_rating", "style_and_look"):
        assert "color_preferences" in sent["questions"][question]["instructions"]
    assert "color_preferences" not in sent["questions"]["fit_and_cut"]["instructions"]


@pytest.mark.parametrize(
    "item_type,near_face,counted",
    [("t-shirt", True, True), ("shorts", True, False), ("shorts", False, True)],
)
async def test_buy_check_counts_an_avoid_color_written_only_in_the_notes(
    client,
    auth_headers,
    shelf,  # noqa: F811
    provider,  # noqa: F811
    db_session,
    test_user,
    item_type,
    near_face,
    counted,
):
    await existing(
        db_session,
        test_user,
        color_avoid=["black"],
        style_profile={"color_avoid_near_face": ["black"] if near_face else []},
    )
    for garment in await owned(db_session, test_user, shelf):
        garment.type = item_type
    shelf.type, shelf.primary_color, shelf.colors = item_type, None, []
    shelf.notes = "Line: New | Size: M | Fit: regular | Color: Black"
    await db_session.commit()
    result = await check(client, auth_headers, shelf)
    kinds = [reason["kind"] for reason in result["minuses"]]
    assert ("avoid_color" in kinds) == counted
    colors = provider[0][0]["state"]["color_preferences"]
    assert colors["avoid_colors_on_this_item"] == (["black"] if counted else [])


async def test_buy_check_names_the_avoid_color_beside_a_skip_match(
    client,
    auth_headers,
    shelf,  # noqa: F811
    provider,  # noqa: F811
    db_session,
    test_user,
):
    db_session.add(
        UserFitProfile(
            user_id=test_user.id,
            profile={"rev": "skip", "skip_list": [{"brand": "Example", "reason": "Too short"}]},
        )
    )
    await existing(db_session, test_user, color_avoid=["black"])
    result = await bought(client, auth_headers, db_session, shelf, "shirt")
    assert result["status"] == "skip"
    assert [reason["kind"] for reason in result["minuses"]] == ["skip", "avoid_color"]
    assert not provider[0]


async def owned(db_session, user, candidate):
    from sqlalchemy import select

    return await db_session.scalars(
        select(ClothingItem).where(ClothingItem.user_id == user.id, ClothingItem.id != candidate.id)
    )


async def test_buy_check_without_enough_to_score_still_names_the_avoid_color(
    client,
    auth_headers,
    shelf,  # noqa: F811
    provider,  # noqa: F811
    db_session,
    test_user,
):
    await existing(db_session, test_user, color_avoid=["black"])
    result = await bought(client, auth_headers, db_session, shelf, "sweater")
    assert result["status"] == "insufficient"
    assert [reason["kind"] for reason in result["minuses"]] == ["avoid_color"]
    assert not provider[0]


@pytest.mark.parametrize("row", [False, True])
async def test_buy_check_input_is_unchanged_without_colors(
    client,
    auth_headers,
    shelf,  # noqa: F811
    provider,  # noqa: F811
    db_session,
    test_user,
    row,
):
    from app.services.buy_check_service import QUESTIONS

    if row:
        await existing(db_session, test_user, color_favorites=["blue"])
    await check(client, auth_headers, shelf)
    assert "color_preferences" not in provider[0][0]["state"]
    assert provider[0][0]["questions"] == json.loads(json.dumps(QUESTIONS))
