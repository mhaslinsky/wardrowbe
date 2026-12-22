from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.database import Base
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion
from app.models.trip import Trip
from app.services.outfit_references import (
    OUTFIT_EXEMPT,
    OUTFIT_REFERENCES,
    SUGGESTION_EXEMPT,
    SUGGESTION_REFERENCES,
)
from app.utils.timezone import get_user_today
from tests.test_pairing_identity import create_generated, create_pairing
from tests.test_pairing_identity import pieces as pieces
from tests.test_studio_identity import save_look
from tests.test_studio_identity import wardrobe as wardrobe


async def suggestions_for(db_session, user_id):
    rows = await db_session.scalars(
        select(OutfitSuggestion)
        .where(OutfitSuggestion.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    return list(rows)


@pytest.mark.asyncio
async def test_never_on_a_pairing_still_blocks_it_after_deletion(
    client, auth_headers, db_session, test_user, pieces
):
    pairing = await create_pairing(client, auth_headers, pieces)
    (suggestion,) = await suggestions_for(db_session, test_user.id)
    await client.post(f"/api/v1/suggestions/{suggestion.id}/never", headers=auth_headers, json={})

    await client.delete(f"/api/v1/pairings/{pairing['id']}", headers=auth_headers)
    again = await client.post(
        f"/api/v1/pairings/item/{pieces[0]}", json={"items": pieces[1:]}, headers=auth_headers
    )
    assert again.status_code == 409, again.text

    rows = await suggestions_for(db_session, test_user.id)
    assert [row.status for row in rows] == ["not_today"]
    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == UUID(pairing["id"])))


@pytest.mark.asyncio
async def test_a_look_saved_with_socks_outlives_its_pairing_but_not_the_suggestion(
    client, auth_headers, db_session, test_user, wardrobe
):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    pairing = await create_pairing(client, auth_headers, pieces)
    look = await save_look(client, auth_headers, [*pieces, wardrobe["socks"]])
    assert look["id"] == pairing["id"]

    await client.delete(f"/api/v1/pairings/{pairing['id']}", headers=auth_headers)

    assert await suggestions_for(db_session, test_user.id) == []
    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == UUID(pairing["id"])))


@pytest_asyncio.fixture
async def closet(db_session, test_user):
    items = {}
    for name, item_type in [
        ("shirt", "shirt"),
        ("pants", "pants"),
        ("sneakers", "sneakers"),
        ("boots", "boots"),
        ("socks", "socks"),
    ]:
        items[name] = ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=item_type,
            image_path=f"test/{name}.jpg",
            status=ItemStatus.ready,
        )
        db_session.add(items[name])
    await db_session.commit()
    return {name: str(item.id) for name, item in items.items()}


class Scene:
    def __init__(self, client, headers, db, user, closet):
        self.client, self.headers, self.db = client, headers, db
        self.user_id, self.today, self.user, self.closet = (
            user.id,
            get_user_today(user),
            user,
            closet,
        )

    async def call(self, method, url, **kwargs):
        response = await self.client.request(
            method, f"/api/v1{url}", headers=self.headers, **kwargs
        )
        assert response.status_code < 300, f"{url}: {response.text}"
        return response.json() if response.content else None

    async def pairing(self, names, *, external=False):
        pieces = [self.closet[name] for name in names]
        if external:
            return (await create_pairing(self.client, self.headers, pieces))["id"]
        return await create_generated(self.client, self.headers, pieces)

    async def outfit_of(self, pairing):
        suggestion = await self.db.get(OutfitSuggestion, UUID(pairing))
        return str(suggestion.outfit_id)

    async def look(self, names):
        return await save_look(self.client, self.headers, [self.closet[name] for name in names])

    async def ids(self, model):
        rows = await self.db.scalars(select(model.id).where(model.user_id == self.user_id))
        return {str(row) for row in rows}

    async def listed(self, **params):
        body = await self.call("GET", "/pairings", params=params)
        return {row["id"] for row in body["pairings"]}

    async def your_day(self):
        return {row["id"] for row in await self.call("GET", "/suggestions")}


