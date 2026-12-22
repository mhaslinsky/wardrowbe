from dataclasses import dataclass
from itertools import permutations
from uuid import UUID, uuid4

import pytest

from app.main import app
from app.models import User, UserPreference
from app.services.outfit_identity import outfit_identity_key
from app.utils.auth import get_current_user

PREFERENCES = "/api/v1/users/me/preferences"
FIELD = "outfit_identity_types"
OUTFIT_ID = UUID(int=100)


@dataclass(frozen=True)
class Piece:
    id: UUID
    type: str


def piece(number: int, kind: str) -> Piece:
    return Piece(UUID(int=number), kind)


@pytest.mark.parametrize(
    ("kind", "counts"),
    [
        ("socks", False),
        ("vest", True),
        ("suit", True),
        ("tights", True),
        ("underwear", False),
        ("shoes", True),
        ("tie", False),
        ("leggings", True),
        ("camisole", True),
        ("bodysuit", True),
        ("sweatshirt", True),
        ("heels", True),
        ("flats", True),
        ("overalls", True),
        ("poncho", True),
        ("watch", False),
        ("future-type", True),
    ],
)
def test_role_default(kind, counts):
    top, garment = piece(1, "shirt"), piece(2, kind)
    expected = f"{top.id},{garment.id}" if counts else str(top.id)
    assert outfit_identity_key([top, garment], None, OUTFIT_ID) == expected


@pytest.mark.parametrize(
    ("base_types", "first_type", "second_type", "same"),
    [
        (("shirt", "jeans", "shoes"), "socks", "socks", True),
        (("shirt", "jeans"), "shoes", "shoes", False),
        (("jeans", "boots"), "socks", "socks", True),
        (("dress", "heels"), "watch", "watch", True),
        (("dress",), "flats", "heels", False),
    ],
)
def test_piece_swap(base_types, first_type, second_type, same):
    base = [piece(number, kind) for number, kind in enumerate(base_types, start=1)]
    before = outfit_identity_key([*base, piece(10, first_type)], {}, OUTFIT_ID)
    after = outfit_identity_key([*base, piece(11, second_type)], {}, OUTFIT_ID)
    assert (before == after) is same


def test_belt_override_distinguishes_outfits():
    dress, first_belt, second_belt = piece(1, "dress"), piece(2, "belt"), piece(3, "belt")
    assert outfit_identity_key([dress, first_belt], {"belt": True}, OUTFIT_ID) == (
        f"{dress.id},{first_belt.id}"
    )
    assert outfit_identity_key([dress, second_belt], {"belt": True}, OUTFIT_ID) == (
        f"{dress.id},{second_belt.id}"
    )
    assert outfit_identity_key([dress, first_belt], {"dress": False, "belt": True}, OUTFIT_ID) == (
        f"{dress.id},{first_belt.id}"
    )


def test_only_ride_alongs_use_every_piece():
    belt, watch = piece(1, "belt"), piece(2, "watch")
    assert outfit_identity_key([watch, belt], None, OUTFIT_ID) == f"{belt.id},{watch.id}"


def test_top_without_bottom_counts_on_its_own():
    top, socks = piece(1, "top"), piece(2, "socks")
    assert outfit_identity_key([top, socks], {}, OUTFIT_ID) == str(top.id)


def test_itemless_outfits_use_their_own_ids():
    other_outfit = UUID(int=101)
    assert outfit_identity_key([], None, OUTFIT_ID) == str(OUTFIT_ID)
    assert outfit_identity_key([], None, other_outfit) == str(other_outfit)


def test_item_order_and_duplicates_do_not_change_key():
    top, jeans, socks = piece(1, "shirt"), piece(2, "jeans"), piece(3, "socks")
    for ordered_pieces in permutations([top, jeans, socks, top]):
        assert outfit_identity_key(iter(ordered_pieces), None, OUTFIT_ID) == f"{top.id},{jeans.id}"


