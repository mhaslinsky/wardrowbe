from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio

from app.api.items import _resolve_bulk_item_ids
from app.models.item import ClothingItem, ItemStatus
from app.models.user import User
from app.schemas.item import BulkDeleteRequest, ItemFilter
from app.services.item_service import ItemService
from app.utils.garment_vocabulary import TYPES
from app.utils.item_search import GROUPS, group_of_type, types_in_group

# name: (type, brand, colors, seasons, extra columns)
CLOSET = {
    "Graphic tee": ("t-shirt", "Uniqlo", ["blue"], ["summer"], {}),
    "Pocket T-Shirt": ("t-shirt", "Gap", ["navy"], ["all-season"], {}),
    "Plain crew": ("t-shirt", "Gap", ["white"], ["winter"], {}),
    "Knit shirt": ("shirt", "Gap", ["blue"], ["fall"], {}),
    "Olive cords": ("pants", "J.Crew", ["olive"], ["fall", "winter"], {}),
    "Stretch chinos": ("chinos", "J Crew", ["tan"], ["spring"], {}),
    "Selvedge": ("jeans", "jcrew", ["navy"], [], {}),
    "Killshot 2": ("sneakers", "Nike", ["white", "green"], ["spring", "summer"], {}),
    "Fisherman": ("sweater", None, ["cream"], ["winter"], {}),
    "Field": ("jacket", None, ["olive"], ["fall"], {"subtype": "bomber"}),
    "Old favorite": ("belt", None, ["brown"], ["all-season"], {"notes": "100% leather"}),
    "100 Club": ("socks", None, ["gray"], ["all-season"], {}),
}


async def _add(db_session, user, name, kind, brand, colors, seasons, extra):
    db_session.add(
        ClothingItem(
            user_id=user.id,
            name=name,
            type=kind,
            brand=brand,
            colors=colors,
            primary_color=colors[0],
            season=seasons,
            image_path=f"{uuid4()}.jpg",
            status=ItemStatus.ready,
            **extra,
        )
    )


@pytest_asyncio.fixture
async def closet(db_session, test_user):
    for name, row in CLOSET.items():
        await _add(db_session, test_user, name, *row)
    stranger = User(
        id=uuid4(),
        external_id=f"stranger-{uuid4()}",
        email=f"{uuid4()}@example.com",
        display_name="Stranger",
    )
    db_session.add(stranger)
    await db_session.flush()
    for name, row in CLOSET.items():
        await _add(db_session, stranger, name, *row)
    await db_session.commit()
    return test_user


async def _names(db_session, user, **filters) -> list[str]:
    items, total = await ItemService(db_session).get_list(
        user.id, ItemFilter(**filters), page_size=100
    )
    assert total == len(items)
    assert all(item.user_id == user.id for item in items)
    return sorted(item.name for item in items)


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("blue t-shirt", ["Graphic tee", "Pocket T-Shirt"]),
        ("t shirt blue", ["Graphic tee", "Pocket T-Shirt"]),
        ("Blue TEE", ["Graphic tee", "Pocket T-Shirt"]),
        ("blue tshirts", ["Graphic tee", "Pocket T-Shirt"]),
        ("j crew cords", ["Olive cords"]),
        ("jcrew", ["Olive cords", "Selvedge", "Stretch chinos"]),
        ("j.crew", ["Olive cords", "Selvedge", "Stretch chinos"]),
        ("  J   Crew  ", ["Olive cords", "Selvedge", "Stretch chinos"]),
        ("killshot", ["Killshot 2"]),
        ("pants", ["Olive cords", "Selvedge", "Stretch chinos"]),
        ("green", ["Field", "Killshot 2", "Olive cords"]),
        ("grey", ["100 Club"]),
        ("bomber olive", ["Field"]),
        ("100%", ["Old favorite"]),
        ("100% leather", ["Old favorite"]),
        ("_", []),
        ("cords velvet", []),
    ],
)
async def test_search(db_session, closet, search, expected):
    assert await _names(db_session, closet, search=search) == expected


@pytest.mark.parametrize("search", ["", "   "])
async def test_blank_search_is_no_filter(db_session, closet, search):
    assert await _names(db_session, closet, search=search) == sorted(CLOSET)


