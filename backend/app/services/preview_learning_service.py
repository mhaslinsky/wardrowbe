"""Merges notes about AI pictures into the person's preview preferences.

The state lives beside the list, under "learning" in `preview_preferences`:
pending notes, lines the person removed, lines a note dropped or reworded ("replaced"),
when the list last changed ("edited_at", a note counting from when it was sent), and
the last result.
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Literal
from uuid import UUID, uuid4

from arq import ArqRedis, create_pool
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.preference import UserPreference
from app.schemas.preference import (
    PREVIEW_LINE_LENGTH,
    PREVIEW_LINES_MAX,
    PreviewPreferences,
)
from app.services.ai_service import AIService
from app.services.ai_telemetry_service import CallContext
from app.services.preference_service import (
    REMOVED_LINES_KEPT,
    PreferenceService,
    line_key,
    with_preview_defaults,
)
from app.utils.prompts import load_prompt
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)

# One job starts no further note after this; the next minute's check picks up the rest.
RUN_SECONDS = 60
ENQUEUE_SECONDS = 2.0
RETRY_SECONDS = 900
MAX_TRIES = 3
MAX_PENDING = 10
# Settings reports a note that is still untried after this.
OVERDUE_SECONDS = 600


class LineChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    line: int
    text: str


class NotePlan(BaseModel):
    """What the model wants done to the list. Every key is required, so `{}` is a broken answer."""

    model_config = ConfigDict(extra="forbid", strict=True)

    add: list[str]
    change: list[LineChange]
    drop: list[int]
    restore: list[int]
    shirts: Literal["tucked", "untucked"] | None


def parse_plan(answer: str) -> NotePlan:
    text = answer.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.partition("\n")[2].rsplit("```", 1)[0]
    return NotePlan.model_validate_json(text)


def apply_plan(stored: dict, plan: NotePlan, changed_since: bool) -> tuple[dict, int] | None:
    """The new stored value and how many lines it adds, or None when nothing changes.

    Raises ValueError for an unusable plan.
    """
    lines, learning = stored["lines"], stored.get("learning", {})
    removed = learning.get("removed", [])
    removed_keys = {line_key(line) for line in removed}
    # An edit or a newer note changed the list after this note was sent, so it may only add.
    if changed_since:
        gone = removed_keys | {line_key(line) for line in learning.get("replaced", [])}
        additions = [line for line in plan.add if line_key(line) not in gone]
        plan = NotePlan(add=additions, change=[], drop=[], restore=[], shirts=None)
    wording = {change.line: change.text.strip() for change in plan.change}
    touched = [change.line for change in plan.change] + plan.drop
    if len(set(touched)) != len(touched) or not set(touched) <= set(range(1, len(lines) + 1)):
        raise ValueError("Bad line number")
    if not set(plan.restore) <= set(range(1, len(removed) + 1)):
        raise ValueError("Bad removed line number")

    result = [
        wording.get(number, line) for number, line in enumerate(lines, 1) if number not in plan.drop
    ]
    restored = {removed[number - 1] for number in plan.restore}
    written = [line.strip() for line in plan.add]
    # Postgres cannot store a NUL character.
    if any(len(line.splitlines()) != 1 or "\x00" in line for line in [*written, *wording.values()]):
        raise ValueError("Bad line")
    if any(line_key(line) in removed_keys for line in [*written, *wording.values()]):
        raise ValueError("Removed line came back unasked")
    added = 0
    for line in [*written, *(line for line in removed if line in restored)]:
        if line_key(line) not in {line_key(kept) for kept in result}:
            result.append(line)
            added += 1

    tuck = plan.shirts or stored["tuck"]
    if result == lines and tuck == stored["tuck"]:
        return None
    checked = PreviewPreferences(lines=result, tuck=tuck, rev=uuid4().hex)
    still_removed = [line for line in removed if line not in restored]
    kept = {line_key(line) for line in result}
    replaced = [
        *learning.get("replaced", []),
        *(line for line in lines if line_key(line) not in kept),
    ]
    learning = {
        **learning,
        "removed": still_removed,
        "replaced": replaced[-REMOVED_LINES_KEPT:],
    }
    return {**stored, **checked.model_dump(exclude_unset=True), "learning": learning}, added


def is_due(entry: dict) -> bool:
    return not entry["tries"] or time.time() - entry.get("tried_at", 0) >= RETRY_SECONDS


def learning_status(stored: dict) -> dict:
    """What Settings shows about the last note."""
    learning = stored.get("learning", {})
    untried = [entry["queued_at"] for entry in learning.get("pending", []) if not entry["tries"]]
    overdue = bool(untried) and time.time() - min(untried) > OVERDUE_SECONDS
    return {
        "added": learning.get("added"),
        "failed": learning.get("failed", False) or overdue,
        "waiting": bool(untried) and not overdue,
    }


async def _start_merge(redis: ArqRedis, user_id: UUID) -> None:
    # The fixed id keeps one merge per person: arq refuses it while that job waits or runs.
    await redis.enqueue_job(
        "learn_preview_notes",
        str(user_id),
        _job_id=f"preview-notes:{user_id}",
        _queue_name=TAGGING_QUEUE,
    )


async def queue_note(
    db: AsyncSession, user_id: UUID, kind: Literal["redraw", "comment"], note: str, sent_at: float
) -> None:
    """Store a saved note for the worker. Never raises: the note is already saved."""
    if not get_settings().effective_ai_text_enabled:
        return
    try:
        service = PreferenceService(db)
        await service.get_or_create_preferences(user_id)
        stored = await service.lock_preview_preferences(user_id)
        learning = stored.get("learning", {})
        if sent_at < learning.get("reset_at", 0):
            await db.rollback()
            return
        entry = {
            "id": uuid4().hex,
            "kind": kind,
            "note": note,
            "at": sent_at,
            "queued_at": time.time(),
            "tries": 0,
        }
        pending = [*learning.get("pending", []), entry][-MAX_PENDING:]
        await service.store_preview_preferences(
            user_id, {**stored, "learning": {**learning, "pending": pending}}
        )
        await db.commit()
    except Exception as error:
        logger.warning("Preview note not queued: %s", type(error).__name__)
        await db.rollback()
        return
    try:
        # Only a head start: start_due_merges finds the note anyway.
        async with asyncio.timeout(ENQUEUE_SECONDS):
            redis = await create_pool(replace(get_redis_settings(), conn_retries=0))
            try:
                await _start_merge(redis, user_id)
            finally:
                await redis.aclose()
    except Exception as error:
        logger.warning("Preview note waits for the next check: %s", type(error).__name__)


async def start_due_merges(open_session: Callable[[], AsyncSession], redis: ArqRedis) -> None:
    """Start a merge for everybody with a note to try. One query when nobody has one."""
    if not get_settings().effective_ai_text_enabled:
        return
    async with open_session() as db:
        waiting = (
            await db.execute(
                select(
                    UserPreference.user_id,
                    UserPreference.preview_preferences["learning"]["pending"],
                ).where(UserPreference.preview_preferences.path_exists("$.learning.pending[*]"))
            )
        ).all()
    for user_id, pending in waiting:
        if any(is_due(entry) for entry in pending):
            await _start_merge(redis, user_id)


def note_timeout_seconds() -> float:
    """Long enough for a second endpoint after the first times out, within the job's limit."""
    # Imported here because the tagging worker imports services that import this one.
    from app.workers.tagging import CALL_BUDGET_MARGIN_SECONDS, worker_job_timeout_seconds

    return worker_job_timeout_seconds() - RUN_SECONDS - CALL_BUDGET_MARGIN_SECONDS


