import json

import pytest

from app.models.preference import UserPreference
from app.models.preview import OutfitPreview
from app.services.preview_service import PreviewService
from app.utils import preview_poses
from app.utils.preview_poses import POSES, pose_to_draw, stored_pose
from tests.test_outfit_preview import configure_layers, request_prompt, upload
from tests.test_outfit_preview import layer_transport as layer_transport
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_preview import provider as provider
from tests.test_preview_learning import clock as clock
from tests.test_preview_learning import closet as closet
from tests.test_preview_learning import model as model
from tests.test_preview_learning import plan
from tests.test_preview_standing_wishes import POWER_STANCE, draw

URL = "/api/v1/users/me/preferences"


def sentence(pose):
    return f"\nDraw the person in this pose: {POSES[pose]}\n"


def drawn(prompt):
    return [pose for pose in POSES if sentence(pose) in prompt]


async def save_setting(client, headers, **changes):
    current = (await client.get(URL, headers=headers)).json()["preview_preferences"]
    response = await client.patch(
        URL, headers=headers, json={"preview_preferences": {**current, **changes}}
    )
    assert response.status_code == 200, response.text
    return response.json()["preview_preferences"]


@pytest.fixture
def picks(monkeypatch):
    """Surprise takes the first pose on offer; the test reads what was on offer."""
    offered = []

    def first(poses):
        offered.append(poses)
        return poses[0]

    monkeypatch.setattr(preview_poses, "choice", first)
    return offered


def test_the_poses_people_can_choose():
    assert list(POSES) == ["casual", "pockets", "relaxed", "walking", "power", "adjusting"]
    for pose in ("casual", "pockets"):
        assert "If the clothes have no pocket" in POSES[pose]
    assert "crossed" not in " ".join(POSES.values())


@pytest.mark.parametrize("last", [None, "retired-pose", *POSES])
def test_surprise_offers_every_pose_but_the_last(last, picks):
    assert pose_to_draw("surprise", last) != last
    assert picks == [[pose for pose in POSES if pose != last]]


def test_a_chosen_pose_may_repeat(picks):
    assert pose_to_draw("casual", "casual") == "casual"
    assert picks == []


@pytest.mark.parametrize("stored", [None, "retired-pose", 7, ["casual"], "surprise"])
def test_an_unknown_stored_pose_reads_as_surprise(stored):
    assert stored_pose(stored) == "surprise"


@pytest.mark.parametrize("lines", [[], [POWER_STANCE]], ids=["no-wishes", "wishes"])
async def test_the_pose_is_an_instruction_in_the_base_drawing_only(
    lines,
    client,
    auth_headers,
    preview_setup,
    db_session,
    layer_transport,
    test_user_with_preferences,
):
    outfit = await configure_layers(
        db_session, preview_setup, [("t-shirt", "base"), ("jacket", "outer")]
    )
    await save_setting(client, auth_headers, lines=lines, pose="walking")
    await upload(client, auth_headers)
    await PreviewService(db_session).generate(outfit.id, preview_setup["user"], False)
    base, layer = [request_prompt(body) for body in layer_transport.requests]
    assert drawn(base) == ["walking"]
    assert "whole person is in the picture from head to feet" in base
    assert "Draw the person in this pose" not in layer
    wins = "which wins over any wish about pose or stance."
    assert base.count(wins) == len(lines)
    if lines:
        assert base.index("</preview_preferences>") < base.index(sentence("walking"))


async def test_surprise_never_repeats_an_outfits_last_pose(
    client,
    auth_headers,
    preview_setup,
    provider,
    picks,
    db_session,
):
    await upload(client, auth_headers)
    url = preview_setup["url"]
    poses = []
    for address in (url, *[url + "?regenerate=true"] * 3):
        response = await client.post(address, headers=auth_headers)
        assert response.status_code == 200, response.text
        poses += drawn(provider.call_args.args[1])
        saved = await db_session.get(OutfitPreview, preview_setup["outfit"], populate_existing=True)
        assert saved.usage["_pose"] == poses[-1]
    assert poses == ["casual", "pockets", "casual", "pockets"]


async def test_a_failed_redraw_does_not_count_as_the_last_pose(
    client,
    auth_headers,
    preview_setup,
    provider,
    picks,
):
    await upload(client, auth_headers)
    url = preview_setup["url"]
    assert (await client.post(url, headers=auth_headers)).status_code == 200
    provider.side_effect = RuntimeError("down")
    failed = await client.post(url + "?regenerate=true", headers=auth_headers)
    assert failed.status_code == 502
    provider.side_effect = None
    assert (await client.post(url + "?regenerate=true", headers=auth_headers)).status_code == 200
    assert "casual" not in picks[-1] and "pockets" in picks[-1]


