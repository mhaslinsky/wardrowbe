import pytest

from tests.test_outfit_preview import layer_transport as layer_transport
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_preview import request_prompt
from tests.test_preview_standing_wishes import POWER_STANCE, draw
from tests.test_preview_standing_wishes import face_crop as face_crop

EYES = (
    "Keep the person's own eyes from the reference photos: the same shape, color, eyelids and "
    "spacing. Make them alive and engaged, as in a good portrait: both eyes focused on the camera "
    "at the same point, clear irises, a small natural catchlight in each, the lower lids slightly "
    "active. Add a hint of a smile at the corners of the mouth. Calm and confident, never blank, "
    "glassy, staring or sleepy"
)
EYES_BELOW = "Preserve their face shape and features. Follow the eye instructions below"
YIELD = ", unless a standing wish or <change_request> asks otherwise"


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