async def _ask(user_id: UUID, endpoints: list | None, stored: dict, entry: dict) -> NotePlan:
    def numbered(lines):
        return [{"line": number, "text": line} for number, line in enumerate(lines, 1)]

    prompt = (
        load_prompt("preview_learning")
        .replace("{max_lines}", str(PREVIEW_LINES_MAX))
        .replace("{max_length}", str(PREVIEW_LINE_LENGTH))
    )
    data = {
        "lines": numbered(stored["lines"]),
        "removed": numbered(stored.get("learning", {}).get("removed", [])),
        "shirts": stored["tuck"],
        "note_kind": entry["kind"],
        "note": entry["note"],
    }
    service = AIService(endpoints=endpoints, telemetry=CallContext(user_id, "preview_learning"))
    answer = await asyncio.wait_for(
        service.generate_text(
            json.dumps(data, ensure_ascii=False), system_prompt=prompt, reasoning_effort="low"
        ),
        note_timeout_seconds(),
    )
    return parse_plan(answer)


async def _finish(
    db: AsyncSession, user_id: UUID, entry_id: str, rev: str | None, plan: NotePlan | None
) -> None:
    """Record one merge. A list that changed meanwhile leaves the note for another look."""
    service = PreferenceService(db)
    stored = await service.lock_preview_preferences(user_id)
    learning = (stored or {}).get("learning", {})
    pending = learning.get("pending", [])
    entry = next((other for other in pending if other["id"] == entry_id), None)
    if entry is None:
        return
    if plan is not None and stored.get("rev") != rev:
        return
    merged = None
    if plan is not None:
        try:
            merged = apply_plan(stored, plan, entry["at"] < learning.get("edited_at", 0))
        except ValueError:
            logger.warning("Preview note answer not usable for user %s", user_id)
            plan = None
    if plan is None:
        tried = {**entry, "tries": entry["tries"] + 1, "tried_at": time.time()}
        pending = [tried if other is entry else other for other in pending]
        pending = [other for other in pending if other["tries"] < MAX_TRIES]
    else:
        pending = [other for other in pending if other is not entry]
    value, added = merged or (stored, None)
    learning = {**value.get("learning", {}), "pending": pending}
    if merged:
        learning["edited_at"] = max(entry["at"], learning.get("edited_at", 0))
    result_at = learning.get("result_at", 0)
    # Settings describes the newest note tried. An older one is reported only when it changed the list.
    if entry["at"] >= result_at or (merged and not learning.get("failed")):
        learning |= {
            "added": added,
            "failed": plan is None,
            "result_at": max(entry["at"], result_at),
        }
    await service.store_preview_preferences(user_id, {**value, "learning": learning})
    await db.commit()


async def merge_notes(open_session: Callable[[], AsyncSession], user_id: UUID) -> None:
    """Merge the notes that are due, oldest first, one model call each, with no lock held."""
    if not get_settings().effective_ai_text_enabled:
        return
    looks: dict[str, int] = {}
    started = time.monotonic()
    while time.monotonic() - started <= RUN_SECONDS:
        async with open_session() as db:
            row = (
                await db.execute(
                    select(UserPreference.preview_preferences, UserPreference.ai_endpoints).where(
                        UserPreference.user_id == user_id
                    )
                )
            ).first()
        stored = with_preview_defaults(row.preview_preferences if row else None)
        pending = stored.get("learning", {}).get("pending", [])
        entry = next((entry for entry in pending if is_due(entry)), None)
        if entry is None:
            return
        looks[entry["id"]] = looks.get(entry["id"], 0) + 1
        plan = None
        # A list that keeps changing under the merge counts as a failed try.
        if looks[entry["id"]] <= MAX_TRIES:
            try:
                plan = await _ask(user_id, row.ai_endpoints, stored, entry)
            except Exception as error:
                logger.warning("Preview note not merged: %s", type(error).__name__)
        async with open_session() as db:
            await _finish(db, user_id, entry["id"], stored.get("rev"), plan)
