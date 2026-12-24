import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import arq
import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.models.outfit import TimeOfDay
from app.models.preference import UserPreference
from app.models.user import User
from app.services import preference_service, preview_learning_service
from app.services.ai_service import AIService
from app.services.preference_service import PreferenceService
from app.services.preview_learning_service import merge_notes, queue_note, start_due_merges
from app.services.recommendation_service import suggestion_context
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings
from app.workers.tagging import worker_job_timeout_seconds
from app.workers.worker import WorkerSettings, learn_preview_notes
from tests import test_outfit_preview as shared
from tests.test_recommendation_service import _weather

preview_setup = shared.preview_setup
provider = shared.provider
provider_gate = shared.provider_gate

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
def clock(monkeypatch):
    """The clock both learning modules read, which the test moves on."""
    now = SimpleNamespace(offset=0.0)
    stepped = SimpleNamespace(
        time=lambda: time.time() + now.offset, monotonic=lambda: time.monotonic() + now.offset
    )
    for module in (preference_service, preview_learning_service):
        monkeypatch.setattr(module, "time", stepped)
    return now


@pytest.fixture
def closet(client, auth_headers, test_user, session_maker, model, clock):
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
            sent_at = time.time() + clock.offset
            async with session_maker() as session:
                await queue_note(session, user_id or self.user_id, kind, text, sent_at)

        async def stored(self, value=None):
            async with session_maker() as session:
                if value is not None:
                    await session.execute(
                        update(UserPreference)
                        .where(UserPreference.user_id == self.user_id)
                        .values(preview_preferences=value)
                    )
                    await session.commit()
                return (
                    await session.execute(
                        select(UserPreference.preview_preferences, UserPreference.updated_at).where(
                            UserPreference.user_id == self.user_id
                        )
                    )
                ).one()

        async def start_due(self):
            """Whether the regular check starts a merge for this person."""
            redis = AsyncMock()
            await start_due_merges(session_maker, redis)
            return str(self.user_id) in [call.args[1] for call in redis.enqueue_job.call_args_list]

        async def merge(self, user_id=None):
            await merge_notes(session_maker, user_id or self.user_id)

        async def learn(self, *replies):
            model.replies.extend(replies)
            await self.note()
            await self.merge()
            return await self.read()

    return Closet()


async def test_a_note_adds_rewords_and_drops_lines(closet, model):
    await closet.save("Eyes wide", "Look  happy!", "Look away")
    learned = await closet.learn(
        plan(
            add=["Keep the soft light"],
            change=[{"line": 1, "text": "Eyes relaxed"}],
            drop=[3],
        )
    )
    assert learned["lines"] == ["Eyes relaxed", "Look  happy!", "Keep the soft light"]
    assert learned["learning"] == {"added": 1, "failed": False, "waiting": False}
    asked = model.calls[0]
    assert [line["text"] for line in asked["lines"]] == [
        "Eyes wide",
        "Look  happy!",
        "Look away",
    ]
    assert asked["note"] == "a note" and "a note" not in asked["system"]


async def test_a_note_about_every_shirt_sets_the_shirts_choice(closet):
    learned = await closet.learn(plan(shirts="untucked"))
    assert (learned["lines"], learned["tuck"]) == ([], "untucked")
    assert learned["learning"]["added"] == 0


async def test_the_model_is_told_to_leave_pose_to_its_setting(closet, model):
    await closet.save("Arms crossed", "Look happy")
    learned = await closet.learn(plan(drop=[1]))
    system = model.calls[0]["system"]
    assert "every future picture: expression, framing, or how clothes are worn" in system
    assert "Pose and stance, including what the arms, hands, legs and feet do" in system
    assert "Never add, reword or restore a line about them" in system
    assert "You may drop an old one when the note asks" in system
    assert learned["lines"] == ["Look happy"]


async def test_a_note_about_one_outfit_changes_nothing(closet):
    before = await closet.save("Eyes relaxed")
    after = await closet.learn(plan())
    assert after == before


async def test_a_deleted_line_returns_only_when_asked_for(closet, model):
    await closet.save("Eyes relaxed", "Look happy")
    await closet.save("Look happy")

    unasked = await closet.learn(plan(add=["eyes  relaxed."]))
    assert unasked["lines"] == ["Look happy"]
    assert unasked["learning"]["failed"] is True

    asked = await closet.learn(plan(restore=[1]))
    assert model.calls[-1]["removed"] == [{"line": 1, "text": "Eyes relaxed"}]
    assert asked["lines"] == ["Look happy", "Eyes relaxed"]
    assert asked["learning"] == {"added": 1, "failed": False, "waiting": False}


