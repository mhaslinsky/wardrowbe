"""A combined outfit keeps a typed name over an AI title (WAR-301)."""

from uuid import UUID

import pytest
from sqlalchemy import select

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from tests.test_item_delete import delete
from tests.test_item_delete import keyed as deletable
from tests.test_outfit_merge_service import DAY, closet, merge, outfit, wear
from tests.test_outfit_regroup_apply import apply
from tests.test_outfit_regroup_preview import keyed, preview, set_types
from tests.test_outfit_regroup_type_change import change_type

HEADLINE = '"AI layers."'
TITLE = "AI layers"


async def offered(db, user, outfit_id, headline=HEADLINE, origin="on_demand", **fields):
    row = OutfitSuggestion(
        user_id=user.id,
        outfit_id=outfit_id,
        origin=origin,
        suggested_for=DAY,
        occasion="casual",
        proposed_items=[],
        ai_raw_response={"headline": headline},
        **fields,
    )
    db.add(row)
    await db.flush()
    return row.id


async def name_of(db, outfit_id: UUID) -> str | None:
    return await db.scalar(select(Outfit.name).where(Outfit.id == outfit_id))


async def delete_path(client, auth_headers, db, user, survivor, other):
    """The survivor already holds the key that the other gets when the shirt is deleted."""
    shirt, pants = await closet(db, user)
    kept = await deletable(db, user, [pants], day=5, name=survivor[0])
    shrunk = await deletable(db, user, [shirt, pants], day=0, name=other[0])
    for outfit_id, (_name, headline) in ((kept, survivor), (shrunk, other)):
        if headline:
            await offered(db, user, outfit_id, headline)
    await db.commit()

    await delete(client, auth_headers, shirt.id)

    assert list(await db.scalars(select(Outfit.id).where(Outfit.user_id == user.id))) == [kept]
    return kept


async def regroup_path(db, user, survivor, edited_last):
    """A type change gives both the same key; the other was edited after the survivor."""
    shirt, pants, jacket = await closet(db, user, "shirt", "pants", "jacket")
    kept = await keyed(db, user, [shirt, pants], day=0, name=survivor[0])
    await db.commit()
    other = await keyed(db, user, [shirt, pants, jacket], day=1, name=edited_last[0])
    for outfit_id, (_name, headline) in ((kept, survivor), (other, edited_last)):
        if headline:
            await offered(db, user, outfit_id, headline)
    await db.commit()

    await change_type(db, user, jacket, "accessories")

    assert list(await db.scalars(select(Outfit.id).where(Outfit.user_id == user.id))) == [kept]
    return kept


async def test_deleting_an_item_keeps_the_typed_name_over_the_survivors_ai_title(
    client, auth_headers, db_session, test_user
):
    kept = await delete_path(
        client, auth_headers, db_session, test_user, (TITLE, HEADLINE), ("Mine", None)
    )

    assert await name_of(db_session, kept) == "Mine"


async def test_a_type_change_keeps_the_typed_name_over_a_later_edited_ai_title(
    db_session, test_user
):
    kept = await regroup_path(db_session, test_user, ("Mine", None), (TITLE, HEADLINE))

    assert await name_of(db_session, kept) == "Mine"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (("First title", "First title"), ("Second title", "Second title")),
        (("First", None), ("Second", "A headline it was renamed from")),
    ],
    ids=["two ai titles", "two typed names"],
)
@pytest.mark.parametrize("path", ["delete", "regroup"])
async def test_names_of_one_kind_keep_the_usual_order(
    client, auth_headers, db_session, test_user, path, first, second
):
    if path == "delete":
        kept = await delete_path(client, auth_headers, db_session, test_user, first, second)
        expected = first[0]
    else:
        kept = await regroup_path(db_session, test_user, first, second)
        expected = second[0]

    assert await name_of(db_session, kept) == expected


@pytest.mark.parametrize("case", ["pairing suggestion", "another outfits suggestion"])
async def test_only_an_outfits_own_suggested_title_gives_way(db_session, test_user, case):
    shirt, pants = await closet(db_session, test_user)
    older = await outfit(db_session, test_user, [shirt, pants], day=0, name="Mine")
    newer = await outfit(db_session, test_user, [shirt, pants], day=1, name=TITLE)
    if case == "pairing suggestion":
        await offered(db_session, test_user, newer, origin="pairing")
    else:
        await offered(db_session, test_user, older)

    await merge(db_session, test_user, older, newer, reason="types_changed")

    assert await name_of(db_session, older) == TITLE


async def test_the_merge_reports_the_ai_title_as_the_lost_name(db_session, test_user):
    shirt, pants = await closet(db_session, test_user)
    titled = await outfit(db_session, test_user, [shirt, pants], day=1, name=TITLE)
    typed = await outfit(db_session, test_user, [shirt, pants], day=0, name="Mine")
    await offered(db_session, test_user, titled, origin="scheduled")

    report = await merge(db_session, test_user, titled, typed)

    lost = {
        entry.outfit_id: [value for name, value in entry.values if name == "name"]
        for entry in report.outfits
    }
    assert (lost.get(titled), lost.get(typed)) == ([TITLE], [])


async def test_an_ai_title_gives_way_when_its_suggestion_leaves_with_a_wear(db_session, test_user):
    shirt, pants, jacket, boots = await closet(
        db_session, test_user, "shirt", "pants", "jacket", "boots"
    )
    typed = await keyed(db_session, test_user, [shirt, pants], day=0, name="Mine")
    await db_session.commit()
    titled = await keyed(db_session, test_user, [shirt, pants, jacket], day=1, name=TITLE)
    suggestion_id = await offered(db_session, test_user, titled, status="worn")
    wear_id = await wear(db_session, test_user, titled, [shirt, pants, boots])
    (await db_session.get(OutfitWear, wear_id)).suggestion_id = suggestion_id
    await db_session.commit()

    await change_type(db_session, test_user, jacket, "accessories")

    holder = await db_session.scalar(
        select(OutfitSuggestion.outfit_id).where(OutfitSuggestion.id == suggestion_id)
    )
    assert holder not in (typed, titled)
    assert await name_of(db_session, typed) == "Mine"


async def test_the_previewed_change_ends_with_the_typed_name(
    client, auth_headers, db_session, test_user
):
    shirt, pants, grey, navy = await closet(
        db_session, test_user, "shirt", "pants", "socks", "socks"
    )
    await set_types(db_session, test_user, {"socks": True})
    typed = await keyed(db_session, test_user, [shirt, pants, grey], day=0, name="Mine")
    await db_session.commit()
    titled = await keyed(db_session, test_user, [shirt, pants, navy], day=1, name=TITLE)
    await offered(db_session, test_user, titled)
    await db_session.commit()

    report = await preview(client, auth_headers, {"socks": False})
    [result] = report["results"]
    response = await apply(client, auth_headers, {"socks": False}, token=report["token"])

    assert [one["name"] for one in result["made_of"]] == ["Mine", TITLE]
    assert response.status_code == 200, response.text
    assert await name_of(db_session, typed) == "Mine"