@pytest.fixture
def scene(client, auth_headers, db_session, test_user, closet):
    return Scene(client, auth_headers, db_session, test_user, closet)


PIECES = ["shirt", "pants", "sneakers"]


async def use_untouched(scene, pairing):
    pass


async def use_never_mark_only(scene, pairing):
    row = await scene.db.get(Outfit, UUID(await scene.outfit_of(pairing)))
    row.never_at = datetime.now(UTC)
    await scene.db.commit()


async def use_viewed(scene, pairing):
    await scene.your_day()


async def use_expired(scene, pairing):
    suggestion = await scene.db.get(OutfitSuggestion, UUID(pairing))
    suggestion.status = "expired"
    await scene.db.commit()


async def use_skipped_then_undone(scene, pairing):
    other = await scene.look(["shirt", "boots"])
    wear = await scene.call(
        "POST", f"/outfits/{other['id']}/wear-today", json={"scheduled_for": str(scene.today)}
    )
    await scene.call("POST", f"/outfits/{wear['id']}/undo-wear")


async def use_never(scene, pairing):
    await scene.call("POST", f"/suggestions/{pairing}/never")


async def use_not_today(scene, pairing):
    await scene.call("POST", f"/suggestions/{pairing}/not-today")


async def use_saved(scene, pairing):
    await scene.call(
        "POST",
        f"/outfits/{await scene.outfit_of(pairing)}/clone-to-lookbook",
        json={"name": "Keeper"},
    )


async def use_rated(scene, pairing):
    await scene.call("PUT", f"/outfits/{await scene.outfit_of(pairing)}/rating", json={"rating": 4})


async def use_worn(scene, pairing):
    await scene.call("POST", f"/suggestions/{pairing}/wear")


async def use_swapped(scene, pairing):
    pieces = [scene.closet[name] for name in ["shirt", "pants", "boots"]]
    await scene.call("POST", f"/suggestions/{pairing}/wear", json={"item_ids": pieces})


async def use_comment(scene, pairing):
    await scene.call(
        "POST", f"/outfits/{await scene.outfit_of(pairing)}/feedback", json={"comment": "Nice"}
    )


async def use_edited(scene, pairing):
    pieces = [scene.closet[name] for name in ["shirt", "pants", "boots"]]
    outfit = await scene.outfit_of(pairing)
    await scene.call("PATCH", f"/outfits/{outfit}", json={"items": pieces})


async def use_trip_day(scene, pairing):
    suggestion = await scene.db.get(OutfitSuggestion, UUID(pairing))
    day = {"date": str(scene.today), "suggestion_id": pairing}
    day["outfit_id"] = str(suggestion.outfit_id)
    scene.db.add(
        Trip(
            user_id=scene.user_id,
            destination="Lisbon",
            start_date=scene.today,
            end_date=scene.today,
            occasions=["casual"],
            days=[day],
            packing=[],
        )
    )
    await scene.db.commit()


async def use_studio_socks(scene, pairing):
    await scene.look([*PIECES, "socks"])


# use: (row kept, suggestion kept) on the pairing's own row, then on a matched outfit
USES = {
    "untouched": (use_untouched, (False, False), (False, False)),
    "untouched_but_never": (use_never_mark_only, (True, False), (True, False)),
    "viewed": (use_viewed, (False, False), (False, False)),
    "expired": (use_expired, (False, False), (False, False)),
    "skipped_then_undone": (use_skipped_then_undone, (False, False), (False, False)),
    "never": (use_never, (True, True), (False, True)),
    "not_today": (use_not_today, (True, True), (False, True)),
    "saved": (use_saved, (True, False), (False, False)),
    "rated": (use_rated, (True, False), (True, False)),
    "worn": (use_worn, (True, True), (False, True)),
    "swapped": (use_swapped, (True, True), (False, True)),
    "comment": (use_comment, (True, False), (True, False)),
    "edited": (use_edited, (True, False), (True, False)),
    "trip_day": (use_trip_day, (True, True), (False, True)),
    "studio_socks": (use_studio_socks, (True, False), (False, False)),
}