async def test_a_deleted_line_typed_again_is_no_longer_removed(closet, model):
    await closet.save("Eyes relaxed")
    await closet.save()
    await closet.save("Eyes relaxed")
    await closet.learn(plan())
    assert model.calls[0]["removed"] == []


@pytest.mark.parametrize(
    ("second_look", "expected"),
    [
        (plan(add=["Look happy"]), ["My own words", "Look happy"]),
        (plan(change=[{"line": 1, "text": "Not my words"}]), ["My own words"]),
        (
            plan(
                add=["Look happy", "eyes relaxed!"],
                change=[{"line": 1, "text": "Not my words"}],
                drop=[1],
                restore=[1],
                shirts="tucked",
            ),
            ["My own words", "Look happy"],
        ),
        (plan(add=["Eyes relaxed"]), ["My own words"]),
    ],
)
async def test_an_edit_during_a_merge_survives(closet, model, second_look, expected):
    await closet.save("Eyes relaxed")
    entered, release = model.block(plan(change=[{"line": 1, "text": "Look serious"}]))
    model.replies.append(second_look)
    await closet.note()
    merging = asyncio.create_task(closet.merge())
    await entered.wait()
    # The save returns while the model is still thinking, so no lock is held.
    await closet.save("My own words")
    release.set()
    await merging
    after = await closet.read()
    assert (after["lines"], after["tuck"]) == (expected, "outfit")
    assert after["learning"]["failed"] is False


async def test_two_merges_finishing_in_reverse_order_keep_both_notes(closet, model):
    entered, release = model.block(plan(add=["Eyes relaxed"]))
    model.replies += [plan(add=["Eyes relaxed"]), plan(add=["Look happy"])]
    await closet.note("first")
    slow = asyncio.create_task(closet.merge())
    await entered.wait()
    await closet.note("second")
    await closet.merge()
    release.set()
    await slow
    assert (await closet.read())["lines"] == ["Eyes relaxed", "Look happy"]
    assert [call["note"] for call in model.calls] == ["first", "first", "second"]


async def test_a_note_another_merge_finished_is_not_used_again(closet, model):
    entered, release = model.block(plan(add=["Eyes relaxed"]))
    model.replies.append(plan())
    await closet.note()
    slow = asyncio.create_task(closet.merge())
    await entered.wait()
    await closet.merge()
    release.set()
    await slow
    assert (await closet.read())["lines"] == []


async def test_a_failed_note_is_retried_later_and_added_once(closet, model, clock):
    model.replies.append(RuntimeError("provider down"))
    await closet.note("first")
    await closet.merge()
    failed = await closet.read()
    assert failed["lines"] == []
    assert failed["learning"] == {"added": None, "failed": True, "waiting": False}
    assert await closet.start_due() is False

    clock.offset += preview_learning_service.RETRY_SECONDS
    assert await closet.start_due() is True
    model.replies += [plan(add=["Eyes relaxed"])]
    await closet.merge()
    after = await closet.read()
    assert after["lines"] == ["Eyes relaxed"]
    assert after["learning"] == {"added": 1, "failed": False, "waiting": False}
    assert await closet.start_due() is False


async def test_a_note_that_keeps_failing_is_given_up(closet, model, clock):
    await closet.note("poison")
    for _ in range(3):
        assert await closet.start_due() is True
        model.replies.append("nonsense")
        await closet.merge()
        clock.offset += preview_learning_service.RETRY_SECONDS
    assert await closet.start_due() is False
    await closet.merge()
    assert len(model.calls) == 3


@pytest.mark.parametrize(
    ("replies", "status"),
    [
        ([plan(add=["One", "Two"]), plan()], (None, False)),
        ([plan(add=["One", "Two"]), "nonsense"], (None, True)),
        ([plan(add=["One", "Two"]), plan(drop=[1])], (0, False)),
        (["nonsense", plan(add=["One"])], (1, False)),
    ],
)
async def test_the_status_is_about_the_last_note(closet, replies, status):
    await closet.learn(replies[0])
    learning = (await closet.learn(replies[1]))["learning"]
    assert (learning["added"], learning["failed"]) == status


