import asyncio
import json
from uuid import uuid4

import pytest

from app.config import get_settings
from app.models.user import User
from app.services import preview_learning_service
from app.services.ai_service import AIService
from app.services.preference_service import PreferenceService
from app.services.preview_learning_service import merge_notes, queue_note
from app.workers.queues import TAGGING_QUEUE
from app.workers.worker import WorkerSettings, learn_preview_notes
from tests import test_outfit_preview as shared

preview_setup = shared.preview_setup
provider = shared.provider

URL = "/api/v1/users/me/preferences"


def plan(**changes) -> str:
    return json.dumps(
        {"add": [], "change": [], "drop": [], "restore": [], "shirts": None, **changes}
    )


class Model:
    """Answers each call with the next reply; an Event pair blocks one until released."""

    def __init__(self):
        self.replies, self.calls = [], []

    async def answer(self, prompt, system_prompt=None, **_options):
        self.calls.append({**json.loads(prompt), "system": system_prompt})
        reply = self.replies.pop(0)
        if isinstance(reply, tuple):
            entered, release, reply = reply
            entered.set()
            await release.wait()
        if isinstance(reply, Exception):
            raise reply
        return reply

    def block(self, reply):
        entered, release = asyncio.Event(), asyncio.Event()
        self.replies.append((entered, release, reply))
        return entered, release


@pytest.fixture
def model(monkeypatch):
    fake = Model()
    monkeypatch.setattr(
        AIService, "generate_text", lambda _service, *args, **options: fake.answer(*args, **options)
    )
    return fake


@pytest.fixture
def closet(client, auth_headers, test_user, session_maker, model):
    class Closet:
        user_id = test_user.id

        async def read(self):
            return (await client.get(URL, headers=auth_headers)).json()["preview_preferences"]

        async def save(self, *lines, tuck=None):
            current = await self.read()
            value = {**current, "lines": list(lines), "tuck": tuck or current["tuck"]}
            response = await client.patch(
                URL, headers=auth_headers, json={"preview_preferences": value}
            )
            assert response.status_code == 200, response.text
            return response.json()["preview_preferences"]

        async def note(self, text="a note", kind="redraw", user_id=None):
            async with session_maker() as session:
                await queue_note(session, user_id or self.user_id, kind, text)

        async def merge(self, user_id=None):
            await merge_notes(session_maker, user_id or self.user_id)

        async def learn(self, *replies):
            model.replies.extend(replies)
            await self.note()
            await self.merge()
            return await self.read()

    return Closet()


async def test_a_note_adds_rewords_and_drops_lines(closet, model):
    await closet.save("Hands in pockets", "Stand  tall!", "Look away")
    learned = await closet.learn(
        plan(
            add=["Keep the soft light"],
            change=[{"line": 1, "text": "Arms relaxed"}],
            drop=[3],
        )
    )
    assert learned["lines"] == ["Arms relaxed", "Stand  tall!", "Keep the soft light"]
    assert learned["learning"] == {"added": 1, "failed": False, "waiting": False}
    asked = model.calls[0]
    assert [line["text"] for line in asked["lines"]] == [
        "Hands in pockets",
        "Stand  tall!",
        "Look away",
    ]
    assert asked["note"] == "a note" and "a note" not in asked["system"]


async def test_a_note_about_every_shirt_sets_the_shirts_choice(closet):
    learned = await closet.learn(plan(shirts="untucked"))
    assert (learned["lines"], learned["tuck"]) == ([], "untucked")
    assert learned["learning"]["added"] == 0


async def test_a_note_about_one_outfit_changes_nothing(closet):
    before = await closet.save("Arms relaxed")
    after = await closet.learn(plan())
    assert after == before


async def test_a_deleted_line_returns_only_when_asked_for(closet, model):
    await closet.save("Arms relaxed", "Stand tall")
    await closet.save("Stand tall")

    unasked = await closet.learn(plan(add=["arms  relaxed."]))
    assert unasked["lines"] == ["Stand tall"]
    assert unasked["learning"]["failed"] is True

    model.replies.append(plan())
    asked = await closet.learn(plan(restore=[1]))
    assert model.calls[-1]["removed"] == [{"line": 1, "text": "Arms relaxed"}]
    assert asked["lines"] == ["Stand tall", "Arms relaxed"]
    assert asked["learning"] == {"added": 1, "failed": False, "waiting": False}


async def test_a_deleted_line_typed_again_is_no_longer_removed(closet, model):
    await closet.save("Arms relaxed")
    await closet.save()
    await closet.save("Arms relaxed")
    await closet.learn(plan())
    assert model.calls[0]["removed"] == []


