import asyncio
import json
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete

from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.user import User
from app.services import outfit_name_service
from app.services.outfit_name_service import clean_name

URL = "/api/v1/outfits/suggest-name"


def answer(content: str, status_code: int = 200) -> httpx.Response:
    return httpx.Response(
        status_code,
        json={"model": "fake", "choices": [{"message": {"content": content}}]},
        request=httpx.Request("POST", "http://fake"),
    )


@pytest.fixture
def provider():
    """Stands in for the AI server; the test client's own requests go through."""
    real_post = httpx.AsyncClient.post
    calls: list[dict] = []
    replies: list = []

    async def post(client, url, *args, **kwargs):
        if "/chat/completions" not in str(url):
            return await real_post(client, url, *args, **kwargs)
        calls.append(kwargs.get("json") or json.loads(kwargs["content"]))
        reply = replies[0] if replies else answer("Rust city layers")
        if isinstance(reply, asyncio.Event):
            await reply.wait()
        return reply

    with patch.object(httpx.AsyncClient, "post", post):
        yield calls, replies


async def piece(db_session, user_id, **fields) -> ClothingItem:
    item = ClothingItem(
        user_id=user_id,
        image_path="x.jpg",
        type="pants",
        status=ItemStatus.ready,
        **fields,
    )
    db_session.add(item)
    await db_session.commit()
    return item


async def ask(client, auth_headers, *items):
    response = await client.post(
        URL, json={"items": [str(item.id) for item in items]}, headers=auth_headers
    )
    return response.status_code, response.json()


PLAIN = (200, {"name": None, "source": "plain"})


async def test_answers_the_cleaned_ai_name(client, auth_headers, db_session, test_user, provider):
    calls, replies = provider
    replies.append(answer('"Rust city layers."'))
    item = await piece(db_session, test_user.id)

    assert await ask(client, auth_headers, item) == (
        200,
        {"name": "Rust city layers", "source": "ai"},
    )
    assert calls[0]["reasoning_effort"] == "low"
    assert calls[0]["max_tokens"] == outfit_name_service.NAME_MAX_TOKENS


async def test_prompt_holds_only_tags(client, auth_headers, db_session, test_user, provider):
    calls, _ = provider
    test_user.locale = "de"
    item = await piece(
        db_session,
        test_user.id,
        subtype="chinos",
        primary_color="navy",
        colors=["navy", "white"],
        pattern="solid",
        material="cotton",
        name="SECRET-NAME",
        brand="SECRET-BRAND",
        notes="SECRET-NOTES",
        ai_description="SECRET-DESCRIPTION",
    )

    await ask(client, auth_headers, item)

    system, user = calls[0]["messages"]
    assert "German" in system["content"]
    assert json.loads(user["content"]) == [
        {
            "type": "pants",
            "subtype": "chinos",
            "colors": ["navy", "white"],
            "pattern": "solid",
            "material": "cotton",
        }
    ]
    body = json.dumps(calls[0])
    assert "SECRET" not in body and "x.jpg" not in body


async def test_other_and_archived_pieces_are_left_out(
    client, auth_headers, db_session, test_user, provider
):
    calls, _ = provider
    other = User(
        id=uuid4(),
        external_id=str(uuid4()),
        email=f"{uuid4()}@example.com",
        display_name="Other",
    )
    db_session.add(other)
    await db_session.commit()
    other_id = other.id
    try:
        theirs = await piece(db_session, other.id, material="silk")
        archived = await piece(db_session, test_user.id, material="wool", is_archived=True)
        mine = await piece(db_session, test_user.id, material="denim")

        assert (await ask(client, auth_headers, theirs, archived))[0] == 404
        assert not calls
        await ask(client, auth_headers, theirs, archived, mine)
        assert json.loads(calls[0]["messages"][1]["content"]) == [
            {"type": "pants", "material": "denim"}
        ]
    finally:
        await db_session.execute(delete(User).where(User.id == other_id))
        await db_session.commit()


async def test_plain_with_ai_off(
    client, auth_headers, db_session, test_user, provider, monkeypatch
):
    calls, _ = provider
    monkeypatch.setattr(get_settings(), "ai_text_enabled", False)
    item = await piece(db_session, test_user.id)

    assert await ask(client, auth_headers, item) == PLAIN
    assert not calls


@pytest.mark.parametrize("reply", [answer("boom", 500), answer(""), answer("One\nTwo")])
async def test_plain_on_an_error_or_odd_answer(
    client, auth_headers, db_session, test_user, provider, reply
):
    provider[1].append(reply)
    item = await piece(db_session, test_user.id)

    assert await ask(client, auth_headers, item) == PLAIN


async def test_plain_when_the_answer_does_not_come(
    client, auth_headers, db_session, test_user, provider, monkeypatch
):
    monkeypatch.setattr(outfit_name_service, "NAME_TIMEOUT_SECONDS", 0.05)
    provider[1].append(asyncio.Event())
    item = await piece(db_session, test_user.id)

    assert await ask(client, auth_headers, item) == PLAIN


async def test_plain_over_the_limit(client, auth_headers, db_session, test_user, provider):
    calls, _ = provider
    item = await piece(db_session, test_user.id)
    for _attempt in range(20):
        await ask(client, auth_headers, item)

    assert await ask(client, auth_headers, item) == PLAIN
    assert len(calls) == 20


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("«Navy weekend».", "Navy weekend"),
        ("「週末の装い」。", "週末の装い"),
        ("x" * 60, "x" * 60),
        ("x" * 61, None),
        ('""', None),
        (None, None),
    ],
)
def test_clean_name(raw, cleaned):
    assert clean_name(raw) == cleaned