async def delete_pairing(scene, pairing):
    await scene.call("DELETE", f"/pairings/{pairing}")

    body = await scene.call("GET", "/outfits", params={"has_source_item": True})
    assert pairing not in {row["id"] for row in body["outfits"]}


async def delete_and_check(scene, pairing, row_kept, suggestion_kept, *, on_day=False):
    outfits, suggestions = await scene.ids(Outfit), await scene.ids(OutfitSuggestion)
    listed = await scene.listed()

    await delete_pairing(scene, pairing)

    assert await scene.ids(Outfit) == outfits - (set() if row_kept else {pairing})
    assert await scene.ids(OutfitSuggestion) == suggestions - (
        set() if suggestion_kept else {pairing}
    )
    assert await scene.listed() == listed - {pairing}
    assert await scene.listed(source_type="shirt") == listed - {pairing}
    assert (pairing in await scene.your_day()) is on_day
    again = await scene.client.delete(f"/api/v1/pairings/{pairing}", headers=scene.headers)
    assert again.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
@pytest.mark.parametrize("use", USES)
async def test_deletion_by_use(scene, use, matched):
    act, own, on_match = USES[use]
    if matched:
        await scene.look(PIECES)
    pairing = await scene.pairing(PIECES)
    await act(scene, pairing)
    row_kept, suggestion_kept = on_match if matched else own

    await delete_and_check(scene, pairing, row_kept, suggestion_kept, on_day=use == "trip_day")


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
async def test_never_still_blocks_after_deletion_and_regeneration(scene, matched):
    if matched:
        await scene.look(PIECES)
    pairing = await scene.pairing(PIECES)
    await use_never(scene, pairing)
    await delete_pairing(scene, pairing)
    suggestions = await scene.ids(OutfitSuggestion)

    pieces = [scene.closet[name] for name in PIECES]
    await create_generated(scene.client, scene.headers, pieces, expected=0)

    assert await scene.ids(OutfitSuggestion) == suggestions


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
async def test_undoing_a_wear_after_deletion_does_not_bring_the_pairing_back(scene, matched):
    if matched:
        await scene.look(PIECES)
    pairing = await scene.pairing(PIECES)
    wear = await scene.call("POST", f"/suggestions/{pairing}/wear")
    await delete_pairing(scene, pairing)
    worn = await scene.db.scalar(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == UUID(wear["wear_id"]))
    )

    await scene.call("POST", f"/outfits/{worn}/undo-wear")

    suggestion = await scene.db.get(OutfitSuggestion, UUID(pairing), populate_existing=True)
    assert (suggestion.status, suggestion.origin) == ("expired", "manual")
    assert await scene.your_day() == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
