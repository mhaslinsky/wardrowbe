"""Merges notes about AI pictures into the person's preview preferences.

The state lives beside the list, under "learning" in `preview_preferences`:
pending notes, lines the person removed, when they last edited, and the last result.
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Literal
from uuid import UUID, uuid4

from arq import create_pool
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
from app.services.preference_service import PreferenceService, line_key
from app.utils.prompts import load_prompt
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)

MERGE_TIMEOUT_SECONDS = 120.0
MAX_TRIES = 3
MAX_PENDING = 10
# A note still untried after this has lost its job, so Settings reports it.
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


def apply_plan(stored: dict, plan: NotePlan, edited_since: bool) -> dict | None:
    """The new stored value, None when nothing changes, ValueError for an unusable plan."""
    lines, learning = stored["lines"], stored.get("learning", {})
    removed = learning.get("removed", [])
    wording = {change.line: change.text.strip() for change in plan.change}
    touched = [change.line for change in plan.change] + plan.drop
    if len(set(touched)) != len(touched) or not set(touched) <= set(range(1, len(lines) + 1)):
        raise ValueError("Bad line number")
    if not set(plan.restore) <= set(range(1, len(removed) + 1)):
        raise ValueError("Bad removed line number")
    # The person edited the list after writing this note, so it may only add to their version.
    if edited_since and (touched or plan.restore or plan.shirts):
        return None

    result = [
        wording.get(number, line) for number, line in enumerate(lines, 1) if number not in plan.drop
    ]
    restored = {removed[number - 1] for number in plan.restore}
    removed_keys = {line_key(line) for line in removed}
    written = [line.strip() for line in plan.add]
    if any(len(line.splitlines()) != 1 for line in [*written, *wording.values()]):
        raise ValueError("Bad line")
    if any(line_key(line) in removed_keys for line in [*written, *wording.values()]):
        if edited_since:
            return None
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
    return {
        **checked.model_dump(),
        "learning": {
            **learning,
            "removed": [line for line in removed if line not in restored],
            "added": added,
        },
    }


def learning_status(stored: dict) -> dict:
    """What Settings shows about the last note."""
    learning = stored.get("learning", {})
    untried = [entry["at"] for entry in learning.get("pending", []) if not entry["tries"]]
    overdue = bool(untried) and time.time() - min(untried) > OVERDUE_SECONDS
    return {
        "added": learning.get("added"),
        "failed": learning.get("failed", False) or overdue,
        "waiting": bool(untried) and not overdue,
    }


async def queue_note(
    db: AsyncSession, user_id: UUID, kind: Literal["redraw", "comment"], note: str
) -> None:
    """Hand a saved note to the worker. Never raises: the note is already saved."""
    if not get_settings().effective_ai_text_enabled:
        return
    try:
        service = PreferenceService(db)
        await service.get_or_create_preferences(user_id)
        stored = await service.lock_preview_preferences(user_id)
        learning = stored.get("learning", {})
        entry = {"id": uuid4().hex, "kind": kind, "note": note, "at": time.time(), "tries": 0}
        pending = [*learning.get("pending", []), entry][-MAX_PENDING:]
        await service.store_preview_preferences(
            user_id, {**stored, "learning": {**learning, "pending": pending}}
        )
        await db.commit()
        redis = await create_pool(get_redis_settings())
        try:
            await redis.enqueue_job("learn_preview_notes", str(user_id), _queue_name=TAGGING_QUEUE)
        finally:
            await redis.aclose()
    except Exception as error:
        logger.warning("Preview note not queued: %s", type(error).__name__)
        await db.rollback()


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
        MERGE_TIMEOUT_SECONDS,
    )
    return parse_plan(answer)


async def _finish(
    db: AsyncSession, user_id: UUID, entry_id: str, rev: str, plan: NotePlan | None
) -> bool:
    """Record one merge. False when the list changed meanwhile and the model must look again."""
    service = PreferenceService(db)
    stored = await service.lock_preview_preferences(user_id)
    learning = (stored or {}).get("learning", {})
    pending = learning.get("pending", [])
    entry = next((other for other in pending if other["id"] == entry_id), None)
    if entry is None:
        return True
    if plan is not None and stored["rev"] != rev:
        return False
    merged = None
    if plan is not None:
        try:
            merged = apply_plan(stored, plan, entry["at"] < learning.get("edited_at", 0))
        except ValueError:
            logger.warning("Preview note answer not usable for user %s", user_id)
            plan = None
    if plan is None:
        tried = {**entry, "tries": entry["tries"] + 1}
        pending = [tried if other is entry else other for other in pending]
        pending = [other for other in pending if other["tries"] < MAX_TRIES]
        failed = True
    else:
        pending = [other for other in pending if other is not entry]
        failed = any(other["tries"] for other in pending)
    value = merged or stored
    value["learning"] = {**value.get("learning", {}), "pending": pending, "failed": failed}
    await service.store_preview_preferences(user_id, value)
    await db.commit()
    return True


async def merge_notes(open_session: Callable[[], AsyncSession], user_id: UUID) -> None:
    """Merge every waiting note, oldest first, one model call each. Holds no lock during a call."""
    if not get_settings().effective_ai_text_enabled:
        return
    looks: dict[str, int] = {}
    done: set[str] = set()
    while True:
        async with open_session() as db:
            row = (
                await db.execute(
                    select(UserPreference.preview_preferences, UserPreference.ai_endpoints).where(
                        UserPreference.user_id == user_id
                    )
                )
            ).first()
        stored = row.preview_preferences if row else {}
        pending = stored.get("learning", {}).get("pending", [])
        entry = next((entry for entry in pending if entry["id"] not in done), None)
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
            if await _finish(db, user_id, entry["id"], stored["rev"], plan):
                done.add(entry["id"])
