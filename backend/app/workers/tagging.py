import asyncio
import logging
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from arq import Retry
from sqlalchemy import select, update

from app.config import get_settings
from app.models.item import TAG_COLUMNS, ClothingItem, ItemStatus, TaggedBy, TaggingStatus
from app.models.preference import UserPreference
from app.models.user import User
from app.services.ai_service import AIService, ClothingTags, repeats_identically
from app.services.ai_telemetry_service import CallContext
from app.services.item_service import status_unless_archived
from app.services.item_type_regroup import regroup_after_type_change
from app.services.learning_service import LearningService
from app.services.outfit_regroup_service import RegroupBusy, Regrouped, busy_if_locked
from app.services.wear_service import WearService
from app.utils.locale import DEFAULT_LOCALE
from app.utils.washing import clear_unneeded_wash_state
from app.workers.db import get_db_session

logger = logging.getLogger(__name__)

TAGGING_MAX_TRIES = 3

# Longer than the retries of one job can take.
ANALYSIS_KEPT_SECONDS = 24 * 60 * 60

# Margin left below job_timeout so the in-job call budget always fires before
# arq's own kill (which does not retry - see _tagging_call_budget).
CALL_BUDGET_MARGIN_SECONDS = 30
MIN_CALL_BUDGET_SECONDS = 30


class ItemVanishedError(Exception):
    """The item row is not visible to this worker's connection.

    Almost always means the producing request has not committed yet, so the job
    must be retried rather than dropped: returning here would leave the item
    stuck in `processing` until the stale sweep condemns it.
    """


def _is_final_attempt(ctx: dict) -> bool:
    return int(ctx.get("job_try") or 1) >= TAGGING_MAX_TRIES


def retry_delay_seconds(ctx: dict) -> int:
    # Exponential, so a provider that is rate limiting or restarting gets room to
    # recover instead of being hit again immediately.
    return min(2 ** int(ctx.get("job_try") or 1) * 5, 120)


def worker_job_timeout_seconds() -> int:
    settings = get_settings()
    return max(settings.ai_timeout * settings.ai_max_retries + 60, 600)


def _tagging_call_budget(ai_service: AIService) -> float:
    # No fixed formula bounds the real worst case (per-user endpoint count is
    # unknowable at import time), so this is an upper bound clamped to
    # job_timeout, not an exact figure - it deliberately omits inter-retry
    # backoff sleeps. What matters is that it always fires before arq's own
    # job_timeout kill, since that kill does not retry the job at all.
    settings = get_settings()
    endpoint_count = len(getattr(ai_service, "_endpoints", None) or [None])
    raw = endpoint_count * settings.ai_max_retries * 2 * settings.ai_timeout
    return max(
        MIN_CALL_BUDGET_SECONDS,
        min(raw, worker_job_timeout_seconds() - CALL_BUDGET_MARGIN_SECONDS),
    )


async def _clear_ai_started_at(ctx: dict, item_id: str) -> None:
    db = get_db_session(ctx)
    try:
        # Guarded so this only touches a row still in `processing` - a row already
        # moved to a terminal state (cancelled -> ready, or a final-attempt error)
        # must not be re-touched. Not a race guard between this attempt and the
        # next: arq only starts attempt N+1 after this write's enclosing exception
        # has propagated and the retry defer has elapsed, so there is no window
        # where two attempts' writes could interleave.
        await db.execute(
            update(ClothingItem)
            .where(ClothingItem.id == UUID(item_id), ClothingItem.status == ItemStatus.processing)
            .values(ai_started_at=None)
        )
        await db.commit()
    finally:
        await db.close()


async def clear_ai_started_at(ctx: dict, item_id: str) -> None:
    # Best-effort: this runs from an exception handler, so a failure here must
    # never replace the exception already in flight. Bounded so a failing write
    # can't hang arq's run_job wait indefinitely.
    try:
        await asyncio.wait_for(_clear_ai_started_at(ctx, item_id), timeout=5)
    except Exception:
        pass