async def test_one_word_still_matches_inside_longer_words(db_session, closet):
    assert "Fisherman" in await _names(db_session, closet, search="sherm")
    assert await _names(db_session, closet, search="crew") == [
        "Olive cords",
        "Plain crew",
        "Selvedge",
        "Stretch chinos",
    ]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"seasons": ["spring"]}, ["100 Club", "Killshot 2", "Old favorite",
                                   "Pocket T-Shirt", "Selvedge", "Stretch chinos"]),
        ({"seasons": ["spring", "fall"], "colors": ["olive"]}, ["Field", "Olive cords"]),
        ({"group": "layers"}, ["Field", "Fisherman"]),
        ({"group": "tops"}, ["Graphic tee", "Knit shirt", "Plain crew", "Pocket T-Shirt"]),
        ({"group": "bottoms"}, ["Olive cords", "Selvedge", "Stretch chinos"]),
        ({"group": "shoes"}, ["Killshot 2"]),
        ({"group": "extras"}, ["100 Club", "Old favorite"]),
        ({"group": "bottoms", "colors": ["navy", "tan"]}, ["Selvedge", "Stretch chinos"]),
        ({"group": "tops", "seasons": ["winter"], "colors": ["navy", "white"]},
         ["Plain crew", "Pocket T-Shirt"]),
    ],
)  # fmt: skip
async def test_season_and_group(db_session, closet, filters, expected):
    assert await _names(db_session, closet, **filters) == expected


def test_every_type_belongs_to_exactly_one_group():
    grouped = Counter(kind for group in GROUPS for kind in types_in_group(group))
    assert grouped == Counter(TYPES)
    assert {group_of_type(kind) for kind in TYPES} == set(GROUPS)
    layers = {"jacket", "coat", "overshirt", "hoodie", "cardigan", "sweater"}
    assert layers <= set(types_in_group("layers"))


async def test_list_endpoint_takes_the_new_filters(client, auth_headers, closet):
    response = await client.get(
        "/api/v1/items",
        headers=auth_headers,
        params={"group": "bottoms", "seasons": "winter,spring", "colors": "olive,tan"},
    )
    assert response.status_code == 200, response.text
    assert sorted(item["name"] for item in response.json()["items"]) == [
        "Olive cords",
        "Stretch chinos",
    ]


@pytest.mark.parametrize("params", [{"group": "hats"}, {"seasons": "fall,autumn"}])
async def test_unknown_season_or_group_is_refused(client, auth_headers, params):
    listed = await client.get("/api/v1/items", headers=auth_headers, params=params)
    assert listed.status_code == 422, listed.text

    bulk_filters = {
        key: value.split(",") if key == "seasons" else value for key, value in params.items()
    }
    bulk = await client.post(
        "/api/v1/items/bulk/delete",
        headers=auth_headers,
        json={"select_all": True, "filters": bulk_filters},
    )
    assert bulk.status_code == 422, bulk.text


@pytest.mark.parametrize(
    "filters",
    [
        {"search": "blue t-shirt"},
        {"group": "bottoms", "seasons": ["winter"]},
    ],
)
async def test_bulk_selection_equals_the_list(db_session, closet, filters):
    service = ItemService(db_session)
    listed, _ = await service.get_list(closet.id, ItemFilter(**filters), page_size=100)
    request = BulkDeleteRequest(select_all=True, filters=filters)
    selected, _, has_more = await _resolve_bulk_item_ids(service, closet.id, request, "delete")
    assert listed
    assert not has_more
    assert set(selected) == {item.id for item in listed}


async def test_notes_match_the_text_with_its_inner_spaces(db_session, test_user):
    notes = {"notes": "hem  taken up"}
    await _add(db_session, test_user, "Altered", "jeans", None, ["blue"], [], notes)
    await db_session.commit()
    assert await _names(db_session, test_user, search="  hem  taken ") == ["Altered"]


BRAND_SPELLINGS = ("J. Crew", "J.Crew", "J Crew", "J-Crew", "JCrew")