async def test_an_external_pairing_is_removed_the_same_way(scene, matched):
    if matched:
        await scene.look(PIECES)
    pairing = await scene.pairing(PIECES, external=True)

    await delete_and_check(scene, pairing, False, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
@pytest.mark.parametrize("gone", ["shirt", "socks"])
async def test_a_pairing_with_a_hard_deleted_item_is_removed(scene, gone, matched):
    look = await scene.look(PIECES) if matched else None
    pairing = await scene.pairing([*PIECES, "socks"], external=True)
    await scene.call("DELETE", f"/items/{scene.closet[gone]}")
    outfits, suggestions = await scene.ids(Outfit), await scene.ids(OutfitSuggestion)

    if matched:
        # The delete merged the pairing into the look with the same main pieces.
        look_id = str(look["id"] if isinstance(look, dict) else look)
        redirect = await scene.db.get(OutfitIdMap, UUID(pairing), populate_existing=True)
        assert str(redirect.new_outfit_id) == look_id
        assert pairing not in await scene.listed()
        refused = await scene.client.delete(f"/api/v1/pairings/{pairing}", headers=scene.headers)
        assert refused.status_code == 404
        assert await scene.ids(Outfit) == outfits
        assert await scene.ids(OutfitSuggestion) == suggestions
        return

    await delete_pairing(scene, pairing)

    assert await scene.ids(Outfit) == outfits - {pairing}
    assert await scene.ids(OutfitSuggestion) == suggestions - {pairing}


@pytest.mark.asyncio
@pytest.mark.parametrize("socks", [False, True], ids=["identical", "differ_in_socks"])
@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
async def test_sibling_pairings_each_remove_their_own(scene, order, socks):
    made = [
        await scene.pairing(PIECES, external=True),
        await scene.pairing([*PIECES, "socks"] if socks else PIECES, external=True),
    ]
    first, second = (made[index] for index in order)

    # Only the first of them made an outfit; it goes with the last suggestion on it.
    outfit = await scene.outfit_of(made[0])
    await scene.call("DELETE", f"/pairings/{first}")
    assert await scene.listed() == {second}
    assert outfit in await scene.ids(Outfit)
    await delete_pairing(scene, second)

    # One whose pieces differ from the outfit's reads as an edit, so the outfit is kept.
    assert (outfit in await scene.ids(Outfit)) is (socks and second == made[1])
    assert await scene.ids(OutfitSuggestion) == set()


@pytest.mark.asyncio
async def test_a_sibling_that_matched_a_never_outfit_takes_nothing_with_it(scene):
    first = await scene.pairing(PIECES)
    await use_never(scene, first)
    pieces = [scene.closet[name] for name in PIECES]
    suggestions = await scene.ids(OutfitSuggestion)

    await create_generated(scene.client, scene.headers, pieces, expected=0)

    assert await scene.ids(OutfitSuggestion) == suggestions


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
async def test_a_pairing_with_a_removed_piece_is_kept(scene, matched):
    if matched:
        await scene.look(PIECES)
    pairing = await scene.pairing([*PIECES, "socks"], external=True)
    await scene.call(
        "PATCH",
        f"/outfits/{await scene.outfit_of(pairing)}",
        json={"items": [scene.closet[name] for name in PIECES]},
    )

    await delete_and_check(scene, pairing, True, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("matched", [False, True], ids=["own", "matched"])
async def test_a_not_today_note_survives_wear_undo_and_deletion(scene, matched):
    if matched:
        await scene.look(PIECES)
    pairing = await scene.pairing(PIECES)
    await scene.call("POST", f"/suggestions/{pairing}/not-today", json={"comment": "Too warm"})
    wear = await scene.call("POST", f"/suggestions/{pairing}/wear")
    worn = await scene.db.scalar(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == UUID(wear["wear_id"]))
    )
    await scene.call("POST", f"/outfits/{worn}/undo-wear")

    await delete_pairing(scene, pairing)

    suggestion = await scene.db.get(OutfitSuggestion, UUID(pairing), populate_existing=True)
    assert (suggestion.dismiss_comment, suggestion.origin) == ("Too warm", "manual")


@pytest.mark.asyncio
async def test_undoing_a_wear_reopens_a_manual_suggestion_with_no_occasion(scene):
    pairing = await scene.pairing(PIECES)
    wear = await scene.call("POST", f"/suggestions/{pairing}/wear")
    suggestion = await scene.db.get(OutfitSuggestion, UUID(pairing), populate_existing=True)
    suggestion.origin, suggestion.occasion = "manual", None
    await scene.db.commit()
    worn = await scene.db.scalar(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == UUID(wear["wear_id"]))
    )

    await scene.call("POST", f"/outfits/{worn}/undo-wear")

    suggestion = await scene.db.get(OutfitSuggestion, UUID(pairing), populate_existing=True)
    assert suggestion.status == "suggested"


def foreign_keys_to(table):
    return {
        (column.table.name, column.name)
        for model_table in Base.metadata.tables.values()
        for column in model_table.columns
        for key in column.foreign_keys
        if key.column.table.name == table
    }


@pytest.mark.parametrize(
    "table,listed",
    [
        ("outfits", (*OUTFIT_REFERENCES, *OUTFIT_EXEMPT)),
        ("outfit_suggestions", (*SUGGESTION_REFERENCES, *SUGGESTION_EXEMPT)),
    ],
)
def test_every_foreign_key_is_counted_or_exempt(table, listed):
    names = {(column.class_.__tablename__, column.key) for column in listed}

    assert foreign_keys_to(table) - names == set()