async def test_a_redraw_pose_is_for_one_drawing(
    client,
    auth_headers,
    preview_setup,
    provider,
    picks,
):
    await upload(client, auth_headers)
    before = await save_setting(client, auth_headers, pose="relaxed")
    url = preview_setup["url"] + "?regenerate=true"
    seen = []
    for body in ({"pose": "power"}, {"note": ""}, {"pose": "surprise"}):
        assert (await client.post(url, headers=auth_headers, json=body)).status_code == 200
        seen += drawn(provider.call_args.args[1])
    assert seen == ["power", "relaxed", "casual"]
    after = (await client.get(URL, headers=auth_headers)).json()["preview_preferences"]
    assert after == before


async def test_unknown_poses_are_refused(
    client,
    auth_headers,
    preview_setup,
    provider,
):
    await upload(client, auth_headers)
    current = (await client.get(URL, headers=auth_headers)).json()["preview_preferences"]
    assert current["pose"] == "surprise"
    for unknown in ("arms-crossed", "", None):
        response = await client.patch(
            URL,
            headers=auth_headers,
            json={"preview_preferences": {**current, "pose": unknown}},
        )
        assert response.status_code == 422
    response = await client.post(
        preview_setup["url"] + "?regenerate=true",
        headers=auth_headers,
        json={"pose": "arms-crossed"},
    )
    assert response.status_code == 422
    assert provider.call_count == 0


async def test_an_unknown_stored_pose_still_reads_and_draws(
    client,
    auth_headers,
    preview_setup,
    provider,
    picks,
    db_session,
    test_user_with_preferences,
):
    preference = await db_session.get(UserPreference, test_user_with_preferences.id)
    preference.preview_preferences = {"lines": [], "tuck": "outfit", "rev": "one", "pose": "gone"}
    await db_session.commit()
    read = (await client.get(URL, headers=auth_headers)).json()["preview_preferences"]
    assert read["pose"] == "surprise"
    await upload(client, auth_headers)
    result = await client.post(preview_setup["url"], headers=auth_headers)
    assert result.status_code == 200, result.text
    assert drawn(provider.call_args.args[1]) == ["casual"]


async def test_changing_the_pose_keeps_saved_pictures_current(
    client,
    auth_headers,
    preview_setup,
    provider,
    db_session,
):
    async def keys():
        saved = await db_session.get(OutfitPreview, preview_setup["outfit"], populate_existing=True)
        fields = ["cache_key", "clothes_key", "person_key", "preferences_key"]
        await db_session.refresh(saved, attribute_names=fields)
        return [getattr(saved, field) for field in fields]

    await upload(client, auth_headers)
    url = preview_setup["url"]
    assert (await client.post(url, headers=auth_headers)).status_code == 200
    first_keys = await keys()
    await save_setting(client, auth_headers, pose="power")
    saved = (await client.get(url, headers=auth_headers)).json()
    assert saved["stale"] is False and saved["stale_reasons"] == []
    assert (await client.post(url, headers=auth_headers)).status_code == 200
    assert provider.call_count == 1
    assert (await client.post(url + "?regenerate=true", headers=auth_headers)).status_code == 200
    assert drawn(provider.call_args.args[1]) == ["power"]
    assert await keys() == first_keys


async def test_a_learned_note_keeps_the_pose(closet, client, auth_headers):
    await save_setting(client, auth_headers, pose="power")
    learned = await closet.learn(plan(add=["Look happy"], shirts="tucked"))
    assert learned["lines"] == ["Look happy"] and learned["tuck"] == "tucked"
    assert learned["pose"] == "power"


@pytest.mark.parametrize("with_rev", [False, True])
async def test_reset_keeps_the_pose(with_rev, client, test_user, auth_headers):
    saved = await save_setting(client, auth_headers, lines=["Look happy"], pose="power")
    body = {"json": {"rev": saved["rev"]}} if with_rev else {}
    reset = await client.post(URL + "/reset", headers=auth_headers, **body)
    assert reset.status_code == 200
    current = reset.json()["preview_preferences"]
    assert current["lines"] == [] and current["pose"] == "power"


async def test_a_save_that_leaves_the_pose_out_keeps_it(client, test_user, auth_headers):
    saved = await save_setting(client, auth_headers, pose="power")
    older_client = {"lines": ["Look happy"], "tuck": "outfit", "rev": saved["rev"]}
    response = await client.patch(
        URL, headers=auth_headers, json={"preview_preferences": older_client}
    )
    assert response.json()["preview_preferences"]["pose"] == "power"


async def test_a_pose_wish_does_not_change_the_drawn_pose(
    client,
    auth_headers,
    preview_setup,
    db_session,
    layer_transport,
    test_user_with_preferences,
    picks,
):
    await draw(
        client,
        auth_headers,
        preview_setup,
        db_session,
        test_user_with_preferences,
        [("t-shirt", "base")],
        ["Arms crossed", "Look thinner"],
        "Longer hem",
    )
    prompt = request_prompt(layer_transport.requests[0])
    assert drawn(prompt) == ["casual"]
    assert "Show every wish about build so clearly" in prompt
    assert "Follow them for expression, gaze, framing and how the clothes are worn." in prompt
    wishes = prompt.split("<preview_preferences>\n")[1].split("\n</preview_preferences>")[0]
    assert json.loads(wishes) == ["Arms crossed", "Look thinner"]