@pytest.mark.parametrize("search", ["jcrew", "j crew", "j.crew", "j. crew"])
async def test_every_brand_spelling_is_found(db_session, test_user, search):
    for brand in BRAND_SPELLINGS:
        await _add(db_session, test_user, brand, "chinos", brand, ["tan"], [], {})
    await db_session.commit()
    assert await _names(db_session, test_user, search=search) == sorted(BRAND_SPELLINGS)


async def test_wear_count_sort_is_stable_across_filtered_pages(db_session, closet):
    service = ItemService(db_session)
    filters = ItemFilter(group="tops", sort_by="wear_count")
    paged = []
    for page in (1, 2, 3, 4):
        items, total = await service.get_list(closet.id, filters, page=page, page_size=1)
        assert total == 4
        paged += [item.id for item in items]
    assert paged == sorted(paged)
    assert len(set(paged)) == 4


# name: (type, colors, wear count, age in days, extra columns)
NOTED = {
    "Gray jeans": ("jeans", ["gray"], 40, 1, {"notes": "goes with olive tops"}),
    "Bare overshirt": ("overshirt", [], 30, 2, {"notes": "nice over olive"}),
    "Olive chinos": ("chinos", ["tan"], 0, 3, {}),
    "Cords": ("pants", ["olive"], 1, 4, {}),
}


@pytest_asyncio.fixture
async def noted(db_session, test_user):
    now = datetime.now(UTC)
    for name, (kind, colors, wears, age, extra) in NOTED.items():
        db_session.add(
            ClothingItem(
                user_id=test_user.id,
                name=name,
                type=kind,
                colors=colors or None,
                primary_color=colors[0] if colors else None,
                wear_count=wears,
                created_at=now - timedelta(days=age),
                image_path=f"{uuid4()}.jpg",
                status=ItemStatus.ready,
                **extra,
            )
        )
    await db_session.commit()
    return test_user


async def _ordered(db_session, user, page=1, page_size=100, **filters):
    items, total = await ItemService(db_session).get_list(
        user.id, ItemFilter(**filters), page=page, page_size=page_size
    )
    return [item.name for item in items], total


NAMED_FIRST = ["Olive chinos", "Cords", "Gray jeans", "Bare overshirt"]
CORDS_FIRST = ["Cords", "Olive chinos", "Bare overshirt", "Gray jeans"]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ({}, NAMED_FIRST),
        ({"sort_by": "name"}, NAMED_FIRST),
        ({"sort_by": "name", "sort_order": "asc"}, CORDS_FIRST),
        ({"sort_by": "created_at", "sort_order": "asc"}, CORDS_FIRST),
        ({"sort_by": "wear_count"}, ["Cords", "Olive chinos", "Gray jeans", "Bare overshirt"]),
        ({"sort_by": "wear_count", "sort_order": "asc"},
         ["Olive chinos", "Cords", "Bare overshirt", "Gray jeans"]),
        ({"sort_by": "group_wear"}, ["Cords", "Olive chinos", "Bare overshirt", "Gray jeans"]),
    ],
)  # fmt: skip
async def test_notes_only_matches_come_last(db_session, noted, sort, expected):
    assert await _ordered(db_session, noted, search="olive", **sort) == (expected, len(NOTED))


async def test_notes_last_holds_across_pages(db_session, noted):
    first, total = await _ordered(db_session, noted, search="olive", page_size=2)
    second, _ = await _ordered(db_session, noted, search="olive", page=2, page_size=2)
    assert total == len(NOTED)
    assert first + second == NAMED_FIRST


async def test_two_words_on_the_piece_come_before_the_text_in_notes(db_session, noted):
    await _add(db_session, noted, "Field", "jacket", None, ["olive"], [], {})
    await _add(
        db_session, noted, "Scarf", "scarf", None, ["gray"], [], {"notes": "my olive jacket"}
    )
    await db_session.commit()
    names, total = await _ordered(
        db_session, noted, search="olive jacket", sort_by="name", sort_order="desc"
    )
    assert (names, total) == (["Field", "Scarf"], 2)


async def test_no_search_words_keeps_the_chosen_order(db_session, noted):
    names, _ = await _ordered(db_session, noted, search="  ", sort_by="wear_count")
    assert names[:2] == ["Gray jeans", "Bare overshirt"]