@pytest.mark.parametrize(
    ("second_look", "expected"),
    [
        (plan(add=["Stand tall"]), ["My own words", "Stand tall"]),
        (plan(change=[{"line": 1, "text": "Not my words"}]), ["My own words"]),
        (plan(add=["Arms relaxed"]), ["My own words"]),
    ],
)
async def test_an_edit_during_a_merge_survives(closet, model, second_look, expected):
    await closet.save("Arms relaxed")
    entered, release = model.block(plan(change=[{"line": 1, "text": "Arms crossed"}]))
    model.replies.append(second_look)
    await closet.note()
    merging = asyncio.create_task(closet.merge())
    await entered.wait()
    # The save returns while the model is still thinking, so no lock is held.
    await closet.save("My own words")
    release.set()
    await merging
    after = await closet.read()
    assert after["lines"] == expected
    assert after["learning"]["failed"] is False


async def test_two_merges_finishing_in_reverse_order_keep_both_notes(closet, model):
    entered, release = model.block(plan(add=["Arms relaxed"]))
    model.replies += [plan(add=["Arms relaxed"]), plan(add=["Stand tall"])]
    await closet.note("first")
    slow = asyncio.create_task(closet.merge())
    await entered.wait()
    await closet.note("second")
    await closet.merge()
    release.set()
    await slow
    assert (await closet.read())["lines"] == ["Arms relaxed", "Stand tall"]
    assert [call["note"] for call in model.calls] == ["first", "first", "second"]


async def test_a_note_another_merge_finished_is_not_used_again(closet, model):
    entered, release = model.block(plan(add=["Arms relaxed"]))
    model.replies.append(plan())
    await closet.note()
    slow = asyncio.create_task(closet.merge())
    await entered.wait()
    await closet.merge()
    release.set()
    await slow
    assert (await closet.read())["lines"] == []


async def test_a_failed_note_is_retried_with_the_next_and_added_once(closet, model):
    model.replies.append(RuntimeError("provider down"))
    await closet.note("first")
    await closet.merge()
    failed = await closet.read()
    assert failed["lines"] == []
    assert failed["learning"] == {"added": None, "failed": True, "waiting": False}

    model.replies += [plan(add=["Arms relaxed"]), plan(add=["Stand tall", "arms relaxed"])]
    await closet.note("second")
    await closet.merge()
    after = await closet.read()
    assert after["lines"] == ["Arms relaxed", "Stand tall"]
    assert after["learning"] == {"added": 1, "failed": False, "waiting": False}
    assert [call["note"] for call in model.calls] == ["first", "first", "second"]


async def test_a_note_that_keeps_failing_is_given_up(closet, model):
    model.replies.append("nonsense")
    await closet.note("poison")
    await closet.merge()
    for replies in (["nonsense", plan()], ["nonsense", plan()], [plan()]):
        model.replies = replies
        await closet.note("fine")
        await closet.merge()
    assert [call["note"] for call in model.calls].count("poison") == 3


@pytest.mark.parametrize(
    "broken",
    [
        "",
        "Sure, I updated the list.",
        "{}",
        plan(add=["Stand tall"])[:-12],
        plan(add=[7]),
        plan(add=["   "]),
        plan(add=["Stand tall\nArms crossed"]),
        plan(add=["x" * 121]),
        plan(add=[f"Line {number}" for number in range(10)]),
        plan(drop=[2]),
        plan(drop=[1], change=[{"line": 1, "text": "Both"}]),
        plan(restore=[1]),
        plan(shirts="burned"),
        plan(standing_rules=["No ties"]),
    ],
)
async def test_a_broken_answer_leaves_the_list(closet, broken):
    before = await closet.save("Arms relaxed")
    after = await closet.learn(broken)
    assert {**after, "learning": None} == {**before, "learning": None}
    assert after["learning"]["failed"] is True


async def test_a_fenced_answer_is_read(closet):
    learned = await closet.learn(f"```json\n{plan(add=['Stand tall'])}\n```")
    assert learned["lines"] == ["Stand tall"]


async def test_a_reset_during_a_merge_stays_empty(closet, model, client, auth_headers):
    await closet.save("Arms relaxed")
    entered, release = model.block(plan(add=["Stand tall"]))
    await closet.note()
    merging = asyncio.create_task(closet.merge())
    await entered.wait()
    assert (await client.post(URL + "/reset", headers=auth_headers)).status_code == 200
    release.set()
    await merging
    after = await closet.read()
    assert after["lines"] == []
    assert after["learning"] == {"added": None, "failed": False, "waiting": False}


