import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.config import get_settings
from app.models.considering import owned_outfit
from app.models.item import ItemHistory
from app.models.notification import Notification, NotificationSettings, NotificationStatus
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.schedule import Schedule
from app.models.user import User
from app.schemas.notification import NotificationChannel
from app.services.notification_providers import (
    NotificationMessage,
    NotificationResult,
    WeatherSummary,
    build_provider,
    format_temperature,
    send_via_channel,
)
from app.services.undo_wear_service import UndoWearService, undo_conflict
from app.utils.timezone import get_user_today

logger = logging.getLogger(__name__)

# A row written by another version (a channel since removed, or one added later) has no provider
# here, so it is neither listed nor sent to.
KNOWN_CHANNEL = NotificationSettings.channel.in_([channel.value for channel in NotificationChannel])

WEATHER_TAGS = (
    (("rain", "drizzle", "shower"), "umbrella"),
    (("sun", "clear"), "sunny"),
    (("cloud", "overcast"), "cloud"),
    (("snow", "sleet"), "snowflake"),
    (("wind",), "wind_face"),
)


# Returns the title word and the mid-sentence form, because a weekday stays capitalised
# mid-sentence while today and tomorrow do not.
def _outfit_day(scheduled_for: date | None, today: date) -> tuple[str, str]:
    if scheduled_for is None or scheduled_for == today:
        return "Today", "today"
    if scheduled_for == today + timedelta(days=1):
        return "Tomorrow", "tomorrow"
    weekday = scheduled_for.strftime("%A")
    return weekday, weekday


@dataclass(frozen=True)
class OutfitCard:
    """What an outfit notification shows: one dated suggestion of one outfit."""

    outfit_id: UUID
    day: date | None
    occasion: str
    weather_data: dict | None = None
    reasoning: str | None = None
    ai_raw_response: dict | None = None
    style_notes: str | None = None
    suggestion_id: UUID | None = None


def outfit_card(suggestion: OutfitSuggestion, outfit: Outfit) -> OutfitCard:
    response = suggestion.ai_raw_response if isinstance(suggestion.ai_raw_response, dict) else {}
    tip = response.get("styling_tip") or response.get("style_notes") or outfit.style_notes
    return OutfitCard(
        outfit_id=outfit.id,
        suggestion_id=suggestion.id,
        day=suggestion.suggested_for,
        occasion=suggestion.occasion or outfit.occasion,
        weather_data=suggestion.weather_data,
        reasoning=suggestion.reasoning,
        ai_raw_response=response or None,
        style_notes=str(tip) if tip else None,
    )