def tags_to_item_fields(tags: ClothingTags, raw_response: str | None = None) -> dict[str, Any]:
    """Convert ClothingTags to item database fields."""
    # Build the tags JSONB object for frontend display
    tags_jsonb = {
        "colors": tags.colors or [],
        "pattern": tags.pattern,
        "material": tags.material,
        "style": tags.style or [],
        "season": tags.season or [],
        "formality": tags.formality,
        "fit": tags.fit,
    }
    if tags.logprobs_confidence is not None:
        tags_jsonb["logprobs_confidence"] = tags.logprobs_confidence

    fields = {
        "type": tags.type,
        "subtype": tags.subtype,
        "primary_color": tags.primary_color,
        "colors": tags.colors,
        "pattern": tags.pattern,
        "material": tags.material,
        "style": tags.style,
        "formality": tags.formality,
        "season": tags.season,
        "tags": tags_jsonb,  # Populate the tags JSONB field for frontend
        "ai_processed": True,
        "ai_confidence": tags.confidence,
        "ai_description": tags.description,  # Human-readable description
        "status": ItemStatus.ready,
        "tagging_status": TaggingStatus.tagged,
        "tagged_by": TaggedBy.auto,
        "tagged_at": datetime.now(UTC),
    }
    if raw_response:
        fields["ai_raw_response"] = {"raw_text": raw_response}
    if tags.unrecognized_type:
        fields.setdefault("ai_raw_response", {})["unrecognized_type"] = tags.unrecognized_type
    return fields


async def mark_item_tagging_skipped(ctx: dict, item_id: str) -> None:
    db = get_db_session(ctx)
    try:
        result = await db.execute(select(ClothingItem).where(ClothingItem.id == UUID(item_id)))
        item = result.scalar_one_or_none()
        if item and item.status == ItemStatus.processing:
            item.status = ItemStatus.archived if item.is_archived else ItemStatus.ready
            item.tagging_status = TaggingStatus.pending
            await db.commit()
    finally:
        await db.close()


async def update_item_status_to_error(ctx: dict, item_id: str, error_msg: str) -> None:
    try:
        db = get_db_session(ctx)
        try:
            # Guarded: only flip status if still processing, because an orphaned job
            # (worker crash, or a job the user already cancelled) must not un-ready or
            # re-error an item the user has already moved past.
            await db.execute(
                update(ClothingItem)
                .where(
                    ClothingItem.id == UUID(item_id), ClothingItem.status == ItemStatus.processing
                )
                .values(
                    status=status_unless_archived(ItemStatus.error),
                    ai_raw_response={"error": error_msg},
                    ai_failed_at=datetime.now(UTC),
                )
            )
            await db.commit()
        finally:
            await db.close()
    except Exception as e:
        logger.error(f"Failed to update item {item_id} status to error: {e}")


_NOTHING = (None, [], "", {})
_UNSET_LABEL = (None, "", "unknown")


def _ai_may_set(
    field: str, current: Any, value: Any, *, replace: bool, kept: frozenset[str]
) -> bool:
    """Whether the AI's `value` goes into `field`: fill-only normally (unknown counts as empty);
    on replace it overwrites, but never a `kept` key and never with an empty or unknown answer.
    """
    if field in kept:
        return False
    if replace:
        return value not in _NOTHING and value != "unknown"
    if field in ("type", "primary_color"):
        return not current or current == "unknown"
    return current in _NOTHING


