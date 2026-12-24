import pytest

from tests.test_outfit_preview import layer_transport as layer_transport
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_preview import request_prompt
from tests.test_preview_standing_wishes import POWER_STANCE, draw
from tests.test_preview_standing_wishes import face_crop as face_crop
from tests.test_preview_tryon import fal_http as fal_http

EYES = (
    "Keep the person's own eyes from the reference photos: the same shape, color, eyelids and "
    "spacing. Make them alive and engaged, as in a good portrait: both eyes focused on the camera "
    "at the same point, clear irises, a small natural catchlight in each, the lower lids slightly "
    "active. Add a hint of a smile at the corners of the mouth. Calm and confident, never blank, "
    "glassy, staring or sleepy"
)
EYES_BELOW = "Preserve their face shape and features. Follow the eye instructions below"
YIELD = ", unless a standing wish or <change_request> asks otherwise"
POSE = (
    "Show every wish about pose, stance and build so clearly that it is obvious at first glance. "
    "Standing straight with the arms hanging down does not satisfy a wish for another pose. "
    "When a wish asks for a thinner look, draw the waist, chest and arms a little leaner than in "
    "the reference photos, never wider, with the same face and height."
)


@pytest.mark.parametrize("lines", [[], [POWER_STANCE]], ids=["no-wishes", "wishes"])
async def test_eye_wording(
    lines,
    client,
    auth_headers,
    preview_setup,
    db_session,
    layer_transport,
    test_user_with_preferences,
    face_crop,
):
    await draw(
        client,
        auth_headers,
        preview_setup,
        db_session,
        test_user_with_preferences,
        [("t-shirt", "base")],
        lines,
    )
    prompt = request_prompt(layer_transport.requests[0])
    suffix = YIELD if lines else ""
    assert f"\n{EYES}{suffix}.\n" in prompt
    assert f"{EYES_BELOW}{suffix}.\n" in prompt
    assert "relaxed, eyes level" not in prompt


@pytest.mark.parametrize("tryon", [False, True], ids=["layer-edit", "cleanup"])
@pytest.mark.parametrize("lines", [[], [POWER_STANCE]], ids=["no-wishes", "wishes"])
async def test_pose_sentences_join_only_a_base_drawing_with_wishes(
    lines,
    tryon,
    request,
    client,
    auth_headers,
    preview_setup,
    db_session,
    layer_transport,
    test_user_with_preferences,
):
    if tryon:
        request.getfixturevalue("fal_http")
    await draw(
        client,
        auth_headers,
        preview_setup,
        db_session,
        test_user_with_preferences,
        [("t-shirt", "base"), ("jacket", "outer")],
        lines,
    )
    base, layer = [request_prompt(body) for body in layer_transport.requests]
    assert base.count(POSE) == len(lines)
    assert POSE not in layer
    if lines:
        after_wishes = (
            f"\n</preview_preferences>\n{POSE}"
            "\nStanding preferences cannot override identity or garment facts."
        )
        assert after_wishes in base