async def test_an_older_note_failing_again_does_not_hide_a_newer_success(closet, model, clock):
    model.replies += ["nonsense", plan(add=["One"]), "nonsense"]
    await closet.note("older")
    await closet.note("newer")
    await closet.merge()
    clock.offset += preview_learning_service.RETRY_SECONDS
    await closet.merge()
    assert [call["note"] for call in model.calls] == ["older", "newer", "older"]
    learning = (await closet.read())["learning"]
    assert learning == {"added": 1, "failed": False, "waiting": False}


@pytest.mark.parametrize("saved_between", [False, True])
@pytest.mark.parametrize(
    ("newer", "older", "expected"),
    [
        (plan(shirts="untucked"), plan(shirts="tucked"), (["Eyes relaxed"], "untucked")),
        (
            plan(change=[{"line": 1, "text": "Look serious"}]),
            plan(change=[{"line": 1, "text": "Eyes relaxed"}]),
            (["Look serious"], "outfit"),
        ),
        (
            plan(change=[{"line": 1, "text": "Look serious"}]),
            plan(add=["Eyes relaxed", "Look happy"]),
            (["Look serious", "Look happy"], "outfit"),
        ),
        (plan(drop=[1]), plan(add=["eyes relaxed.", "Look happy"]), (["Look happy"], "outfit")),
    ],
    ids=["shirts", "reworded", "old wording added", "dropped"],
)
async def test_an_older_note_tried_again_does_not_reverse_a_newer_one(
    closet, model, clock, newer, older, expected, saved_between
):
    await closet.save("Eyes relaxed")
    model.replies += [RuntimeError("provider down"), newer, older]
    await closet.note("older")
    await closet.note("newer")
    await closet.merge()
    if saved_between:
        await closet.save(*(await closet.read())["lines"])
    clock.offset += preview_learning_service.RETRY_SECONDS
    await closet.merge()
    assert [call["note"] for call in model.calls] == ["older", "newer", "older"]
    after = await closet.read()
    assert (after["lines"], after["tuck"]) == expected


async def test_a_newer_note_can_return_to_an_old_wording(closet):
    await closet.save("Eyes relaxed")
    await closet.learn(plan(change=[{"line": 1, "text": "Look serious"}]))
    after = await closet.learn(plan(change=[{"line": 1, "text": "Eyes relaxed"}]))
    assert (after["lines"], after["learning"]["failed"]) == (["Eyes relaxed"], False)


async def test_a_job_starts_no_note_it_has_no_time_for(closet, model, clock):
    async def slow(*_args, **_options):
        clock.offset += preview_learning_service.RUN_SECONDS + 1
        return plan()

    model.answer = slow
    await closet.note("first")
    await closet.note("second")
    await closet.merge()
    pending = (await closet.stored()).preview_preferences["learning"]["pending"]
    assert [entry["note"] for entry in pending] == ["second"]
    assert await closet.start_due() is True


def test_a_second_endpoint_gets_its_turn_within_the_job():
    settings = get_settings()
    first_endpoint = settings.ai_timeout * settings.ai_max_retries
    allowed = preview_learning_service.note_timeout_seconds()
    assert allowed >= first_endpoint + settings.ai_timeout
    assert allowed + preview_learning_service.RUN_SECONDS < worker_job_timeout_seconds()


async def test_learning_and_the_list_leave_suggestions_cached(
    closet, client, auth_headers, session_maker
):
    await closet.save("Eyes relaxed")

    async def context():
        async with session_maker() as session:
            preferences = await PreferenceService(session).get_preferences(closet.user_id)
            weather = _weather()
            return suggestion_context(weather, TimeOfDay.morning, preferences, None)

    before = await context()
    await closet.learn(plan())
    await closet.learn(plan(add=["Look happy"]))
    await closet.save("Look happy")
    assert await context() == before
    await client.patch(URL, headers=auth_headers, json={"variety_level": "high"})
    assert await context() != before