async def _save_tags(
    ctx: dict, item_id: str, tags: ClothingTags, replace: bool, keep_type: bool
) -> None:
    """Write the tags and, where the type crosses the counting line, regroup in one commit."""
    db = get_db_session(ctx)
    try:
        peek = (
            await db.execute(
                select(ClothingItem.user_id, ClothingItem.type).where(
                    ClothingItem.id == UUID(item_id)
                )
            )
        ).first()
        if peek is None:
            raise ItemVanishedError(f"Item {item_id} not visible to worker")
        retypes = not keep_type and tags.type != peek.type
        async with busy_if_locked(db) if retypes else nullcontext():
            if retypes:
                user = await db.get(User, peek.user_id)
                await WearService(db).begin(user)
            result = await db.execute(
                select(ClothingItem).where(ClothingItem.id == UUID(item_id)).with_for_update()
            )
            item = result.scalar_one_or_none()

            if item is None:
                raise ItemVanishedError(f"Item {item_id} not visible to worker")

            # Unguarded by design: after a cancel this still backfills tags, but not the type,
            # which could regroup outfits on an item the user already moved past.
            # Update item fields - only update if user hasn't already set a value
            # Always update: ai_processed, ai_confidence, status, ai_raw_response
            # Conditionally update: type, subtype, primary_color, colors, pattern, material, style, formality, season
            ai_fields = tags_to_item_fields(tags, tags.raw_response)
            # Snapshotted once: applying tagging_status before tagged_by/tagged_at in the
            # same loop would otherwise make the guard for the later two fields see the
            # already-updated status and skip them even outside of a race.
            was_pending = item.tagging_status == TaggingStatus.pending
            # Keys the person set or cleared by hand; an empty one stays empty.
            kept = frozenset((item.tags or {}).get("user_edited_keys") or [])
            # A subtype set by hand confirms the type it belongs to.
            if replace and "subtype" in kept and item.subtype and item.type not in _UNSET_LABEL:
                kept |= {"type"}
            type_before = item.type
            # The type changed since the lock was decided on, so decide again.
            if not retypes and not keep_type and type_before != peek.type:
                raise RegroupBusy
            # Each attempt sets this before analysing: empty means cancelled, unless archived.
            keep_type = keep_type or (item.ai_started_at is None and not item.is_archived)

            for field, value in ai_fields.items():
                if field == "type" and keep_type:
                    continue
                # Always update AI metadata fields (including tags JSONB and description)
                if field in (
                    "ai_processed",
                    "ai_confidence",
                    "status",
                    "ai_raw_response",
                    "ai_description",
                ):
                    setattr(item, field, value)
                elif field == "tags":
                    # Merge key by key: the JSONB also carries user-owned keys the model never
                    # emits (size, care_instructions, source_url). _ai_may_set decides each key,
                    # and an empty AI value is skipped so a null cannot erase a real one.
                    merged = dict(item.tags or {})
                    # logprobs_confidence scores this run like ai_confidence does,
                    # so an earlier run's score must not survive the fill below.
                    merged.pop("logprobs_confidence", None)
                    for key, val in (value or {}).items():
                        if val in _NOTHING:
                            continue
                        if _ai_may_set(key, merged.get(key), val, replace=replace, kept=kept):
                            merged[key] = val
                    item.tags = merged
                elif field in ("tagging_status", "tagged_by", "tagged_at"):
                    if was_pending:
                        setattr(item, field, value)
                elif (
                    field == "subtype"
                    and replace
                    and item.type != type_before
                    and "subtype" not in kept
                ):
                    item.subtype = None if value in _UNSET_LABEL else value
                elif (
                    field == "primary_color"
                    and replace
                    and "colors" in kept
                    and value not in (item.colors or [])
                ):
                    continue
                elif field == "subtype" and item.type != ai_fields["type"]:
                    # A subtype only fits the type it was seen as ("crew-neck" on a T-shirt the
                    # person has since made a blouse).
                    continue
                elif (
                    field == "colors"
                    and not replace
                    and "colors" not in kept
                    and "primary_color" in kept
                    and item.colors == [item.primary_color]
                ):
                    # Setting only the primary by hand leaves just that colour; the AI's other
                    # colours still become the secondary and tertiary. Replace has its own rule below.
                    ai_primary = ai_fields.get("primary_color")
                    extras = [
                        colour
                        for colour in value or []
                        if colour not in (item.primary_color, ai_primary)
                    ]
                    item.colors = [item.primary_color, *extras]
                # Content fields: fill what is empty, or replace the AI's own earlier answer
                # (see _ai_may_set); a value a person set is never touched.
                elif _ai_may_set(
                    field, getattr(item, field, None), value, replace=replace, kept=kept
                ):
                    setattr(item, field, value)

            # The primary colour leads the list when the AI replaced the rest of it,
            # including when the list ends up empty.
            if (
                replace
                and "colors" not in kept
                and item.primary_color not in _UNSET_LABEL
                and (item.colors or [None])[0] != item.primary_color
            ):
                others = [colour for colour in item.colors or [] if colour != item.primary_color]
                item.colors = [item.primary_color, *others]

            if item.is_archived:
                item.status = ItemStatus.archived
            clear_unneeded_wash_state(item)

            # The guards above may have kept a user's column value while the
            # AI's went into tags; mirror the columns back so the JSONB and the
            # columns cannot disagree.
            item.tags = {
                **(item.tags or {}),
                **{
                    k: getattr(item, k)
                    for k in TAG_COLUMNS
                    if getattr(item, k) not in (None, [], "")
                },
            }

            item.ai_completed_at = datetime.now(UTC)

            regrouped = None
            if retypes:
                regrouped = await regroup_after_type_change(
                    db, user, UUID(item_id), type_before, item.type
                )
            await db.commit()
    finally:
        await db.close()

    if regrouped is not None:
        await _relearn(ctx, peek.user_id, regrouped)