async def test_saving_the_list_clears_the_notice(closet):
    learned = await closet.learn(plan(add=["Stand tall"]))
    assert learned["learning"]["added"] == 1
    assert (await closet.save("Stand tall"))["learning"]["added"] is None


async def test_a_note_changes_only_its_own_list(closet, session_maker, model):
    await closet.save("Arms relaxed")
    async with session_maker() as session:
        other = User(id=uuid4(), email=f"{uuid4()}@test.invalid", display_name="Other")
        session.add(other)
        await session.commit()
        try:
            model.replies.append(plan(add=["Stand tall"]))
            await closet.note(user_id=other.id)
            await closet.merge()
            assert model.calls == []
            await closet.merge(other.id)
            theirs = await PreferenceService(session).preview_preferences(other.id)
            assert theirs["lines"] == ["Stand tall"]
            assert (await closet.read())["lines"] == ["Arms relaxed"]
        finally:
            await session.delete(other)
            await session.commit()


async def test_waiting_shows_until_overdue(closet, monkeypatch):
    await closet.note()
    assert (await closet.read())["learning"] == {"added": None, "failed": False, "waiting": True}
    monkeypatch.setattr(preview_learning_service, "OVERDUE_SECONDS", -1)
    assert (await closet.read())["learning"] == {"added": None, "failed": True, "waiting": False}


async def comment(client, auth_headers, url, preview, note):
    response = await client.post(
        url + "/feedback",
        headers=auth_headers,
        json={"kind": "comment", "note": note, "preview_created_at": preview["created_at"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def redraw(client, auth_headers, url, note):
    response = await client.post(
        url + "?regenerate=true", headers=auth_headers, json={"note": note}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_changed_notes_reach_the_worker_and_the_list(
    client, auth_headers, preview_setup, provider, model, preview_note_queue, closet, session_maker
):
    url = preview_setup["url"]
    await shared.upload(client, auth_headers)
    for note in ("Arms relaxed", " Arms relaxed ", "  "):
        preview = await redraw(client, auth_headers, url, note)
    for note in ("Great light", "Great light", ""):
        await comment(client, auth_headers, url, preview, note)
    assert model.calls == []
    assert learn_preview_notes in WorkerSettings.functions
    assert [(call.args, call.kwargs) for call in preview_note_queue.enqueue_job.call_args_list] == [
        (("learn_preview_notes", str(preview_setup["user"])), {"_queue_name": TAGGING_QUEUE})
    ] * 2

    model.replies += [plan(add=["Arms relaxed"]), plan(add=["Keep the light"])]
    await learn_preview_notes({"db_session_factory": session_maker}, str(preview_setup["user"]))
    assert [(call["note_kind"], call["note"]) for call in model.calls] == [
        ("redraw", "Arms relaxed"),
        ("comment", "Great light"),
    ]
    assert (await closet.read())["lines"] == ["Arms relaxed", "Keep the light"]
    assert (await client.get(url, headers=auth_headers)).json()["stale_reasons"] == ["preferences"]


async def test_a_merge_that_changes_nothing_keeps_pictures_current(
    client, auth_headers, preview_setup, provider, closet
):
    await shared.upload(client, auth_headers)
    await closet.save("Arms relaxed")
    await client.post(preview_setup["url"], headers=auth_headers)
    await closet.learn(plan())
    saved = await client.get(preview_setup["url"], headers=auth_headers)
    assert saved.json()["stale"] is False


async def test_notes_save_when_the_queue_is_down(
    client, auth_headers, preview_setup, provider, model, preview_note_queue, closet
):
    preview_note_queue.enqueue_job.side_effect = ConnectionError("redis down")
    await shared.upload(client, auth_headers)
    preview = await redraw(client, auth_headers, preview_setup["url"], "Arms relaxed")
    saved = await comment(client, auth_headers, preview_setup["url"], preview, "Great light")
    assert saved["comment"] == "Great light"
    model.replies += [plan(add=["Arms relaxed"]), plan()]
    await closet.merge()
    assert (await closet.read())["lines"] == ["Arms relaxed"]


async def test_internal_ai_off_learns_nothing(
    client, auth_headers, preview_setup, provider, model, preview_note_queue, closet, monkeypatch
):
    await shared.upload(client, auth_headers)
    await closet.note()
    monkeypatch.setattr(get_settings(), "ai_internal_enabled", False)
    preview_note_queue.enqueue_job.reset_mock()
    preview = await redraw(client, auth_headers, preview_setup["url"], "Arms relaxed")
    await comment(client, auth_headers, preview_setup["url"], preview, "Great light")
    await closet.merge()
    assert not preview_note_queue.enqueue_job.called and model.calls == []
    assert (await closet.read())["lines"] == []