async def change_types(client, settings):
    """Saving these types goes through preview and apply."""
    previewed = await client.post(f"{PREFERENCES}/outfit-types/preview", json={FIELD: settings})
    assert previewed.status_code == 200, previewed.text
    applied = await client.post(
        f"{PREFERENCES}/outfit-types/apply",
        json={FIELD: settings, "token": previewed.json()["token"]},
    )
    assert applied.status_code == 200, applied.text


async def test_setting_saved_per_user_and_reset(client, db_session, test_user):
    app.dependency_overrides[get_current_user] = lambda: test_user
    response = await client.get(PREFERENCES)
    assert response.status_code == 200, response.text
    assert response.json()[FIELD] == {}

    settings = {"belt": True, "socks": False}
    await change_types(client, settings)
    assert (await client.get(PREFERENCES)).json()[FIELD] == settings
    unrelated = await client.patch(PREFERENCES, json={"variety_level": "high"})
    assert unrelated.status_code == 200, unrelated.text

    other = User(
        id=uuid4(), external_id=str(uuid4()), email=f"{uuid4()}@example.com", display_name="Other"
    )
    db_session.add(other)
    await db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: other
    assert (await client.get(PREFERENCES)).json()[FIELD] == {}

    app.dependency_overrides[get_current_user] = lambda: test_user
    db_session.expunge_all()
    assert (await client.get(PREFERENCES)).json()[FIELD] == settings
    await change_types(client, {})
    assert (await client.get(PREFERENCES)).json()[FIELD] == {}

    await change_types(client, settings)
    response = await client.post(f"{PREFERENCES}/reset")
    assert response.status_code == 200, response.text
    assert response.json()[FIELD] == settings
    assert (await client.get(PREFERENCES)).json()[FIELD] == settings


@pytest.mark.parametrize("malformed", [[], None, {"unknown": True}, {"belt": 1}, {"belt": "true"}])
async def test_malformed_setting_rejected(client, auth_headers, malformed):
    response = await client.patch(PREFERENCES, headers=auth_headers, json={FIELD: malformed})
    assert response.status_code == 422, response.text


async def test_invalid_stored_entries_use_defaults(client, db_session, test_user, auth_headers):
    db_session.add(
        UserPreference(
            user_id=test_user.id,
            outfit_identity_types={"belt": True, "shoes": 1, "future-type": False},
        )
    )
    await db_session.commit()
    response = await client.get(PREFERENCES, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()[FIELD] == {"belt": True}


@pytest.mark.parametrize("kind", ["shirt", "jeans", "suit", "dress", "sneakers"])
def test_a_stored_off_cannot_switch_off_a_minimum_type(kind):
    core, belt = piece(1, kind), piece(2, "belt")
    assert outfit_identity_key([core, belt], {kind: False}, OUTFIT_ID) == str(core.id)


def test_a_type_with_no_known_role_stays_the_persons_choice():
    top, other = piece(1, "shirt"), piece(2, "mystery")
    assert outfit_identity_key([top, other], {"mystery": False}, OUTFIT_ID) == str(top.id)


@pytest.mark.parametrize("route", ["preview", "apply"])
async def test_preview_and_apply_refuse_to_switch_off_a_minimum_type(client, auth_headers, route):
    response = await client.post(
        f"{PREFERENCES}/outfit-types/{route}",
        json={FIELD: {"shirt": False}, "token": "0" * 64},
        headers=auth_headers,
    )

    assert response.status_code == 422, response.text
    assert "shirt" in response.text


async def test_an_old_off_for_a_minimum_type_is_dropped_when_read(
    client, auth_headers, db_session, test_user
):
    db_session.add(
        UserPreference(user_id=test_user.id, outfit_identity_types={"shirt": False, "belt": True})
    )
    await db_session.commit()

    shown = (await client.get(PREFERENCES, headers=auth_headers)).json()[FIELD]
    previewed = await client.post(
        f"{PREFERENCES}/outfit-types/preview", json={FIELD: shown}, headers=auth_headers
    )

    assert shown == {"belt": True}
    assert previewed.status_code == 200, previewed.text