async def _relearn(ctx: dict, user_id: UUID, regrouped: Regrouped) -> None:
    # The tags are saved, so a failure here must not run the job again.
    try:
        db = get_db_session(ctx)
        try:
            await LearningService(db).relearn(user_id, regrouped.pairs)
        finally:
            await db.close()
    except Exception:
        logger.exception("learning rebuild failed after a type change for user %s", user_id)


# Keeping the analysis only saves a second call, so no Redis error may touch the tagging.
async def _stored_analysis(ctx: dict, key: str | None) -> ClothingTags | None:
    if key is None:
        return None
    try:
        stored = await ctx["redis"].get(key)
        return ClothingTags.model_validate_json(stored) if stored else None
    except Exception:
        logger.warning("Could not read a kept analysis", exc_info=True)
        return None


async def _keep_analysis(ctx: dict, key: str | None, tags: ClothingTags) -> None:
    if key is None:
        return
    try:
        await ctx["redis"].set(key, tags.model_dump_json(), ex=ANALYSIS_KEPT_SECONDS)
    except Exception:
        logger.warning("Could not keep an analysis", exc_info=True)


async def _drop_analysis(ctx: dict, key: str | None) -> None:
    if key is None:
        return
    try:
        await ctx["redis"].delete(key)
    except Exception:
        logger.warning("Could not drop a kept analysis", exc_info=True)