class NotificationService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # Notification Settings CRUD
    async def get_user_settings(self, user_id: UUID) -> list[NotificationSettings]:
        result = await self.db.execute(
            select(NotificationSettings)
            .where(NotificationSettings.user_id == user_id, KNOWN_CHANNEL)
            .order_by(NotificationSettings.priority)
        )
        return list(result.scalars().all())

    async def get_setting_by_id(
        self, setting_id: UUID, user_id: UUID
    ) -> NotificationSettings | None:
        result = await self.db.execute(
            select(NotificationSettings).where(
                and_(
                    NotificationSettings.id == setting_id,
                    NotificationSettings.user_id == user_id,
                    KNOWN_CHANNEL,
                )
            )
        )
        return result.scalar_one_or_none()

    async def create_setting(
        self, user_id: UUID, channel: str, enabled: bool, priority: int, config: dict
    ) -> NotificationSettings:
        # Check if channel already exists
        existing = await self.db.execute(
            select(NotificationSettings).where(
                and_(
                    NotificationSettings.user_id == user_id,
                    NotificationSettings.channel == channel,
                )
            )
        )
        if existing.scalar_one_or_none():
            raise ValueError(f"Channel {channel} already configured")

        setting = NotificationSettings(
            user_id=user_id,
            channel=channel,
            enabled=enabled,
            priority=priority,
            config=config,
        )
        self.db.add(setting)
        await self.db.flush()
        await self.db.refresh(setting)
        return setting

    async def update_setting(
        self,
        setting_id: UUID,
        user_id: UUID,
        enabled: bool | None = None,
        priority: int | None = None,
        config: dict | None = None,
    ) -> NotificationSettings | None:
        setting = await self.get_setting_by_id(setting_id, user_id)
        if not setting:
            return None

        if enabled is not None:
            setting.enabled = enabled
        if priority is not None:
            setting.priority = priority
        if config is not None:
            setting.config = config

        await self.db.flush()
        await self.db.refresh(setting)
        return setting

    async def delete_setting(self, setting_id: UUID, user_id: UUID) -> bool:
        setting = await self.get_setting_by_id(setting_id, user_id)
        if not setting:
            return False

        await self.db.delete(setting)
        await self.db.flush()
        return True

    async def test_setting(self, setting: NotificationSettings) -> tuple[bool, str]:
        try:
            return await build_provider(setting.channel, setting.config).test_connection()
        except Exception as e:
            return False, str(e)

    async def get_user_schedules(self, user_id: UUID) -> list[Schedule]:
        result = await self.db.execute(select(Schedule).where(Schedule.user_id == user_id))
        return list(result.scalars().all())

    async def get_schedule_by_id(self, schedule_id: UUID, user_id: UUID) -> Schedule | None:
        result = await self.db.execute(
            select(Schedule).where(and_(Schedule.id == schedule_id, Schedule.user_id == user_id))
        )
        return result.scalar_one_or_none()

    async def create_schedule(
        self,
        user_id: UUID,
        day_of_week: int,
        notification_time: time,
        occasion: str,
        enabled: bool,
        notify_day_before: bool,
        notify: bool = True,
    ) -> Schedule:
        existing = await self.db.execute(
            select(Schedule).where(
                and_(
                    Schedule.user_id == user_id,
                    Schedule.day_of_week == day_of_week,
                    Schedule.notification_time == notification_time,
                    Schedule.occasion == occasion,
                    Schedule.notify_day_before == notify_day_before,
                )
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise ValueError("An identical schedule already exists")

        schedule = Schedule(
            user_id=user_id,
            day_of_week=day_of_week,
            notification_time=notification_time,
            occasion=occasion,
            enabled=enabled,
            notify_day_before=notify_day_before,
            notify=notify,
        )
        self.db.add(schedule)
        await self.db.flush()
        await self.db.refresh(schedule)
        return schedule

    async def update_schedule(
        self,
        schedule_id: UUID,
        user_id: UUID,
        day_of_week: int | None = None,
        notification_time: time | None = None,
        occasion: str | None = None,
        enabled: bool | None = None,
        notify_day_before: bool | None = None,
        notify: bool | None = None,
    ) -> Schedule | None:
        schedule = await self.get_schedule_by_id(schedule_id, user_id)
        if not schedule:
            return None

        if day_of_week is not None:
            schedule.day_of_week = day_of_week
        if notification_time is not None:
            schedule.notification_time = notification_time
        if occasion is not None:
            schedule.occasion = occasion
        if enabled is not None:
            schedule.enabled = enabled
        if notify is not None:
            schedule.notify = notify
        if notify_day_before is not None:
            schedule.notify_day_before = notify_day_before

        await self.db.flush()
        await self.db.refresh(schedule)
        return schedule

    async def delete_schedule(self, schedule_id: UUID, user_id: UUID) -> bool:
        schedule = await self.get_schedule_by_id(schedule_id, user_id)
        if not schedule:
            return False

        await self.db.delete(schedule)
        await self.db.flush()
        return True

    async def undo_wear(
        self, user: User, notification_id: UUID, washed_item_ids: list[UUID] | None
    ) -> tuple[UUID, UUID, Outfit]:
        """Undo the wear logged from a notification's suggestion; the caller commits.

        Returns the undone wear's ID, its outfit's ID and the legacy row the undo reset.
        """
        notification = await self.db.scalar(
            select(Notification).where(
                Notification.id == notification_id, Notification.user_id == user.id
            )
        )
        if notification is None:
            raise HTTPException(404, detail="Notification not found")
        if notification.suggestion_id is None:
            raise undo_conflict("NO_SUGGESTION", "Notification has no suggestion")
        wear = await self.db.scalar(
            select(OutfitWear)
            .where(
                OutfitWear.user_id == user.id,
                or_(
                    OutfitWear.suggestion_id == notification.suggestion_id,
                    OutfitWear.swapped_suggestion_id == notification.suggestion_id,
                ),
            )
            .order_by(OutfitWear.local_date.desc(), OutfitWear.created_at.desc())
            .limit(1)
        )
        if wear is None:
            raise undo_conflict("NOT_WORN", "Outfit is not worn")
        wear_id, outfit_id = wear.id, wear.outfit_id
        return wear_id, outfit_id, await undo_wear_by_id(self.db, user, wear_id, washed_item_ids)


# Until legacy worn copies stop (task 3.32), undo runs on the copy whose item rows carry the wear.
async def undo_wear_by_id(
    db: AsyncSession, user: User, wear_id: UUID, washed_item_ids: list[UUID] | None
) -> Outfit:
    owned = select(OutfitWear.id).where(OutfitWear.id == wear_id, OutfitWear.user_id == user.id)
    if await db.scalar(owned) is None:
        raise undo_conflict("NOT_WORN", "Outfit is not worn")
    legacy_ids = set(
        await db.scalars(select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == wear_id))
    )
    if len(legacy_ids) != 1 or None in legacy_ids:
        raise undo_conflict("UNDO_INCONSISTENT", "Wear history is inconsistent")
    outfit = await UndoWearService(db).undo(user, legacy_ids.pop(), washed_item_ids)
    if await db.scalar(owned) is not None:
        raise undo_conflict("UNDO_INCONSISTENT", "Wear history is inconsistent")
    return outfit


class NotificationDispatcher:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.settings = get_settings()

    async def enabled_channels(self, user_id: UUID | str) -> list[NotificationSettings]:
        result = await self.db.execute(
            select(NotificationSettings)
            .where(
                and_(
                    NotificationSettings.user_id == user_id,
                    NotificationSettings.enabled == True,  # noqa: E712
                    KNOWN_CHANNEL,
                )
            )
            .order_by(NotificationSettings.priority)
        )
        return list(result.scalars().all())

    async def deliver(
        self, user_id: UUID | str, message: NotificationMessage
    ) -> list[NotificationResult]:
        results = []
        for channel in await self.enabled_channels(user_id):
            result = await send_via_channel(channel, message)
            results.append(result)
            if result.status == NotificationStatus.sent:
                break
        return results

    # Every attempt is kept with its own channel's error, including the failures a fallback
    # channel then covered, so the history shows why a higher-priority channel was skipped.
    def record_attempts(
        self,
        user_id: UUID | str,
        results: list[NotificationResult],
        payload: dict,
        outfit_id: UUID | None = None,
        suggestion_id: UUID | None = None,
    ) -> list[Notification]:
        now = datetime.now(UTC)
        rows = [
            Notification(
                user_id=user_id,
                outfit_id=outfit_id,
                suggestion_id=suggestion_id,
                channel=result.channel,
                status=result.status,
                payload=payload,
                sent_at=now if result.status == NotificationStatus.sent else None,
                error_message=result.error,
            )
            for result in results
        ]
        self.db.add_all(rows)
        return rows

    async def _active_user(self, user_id: UUID | str) -> User | None:
        return await self.db.scalar(
            select(User).where(User.id == user_id, User.is_active.is_(True))
        )

    # The outfit filter prevents sending any outfit with a piece still under consideration.
    async def _suggestion_card(
        self, user_id: UUID | str, suggestion_id: UUID | str | None
    ) -> OutfitCard | str:
        suggestion = (
            await self.db.scalar(
                select(OutfitSuggestion).where(
                    OutfitSuggestion.id == suggestion_id, OutfitSuggestion.user_id == user_id
                )
            )
            if suggestion_id is not None
            else None
        )
        if suggestion is None:
            return "Suggestion not found"
        outfit = await self.db.scalar(
            select(Outfit).where(
                owned_outfit(), Outfit.id == suggestion.outfit_id, Outfit.user_id == user_id
            )
        )
        if outfit is None:
            return "Outfit not found"
        return outfit_card(suggestion, outfit)

    async def send_suggestion_notification(
        self, user_id: UUID | str, suggestion_id: UUID | str
    ) -> list[NotificationResult]:
        user = await self._active_user(user_id)
        if not user:
            raise ValueError("User not found")
        card = await self._suggestion_card(user_id, suggestion_id)
        if isinstance(card, str):
            raise ValueError(card)

        results = await self.deliver(user_id, self._build_outfit_message(card, user))
        if not results:
            return [
                NotificationResult(
                    channel="none",
                    status=NotificationStatus.failed,
                    error="No notification channels configured",
                )
            ]

        rows = self.record_attempts(
            user_id,
            results,
            {"occasion": card.occasion},
            outfit_id=card.outfit_id,
            suggestion_id=card.suggestion_id,
        )
        if results[-1].status == NotificationStatus.sent:
            await self._mark_suggestion_sent(card.suggestion_id, rows[-1].sent_at)
        else:
            # Only one row is retried, so that the retry job sends the outfit at most once rather
            # than once per failed channel.
            retry = next((r for r, res in zip(rows, results, strict=True) if res.retryable), None)
            if retry is not None:
                retry.status = NotificationStatus.retrying
                retry.attempts = 1
                retry.last_attempt_at = datetime.now(UTC)
        await self.db.flush()

        return results

    # A send can land while the user answers the suggestion, so only sent_at is written, and only
    # when empty: the user's answer is never overwritten and the first delivery time is kept.
    async def _mark_suggestion_sent(self, suggestion_id: UUID, sent_at: datetime) -> None:
        result = await self.db.execute(
            update(OutfitSuggestion)
            .where(OutfitSuggestion.id == suggestion_id)
            .values(sent_at=func.coalesce(OutfitSuggestion.sent_at, sent_at))
            .returning(OutfitSuggestion.sent_at)
            .execution_options(synchronize_session=False)
        )
        stored = result.scalar_one_or_none()
        loaded = self.db.identity_map.get(self.db.identity_key(OutfitSuggestion, suggestion_id))
        if stored is not None and loaded is not None:
            set_committed_value(loaded, "sent_at", stored)

    async def retry_notification(self, notification: Notification) -> NotificationResult:
        user = await self._active_user(notification.user_id)
        if not user:
            return NotificationResult(
                channel=notification.channel,
                status=NotificationStatus.failed,
                error="User not found",
                retryable=False,
            )

        card = await self._suggestion_card(notification.user_id, notification.suggestion_id)
        if isinstance(card, str):
            return NotificationResult(
                channel=notification.channel,
                status=NotificationStatus.failed,
                error=card,
                retryable=False,
            )

        channel_result = await self.db.execute(
            select(NotificationSettings).where(
                and_(
                    NotificationSettings.user_id == notification.user_id,
                    NotificationSettings.channel == notification.channel,
                    NotificationSettings.enabled == True,  # noqa: E712
                )
            )
        )
        channel_config = channel_result.scalar_one_or_none()
        if not channel_config:
            return NotificationResult(
                channel=notification.channel,
                status=NotificationStatus.failed,
                error=f"Channel {notification.channel} not configured or disabled",
                retryable=False,
            )

        result = await send_via_channel(channel_config, self._build_outfit_message(card, user))
        if result.status == NotificationStatus.sent:
            await self._mark_suggestion_sent(card.suggestion_id, datetime.now(UTC))
        return result

    # The day is derived at send time from the suggestion's date rather than stored, so a retry
    # that lands after the user's midnight still names the outfit's day correctly.
    def _build_outfit_message(self, outfit: OutfitCard, user: User) -> NotificationMessage:
        today = get_user_today(user)
        for_tomorrow = outfit.day == today + timedelta(days=1)
        day_label, day_phrase = _outfit_day(outfit.day, today)
        weather = outfit.weather_data or {}
        temp = weather.get("temperature")
        condition = weather.get("condition")
        # "Date" alone reads as a calendar date, so the title always names the occasion's outfit.
        occasion = outfit.occasion.replace("-", " ").title()
        title = f"{day_label}'s {occasion} Outfit"
        if temp is not None:
            title = f"{title} - {format_temperature(temp)}"

        highlights = []
        if isinstance(outfit.ai_raw_response, dict):
            highlights = outfit.ai_raw_response.get("highlights", [])
        if not isinstance(highlights, list):
            highlights = []
        highlights = [str(h) for h in highlights[:3]]

        tip_line = f"Tip: {outfit.style_notes}" if outfit.style_notes else None
        highlight_lines = "\n".join(f"* {h}" for h in highlights) or None
        body_parts = list(filter(None, [outfit.reasoning, highlight_lines, tip_line]))
        short_parts = list(filter(None, [outfit.reasoning, tip_line]))

        greeting = "Good evening" if for_tomorrow else "Good morning"
        lowered = str(condition or "").lower()
        tag = next(
            (tag for words, tag in WEATHER_TAGS if any(w in lowered for w in words)),
            "shirt",
        )

        return NotificationMessage(
            title=title,
            body="\n\n".join(body_parts) if body_parts else "Your outfit is ready.",
            short_body=" \u2022 ".join(short_parts) if short_parts else "Your outfit is ready!",
            heading=f"{day_label}'s Outfit: {occasion}",
            greeting=(
                f"{greeting}, {user.display_name}! Here's your outfit suggestion for {day_phrase}:"
            ),
            weather=(
                WeatherSummary(
                    temperature=temp,
                    condition=str(condition) if condition is not None else None,
                    forecast=for_tomorrow,
                )
                if outfit.weather_data
                else None
            ),
            lead=outfit.reasoning,
            highlights=highlights,
            tip=outfit.style_notes,
            url=self.settings.app_link(f"/dashboard/outfits/{outfit.outfit_id}", email=user.email),
            url_label="View Outfit",
            tags=[tag],
            data={
                "outfit_id": str(outfit.outfit_id),
                **({"suggestion_id": str(outfit.suggestion_id)} if outfit.suggestion_id else {}),
                "screen": "history",
            },
        )