async def test_a_stored_version_alone_is_an_empty_list(closet, client, auth_headers):
    await closet.read()
    await closet.stored({"rev": "old"})
    learned = await closet.learn(plan(add=["Look happy"]))
    assert (learned["lines"], learned["tuck"]) == (["Look happy"], "outfit")
    rev = {"rev": learned["rev"]}
    response = await client.patch(URL, headers=auth_headers, json={"preview_preferences": rev})
    assert response.status_code == 200
    assert (await closet.read())["lines"] == []


@pytest.mark.parametrize(
    "broken",
    [
        "",
        "Sure, I updated the list.",
        "{}",
        plan(add=["Look happy"])[:-12],
        plan(add=[7]),
        plan(add=["   "]),
        plan(add=["Look happy\nLook serious"]),
        plan(add=["Stand\x00tall"]),
        plan(add=["Stand\ud800tall"]),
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
    before = await closet.save("Eyes relaxed")
    after = await closet.learn(broken)
    assert {**after, "learning": None} == {**before, "learning": None}
    assert after["learning"]["failed"] is True


async def test_a_fenced_answer_is_read(closet):
    learned = await closet.learn(f"```json\n{plan(add=['Look happy'])}\n```")
    assert learned["lines"] == ["Look happy"]


async def test_a_reset_during_a_merge_stays_empty(closet, model, client, auth_headers):
    await closet.save("Eyes relaxed")
    entered, release = model.block(plan(add=["Look happy"]))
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
    learned = await closet.learn(plan(add=["Look happy"]))
    assert learned["learning"]["added"] == 1
    assert (await closet.save("Look happy"))["learning"]["added"] is None


async def test_a_note_changes_only_its_own_list(closet, session_maker, model):
    await closet.save("Eyes relaxed")
    async with session_maker() as session:
        other = User(id=uuid4(), email=f"{uuid4()}@test.invalid", display_name="Other")
        session.add(other)
        await session.commit()
        try:
            model.replies.append(plan(add=["Look happy"]))
            await closet.note(user_id=other.id)
            await closet.merge()
            assert model.calls == []
            await closet.merge(other.id)
            theirs = await PreferenceService(session).preview_preferences(other.id)
            assert theirs["lines"] == ["Look happy"]
            assert (await closet.read())["lines"] == ["Eyes relaxed"]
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
    for note in ("Eyes relaxed", " Eyes relaxed ", "  "):
        preview = await redraw(client, auth_headers, url, note)
    for note in ("Great light", "Great light", ""):
        await comment(client, auth_headers, url, preview, note)
    assert model.calls == []
    assert "learn_preview_notes" in [arq.func(job).name for job in WorkerSettings.functions]
    assert [(call.args, call.kwargs) for call in preview_note_queue.enqueue_job.call_args_list] == [
        (
            ("learn_preview_notes", str(preview_setup["user"])),
            {"_job_id": f"preview-notes:{preview_setup['user']}", "_queue_name": TAGGING_QUEUE},
        )
    ] * 2

    model.replies += [plan(add=["Eyes relaxed"]), plan(add=["Keep the light"])]
    await learn_preview_notes({"db_session_factory": session_maker}, str(preview_setup["user"]))
    assert [(call["note_kind"], call["note"]) for call in model.calls] == [
        ("redraw", "Eyes relaxed"),
        ("comment", "Great light"),
    ]
    assert (await closet.read())["lines"] == ["Eyes relaxed", "Keep the light"]
    assert (await client.get(url, headers=auth_headers)).json()["stale_reasons"] == ["preferences"]


async def test_a_merge_that_changes_nothing_keeps_pictures_current(
    client, auth_headers, preview_setup, provider, closet
):
    await shared.upload(client, auth_headers)
    await closet.save("Eyes relaxed")
    await client.post(preview_setup["url"], headers=auth_headers)
    await closet.learn(plan())
    saved = await client.get(preview_setup["url"], headers=auth_headers)
    assert saved.json()["stale"] is False


async def test_notes_save_when_the_queue_is_down(
    client, auth_headers, preview_setup, provider, model, preview_note_queue, closet
):
    preview_note_queue.enqueue_job.side_effect = ConnectionError("redis down")
    await shared.upload(client, auth_headers)
    preview = await redraw(client, auth_headers, preview_setup["url"], "Eyes relaxed")
    saved = await comment(client, auth_headers, preview_setup["url"], preview, "Great light")
    assert saved["comment"] == "Great light"
    model.replies += [plan(add=["Eyes relaxed"]), plan()]
    await closet.merge()
    assert (await closet.read())["lines"] == ["Eyes relaxed"]


async def test_internal_ai_off_learns_nothing(
    client, auth_headers, preview_setup, provider, model, preview_note_queue, closet, monkeypatch
):
    await shared.upload(client, auth_headers)
    await closet.note()
    monkeypatch.setattr(get_settings(), "ai_internal_enabled", False)
    preview_note_queue.enqueue_job.reset_mock()
    preview = await redraw(client, auth_headers, preview_setup["url"], "Eyes relaxed")
    await comment(client, auth_headers, preview_setup["url"], preview, "Great light")
    await closet.merge()
    assert not preview_note_queue.enqueue_job.called and model.calls == []
    assert (await closet.read())["lines"] == []


@pytest.mark.parametrize("change", ["edit", "reset"])
async def test_a_change_made_while_drawing_is_newer_than_the_note(
    change, client, auth_headers, preview_setup, provider_gate, model, closet
):
    entered, release = provider_gate
    await shared.upload(client, auth_headers)
    await closet.save("Eyes relaxed")
    drawing = asyncio.create_task(redraw(client, auth_headers, preview_setup["url"], "Look away"))
    await entered.wait()
    if change == "edit":
        await closet.save("My own words")
    else:
        assert (await client.post(URL + "/reset", headers=auth_headers)).status_code == 200
    release.set()
    await drawing
    model.replies.append(plan(add=["Look away"], shirts="tucked"))
    await closet.merge()
    after = await closet.read()
    expected = ["My own words", "Look away"] if change == "edit" else []
    assert (after["lines"], after["tuck"]) == (expected, "outfit")


async def test_an_unreachable_queue_is_tried_once_and_the_note_starts_later(
    closet, monkeypatch, caplog
):
    pings = []

    async def refuse(_redis, *_args, **_options):
        pings.append(1)
        raise ConnectionError("redis down")

    settings = get_redis_settings()
    settings.conn_retry_delay = 0
    monkeypatch.setattr(preview_learning_service, "get_redis_settings", lambda: settings)
    monkeypatch.setattr(preview_learning_service, "create_pool", arq.create_pool)
    monkeypatch.setattr(arq.ArqRedis, "ping", refuse)
    await closet.note()
    assert len(pings) == 1
    assert (await closet.read())["learning"]["waiting"] is True
    assert await closet.start_due() is True


async def test_a_queue_that_never_answers_does_not_hold_the_note(closet, monkeypatch):
    async def hang(*_args, **_options):
        await asyncio.Event().wait()

    monkeypatch.setattr(preview_learning_service, "create_pool", hang)
    monkeypatch.setattr(preview_learning_service, "ENQUEUE_SECONDS", 0.01)
    await closet.note()
    assert await closet.start_due() is True


async def test_one_person_has_one_merge_at_a_time(closet, model, monkeypatch, session_maker):
    queue = f"test:preview-notes:{uuid4()}"
    monkeypatch.setattr(preview_learning_service, "TAGGING_QUEUE", queue)
    monkeypatch.setattr(preview_learning_service, "create_pool", arq.create_pool)
    learn = next(job for job in WorkerSettings.functions if arq.func(job).name.startswith("learn"))
    redis = await arq.create_pool(get_redis_settings())
    worker = arq.Worker(
        functions=[learn],
        redis_pool=redis,
        queue_name=queue,
        burst=True,
        max_jobs=5,
        poll_delay=0.01,
        handle_signals=False,
        ctx={"db_session_factory": session_maker},
    )
    try:
        entered, release = model.block(plan(add=["One"]))
        model.replies.append(plan(add=["Two"]))
        await closet.note("first")
        running = asyncio.create_task(worker.main())
        await entered.wait()
        # Queued while the merge for the first note is running.
        await closet.note("second")
        await preview_learning_service._start_merge(redis, closet.user_id)
        assert await redis.zcard(queue) == 1
        release.set()
        await running
        assert [call["note"] for call in model.calls] == ["first", "second"]
        assert (await closet.read())["lines"] == ["One", "Two"]
        # The finished job does not block the next one.
        await closet.note("third")
        assert await redis.zcard(queue) == 1
    finally:
        await redis.delete(
            queue, f"{queue}:health-check", f"arq:job:preview-notes:{closet.user_id}"
        )
        await redis.aclose()