async def tag_item_image(
    ctx: dict, item_id: str, image_path: str, replace: bool = False
) -> dict[str, Any]:
    """
    Analyze an item's image and update it with AI-generated tags.

    Args:
        ctx: arq context
        item_id: UUID of the item to tag
        image_path: Path to the image file
        replace: overwrite the AI's earlier tags (except those a person edited) instead
            of only filling the empty ones

    Returns:
        Dict with status and tags
    """
    logger.info(f"Starting AI tagging for item {item_id}")

    if not get_settings().effective_ai_vision_enabled:
        logger.info(f"Internal vision disabled; skipping AI tagging for item {item_id}")
        await mark_item_tagging_skipped(ctx, item_id)
        return {"status": "skipped", "reason": "vision disabled", "item_id": item_id}

    path = Path(image_path)
    try:
        # Get user's AI endpoints from preferences, and mark this attempt as started
        ai_endpoints = None
        locale = DEFAULT_LOCALE
        db = get_db_session(ctx)
        try:
            # Get the item to find user_id
            result = await db.execute(select(ClothingItem).where(ClothingItem.id == UUID(item_id)))
            item = result.scalar_one_or_none()
            if item is None:
                raise ItemVanishedError(f"Item {item_id} not visible to worker")
            if item.is_archived:
                logger.info(f"Skipping AI tagging for archived item {item_id}")
                if item.status == ItemStatus.processing:
                    item.status = ItemStatus.archived
                    await db.commit()
                return {"status": "skipped", "reason": "archived", "item_id": item_id}

            # The queued path predates any photo change since queueing, and a rotate keeps
            # the old file for cached URLs, so its existence proves nothing.
            if item.image_path:
                current = Path(get_settings().storage_path) / item.image_path
                if current.exists():
                    path = current
            if not path.exists():
                error_msg = f"Image not found: {path}"
                logger.error(error_msg)
                await update_item_status_to_error(ctx, item_id, error_msg)
                return {"status": "error", "error": "Image not found"}

            locale_result = await db.execute(select(User.locale).where(User.id == item.user_id))
            locale = locale_result.scalar_one_or_none() or DEFAULT_LOCALE

            # Overwritten on every attempt (not set-once), so a retry's backoff wait
            # reads as "queued for retry," not "still analyzing."
            item.ai_started_at = datetime.now(UTC)
            # Cleared with it, because the pair must describe one attempt: a
            # re-analysis that kept the earlier completion would measure a
            # duration across two runs.
            item.ai_completed_at = None

            pref_result = await db.execute(
                select(UserPreference).where(UserPreference.user_id == item.user_id)
            )
            prefs = pref_result.scalar_one_or_none()
            if prefs and prefs.ai_endpoints:
                ai_endpoints = prefs.ai_endpoints
                logger.info(
                    f"Using {len(ai_endpoints)} custom AI endpoints for user {item.user_id}"
                )

            await db.commit()
        finally:
            await db.close()

        key = (
            f"tagging-analysis:{ctx['job_id']}:{path.name}"
            if ctx.get("job_id") and ctx.get("redis") is not None
            else None
        )
        tags = await _stored_analysis(ctx, key)
        if tags is None:
            # Analyze with AI (uses custom endpoints if available)
            ai_service = AIService(
                endpoints=ai_endpoints,
                telemetry=CallContext(item.user_id, "item_tagging", "item", UUID(item_id)),
            )
            tags = await asyncio.wait_for(
                ai_service.analyze_image(path, locale=locale),
                timeout=_tagging_call_budget(ai_service),
            )
            await _keep_analysis(ctx, key, tags)

        logger.info(
            f"AI analysis complete for item {item_id}: type={tags.type}, color={tags.primary_color}"
        )

        try:
            try:
                await _save_tags(ctx, item_id, tags, replace, keep_type=False)
            except RegroupBusy:
                if not _is_final_attempt(ctx):
                    raise
                logger.warning(f"Still busy; saved tags of item {item_id} without type {tags.type}")
                await _save_tags(ctx, item_id, tags, replace, keep_type=True)
        except RegroupBusy:
            raise
        except BaseException:
            # Kept for busy retries only: the analysis itself may be what cannot be saved.
            await _drop_analysis(ctx, key)
            raise
        await _drop_analysis(ctx, key)
        logger.info(f"Updated item {item_id} with AI tags (status=ready)")

        return {
            "status": "success",
            "item_id": item_id,
            "tags": tags.model_dump(exclude={"raw_response"}),
        }

    except asyncio.CancelledError:
        # A cancelled attempt (worker shutdown, or cancel_item_analysis's abort) must
        # not touch `status` - cancel_item_analysis owns the terminal state for an
        # aborted job via its own guarded update, and marking this `error` here would
        # race it. Only clear the in-flight marker, then let the cancellation and
        # arq's own handling proceed normally.
        await clear_ai_started_at(ctx, item_id)
        raise
    except Exception as e:
        error_msg = str(e)
        logger.exception(f"Error tagging item {item_id}: {error_msg}")
        # Returning normally here made max_tries dead: arq books a returned value
        # as success. arq only reschedules on Retry, so a plain re-raise would
        # surface the failure but still never retry.
        if _is_final_attempt(ctx) or repeats_identically(e):
            await update_item_status_to_error(ctx, item_id, error_msg)
            raise
        await clear_ai_started_at(ctx, item_id)
        raise Retry(defer=retry_delay_seconds(ctx)) from e
