from collections import Counter
from datetime import date, datetime, timedelta
from math import isfinite
from statistics import mean
from types import SimpleNamespace
from uuid import UUID

import httpx
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item
from app.models.item import ClothingItem
from app.models.outfit import (
    PAIRING_SOURCE_CLAUSE,
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
    TimeOfDay,
    UserFeedback,
)
from app.models.outfit_record import OutfitSuggestion
from app.models.trip import Trip
from app.models.user import User
from app.services.ai_service import require_internal_ai
from app.services.inspiration_service import InspirationService
from app.services.outfit_references import OUTFIT_REFERENCES, is_referenced, trip_day_ids
from app.services.outfit_text import own_text
from app.services.preference_service import PreferenceService
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import OutfitHasWearsError, SuggestionService, proposed_ids
from app.services.wear_service import WearService
from app.services.weather_service import (
    WeatherData,
    WeatherService,
    WeatherServiceError,
    wearing_hours,
)
from app.utils.clothing import BODY_SLOTS, OVER_LAYER_SUBTYPES, covered_body_slots
from app.utils.garment_vocabulary import (
    BASE_UNDER_LAYER_TYPES,
    ITEM_ROLE,
    NEEDS_BASE_TOP_TYPES,
)
from app.utils.timezone import get_user_today
from app.utils.washing import manual_laundry_mode, wash_interval


def reuse_limit(item, laundry_modes: object) -> float:
    kind = (item.type or "").lower()
    role = ITEM_ROLE.get(kind)
    single_wear = role == "full_body" or (role == "base_top" and kind not in NEEDS_BASE_TOP_TYPES)
    interval = 999 if manual_laundry_mode(item, laundry_modes) else wash_interval(item)
    if interval == 999:
        return 1 if single_wear else float("inf")
    remaining = max(
        0,
        interval - (item.wears_since_wash or 0),
    )
    return min(1, remaining) if single_wear else remaining


def packing_list(outfits) -> list[dict]:
    packing = {}
    for outfit in outfits:
        for entry in outfit.items:
            key = str(entry.item_id)
            if key not in packing:
                packing[key] = {"item_id": key, "name": entry.item.name, "count": 1, "days_worn": 0}
            packing[key]["days_worn"] += 1
    return list(packing.values())


async def repack(db: AsyncSession, trip: Trip) -> None:
    """Work the packing list out again from the days that still hold an outfit."""
    planned = []
    for day in trip.days:
        if not day.get("outfit_id"):
            continue
        suggestion = (
            await db.get(OutfitSuggestion, UUID(day["suggestion_id"]))
            if day.get("suggestion_id")
            else None
        )
        if suggestion is not None:
            ids = [UUID(item["item_id"]) for item in suggestion.proposed_items]
        else:
            ids = list(
                await db.scalars(
                    select(OutfitItem.item_id)
                    .where(OutfitItem.outfit_id == UUID(day["outfit_id"]))
                    .order_by(OutfitItem.position)
                )
            )
        items = {
            item.id: item
            for item in await db.scalars(select(ClothingItem).where(ClothingItem.id.in_(ids)))
        }
        entries = [SimpleNamespace(item_id=one, item=items[one]) for one in ids if one in items]
        planned.append(SimpleNamespace(items=entries))
    trip.packing = packing_list(planned)


class TripWeather:
    def __init__(self):
        self.weather = WeatherService()

    async def for_dates(
        self, destination: str, dates: list[date], *, active_hours=(10, 18)
    ) -> list[tuple[WeatherData, str]]:
        location = await self.weather.geocode_location_name(destination)
        if location is None:
            raise ValueError("Destination not found")
        try:
            return await self._for_location(location, dates, active_hours)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError) as error:
            raise WeatherServiceError("Invalid trip weather response") from error

    async def _for_location(self, location, dates, active_hours):
        latitude, longitude, _ = location
        start_hour, end_hour = active_hours
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            response = await client.get(
                f"{self.weather.base_url}/forecast",
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "timezone": "auto",
                    "forecast_days": 16,
                    "hourly": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation_probability,wind_speed_10m,weather_code",
                },
            )
            response.raise_for_status()
            hourly = response.json()["hourly"]
            fields = (
                "temperature_2m",
                "apparent_temperature",
                "relative_humidity_2m",
                "precipitation_probability",
                "wind_speed_10m",
                "weather_code",
            )
            series = [hourly[field] for field in fields]
            if not isinstance(hourly["time"], list):
                raise ValueError("Invalid forecast times")
            for slot in hourly["time"]:
                datetime.fromisoformat(slot)
            normals = None
            results = []
            for day in dates:
                indices = [
                    index
                    for index, slot in enumerate(hourly["time"])
                    if slot[:10] == day.isoformat()
                    and start_hour <= datetime.fromisoformat(slot).hour <= end_hour
                ]
                if (
                    len(indices) == end_hour - start_hour + 1
                    and all(
                        isinstance(values, list)
                        and index < len(values)
                        and isinstance(values[index], (int, float))
                        and not isinstance(values[index], bool)
                        and isfinite(values[index])
                        for values in series
                        for index in indices
                    )
                    and all(
                        0 <= hourly[field][index] <= 100
                        for field in ("relative_humidity_2m", "precipitation_probability")
                        for index in indices
                    )
                    and all(
                        hourly["wind_speed_10m"][index] >= 0
                        and hourly["weather_code"][index] in range(100)
                        for index in indices
                    )
                ):
                    temps = [hourly["temperature_2m"][index] for index in indices]
                    code = max(hourly["weather_code"][index] for index in indices)
                    data = WeatherData(
                        temperature=mean(temps),
                        feels_like=mean(hourly["apparent_temperature"][index] for index in indices),
                        window_temperature=mean(temps),
                        window_feels_like=mean(
                            hourly["apparent_temperature"][index] for index in indices
                        ),
                        humidity=round(
                            mean(hourly["relative_humidity_2m"][index] for index in indices)
                        ),
                        precipitation_chance=max(
                            hourly["precipitation_probability"][index] for index in indices
                        ),
                        precipitation_mm=0,
                        wind_speed=max(hourly["wind_speed_10m"][index] for index in indices),
                        condition=self.weather._interpret_weather_code(code),
                        condition_code=code,
                        is_day=True,
                        uv_index=0,
                        timestamp=datetime.combine(day, datetime.min.time()),
                        window_min=min(temps),
                        window_max=max(temps),
                        window_start_hour=start_hour,
                        window_end_hour=end_hour,
                    )
                    results.append((data, "forecast"))
                else:
                    if normals is None:
                        response = await client.get(
                            "https://archive-api.open-meteo.com/v1/archive",
                            params={
                                "latitude": latitude,
                                "longitude": longitude,
                                "timezone": "auto",
                                "start_date": "1991-01-01",
                                "end_date": "2020-12-31",
                                "daily": "temperature_2m_min,temperature_2m_max",
                                "models": "era5",
                            },
                        )
                        response.raise_for_status()
                        normals = response.json()["daily"]
                    results.append(
                        (self.climate_normal(day, normals, active_hours=active_hours), "climate")
                    )
        return results

    @staticmethod
    def climate_normal(day: date, daily: dict, *, active_hours=(10, 18)) -> WeatherData:
        if not isinstance(daily["time"], list) or any(
            not isinstance(daily[field], list) or len(daily[field]) != len(daily["time"])
            for field in ("temperature_2m_min", "temperature_2m_max")
        ):
            raise WeatherServiceError("Invalid climate response")
        for slot in daily["time"]:
            date.fromisoformat(slot)
        indices = [
            index
            for index, slot in enumerate(daily["time"])
            if slot[5:] == day.strftime("%m-%d")
            and all(
                isinstance(daily[field][index], (int, float)) and isfinite(daily[field][index])
                for field in ("temperature_2m_min", "temperature_2m_max")
            )
        ]
        if not indices:
            raise WeatherServiceError("Climate normals unavailable")
        low = mean(daily["temperature_2m_min"][index] for index in indices)
        high = mean(daily["temperature_2m_max"][index] for index in indices)
        return WeatherData(
            temperature=(low + high) / 2,
            feels_like=(low + high) / 2,
            humidity=50,
            precipitation_chance=0,
            precipitation_mm=0,
            wind_speed=0,
            condition="climate normal",
            condition_code=0,
            is_day=True,
            uv_index=0,
            timestamp=datetime.combine(day, datetime.min.time()),
            window_min=low,
            window_max=high,
            window_start_hour=active_hours[0],
            window_end_hour=active_hours[1],
        )


class TripOverlapError(ValueError):
    pass


class TripService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def delete(self, user: User, trip_id: UUID) -> bool:
        """Remove this trip's suggestions and unused outfits in one transaction."""
        deleted_outfits = []
        try:
            wear = WearService(self.db)
            await wear.begin(user)
            user_id = user.id
            trip = await self.db.scalar(
                select(Trip).where(Trip.id == trip_id, Trip.user_id == user_id).with_for_update()
            )
            if trip is None:
                return False
            for offset in range((trip.end_date - trip.start_date).days + 1):
                await wear.lock_day(user_id, trip.start_date + timedelta(days=offset))
            suggestion_ids = trip_day_ids(trip.days, "suggestion_id")
            departing_ids = trip_day_ids(trip.days, "outfit_id", "legacy_outfit_id")
            adopted_dates = {
                (outfit_id, day.get("date"))
                for day in (trip.days if isinstance(trip.days, list) else [])
                if isinstance(day, dict)
                and not day.get("legacy_outfit_id")
                and isinstance(day.get("date"), str)
                for outfit_id in trip_day_ids([day], "outfit_id")
            }
            adopted_ids = {outfit_id for outfit_id, _ in adopted_dates}
            removed_suggestions = await self.db.scalars(
                delete(OutfitSuggestion)
                .where(
                    OutfitSuggestion.id.in_(suggestion_ids),
                    OutfitSuggestion.user_id == user_id,
                    # A pairing lives on the Pairings page too, so the trip does not take it.
                    OutfitSuggestion.origin != "pairing",
                )
                .returning(OutfitSuggestion.outfit_id)
            )
            outfit_ids = departing_ids.union(removed_suggestions)
            other_trips = list(
                await self.db.scalars(
                    select(Trip)
                    .where(Trip.user_id == user_id, Trip.id != trip.id)
                    .execution_options(populate_existing=True)
                )
            )
            for other_trip in other_trips:
                outfit_ids -= trip_day_ids(other_trip.days, "outfit_id", "legacy_outfit_id")
            remaining_dates = select(OutfitSuggestion.suggested_for).where(
                OutfitSuggestion.user_id == user_id, OutfitSuggestion.outfit_id.in_(adopted_ids)
            )
            heir_ids = select(Outfit.id).where(
                Outfit.user_id == user_id,
                Outfit.id.not_in(departing_ids),
                Outfit.identity_key.is_(None),
                Outfit.scheduled_for.in_(remaining_dates),
                Outfit.source.in_((OutfitSource.scheduled, OutfitSource.on_demand)),
                ~PAIRING_SOURCE_CLAUSE,
                Outfit.cloned_from_outfit_id.is_(None),
                Outfit.replaces_outfit_id.is_(None),
            )
            outfits = list(
                await self.db.scalars(
                    select(Outfit)
                    .where(
                        Outfit.user_id == user_id,
                        or_(Outfit.id.in_(outfit_ids | adopted_ids), Outfit.id.in_(heir_ids)),
                    )
                    .order_by(Outfit.id)
                    .with_for_update()
                    .options(selectinload(Outfit.items))
                    .execution_options(populate_existing=True)
                )
            )
            heirs = sorted(
                (outfit for outfit in outfits if outfit.id not in departing_ids),
                key=lambda outfit: (outfit.created_at, outfit.id),
            )
            suggestions = SuggestionService(self.db)
            for outfit in sorted(outfits, key=lambda outfit: outfit.id not in adopted_ids):
                if outfit.id not in outfit_ids | adopted_ids:
                    continue
                if await self._has_independent_outfit_references(outfit):
                    continue
                remaining = list(
                    await self.db.scalars(
                        select(OutfitSuggestion).where(OutfitSuggestion.outfit_id == outfit.id)
                    )
                )
                if remaining:
                    if (
                        outfit.scheduled_for is None
                        or (outfit.id, outfit.scheduled_for.isoformat()) not in adopted_dates
                        or not await self._move_adopted_outfit(
                            outfit, remaining, heirs, other_trips
                        )
                    ):
                        continue
                elif outfit.id not in outfit_ids:
                    continue
                try:
                    await suggestions.delete_outfit(outfit)
                except OutfitHasWearsError:
                    if remaining:
                        raise
                    continue
                deleted_outfits.append(outfit)
            await self.db.delete(trip)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
        for outfit in deleted_outfits:
            InspirationService(self.db).cleanup_image(outfit)
        return True

    async def _move_adopted_outfit(
        self,
        outfit: Outfit,
        remaining: list[OutfitSuggestion],
        heirs: list[Outfit],
        other_trips: list[Trip],
    ) -> bool:
        key = outfit.identity_key
        if not key or key == str(outfit.id):
            return False
        if any(
            suggestion.user_id != outfit.user_id or suggestion.suggested_for == outfit.scheduled_for
            for suggestion in remaining
        ):
            return False
        references = []
        for trip in other_trips:
            if outfit.id in trip_day_ids(trip.days, "legacy_outfit_id"):
                return False
            if outfit.id not in trip_day_ids(trip.days, "outfit_id"):
                continue
            if any(
                outfit.id in trip_day_ids([day], "outfit_id")
                and not trip_day_ids([day], "legacy_outfit_id")
                for day in trip.days
            ):
                return False
            references.append(trip)

        pieces_by_date = {
            (suggestion.suggested_for, frozenset(proposed_ids(suggestion)))
            for suggestion in remaining
        }
        heir = next(
            (
                candidate
                for candidate in heirs
                if candidate.identity_key is None
                and candidate.source in (OutfitSource.scheduled, OutfitSource.on_demand)
                and candidate.cloned_from_outfit_id is None
                and candidate.replaces_outfit_id is None
                and candidate.items
                and (
                    candidate.scheduled_for,
                    frozenset(str(item.item_id) for item in candidate.items),
                )
                in pieces_by_date
            ),
            None,
        )
        if (
            heir is None
            or await SuggestionService(self.db).identity_key_for_items(
                heir.user_id, [item.item_id for item in heir.items], heir.id
            )
            != key
        ):
            return False

        outfit.identity_key = None
        await self.db.flush()
        heir.identity_key = key
        for suggestion in remaining:
            suggestion.outfit_id = heir.id
        for trip in references:
            days = []
            for day in trip.days:
                if outfit.id in trip_day_ids([day], "outfit_id"):
                    day = {**day, "outfit_id": str(heir.id)}
                    if heir.id in trip_day_ids([day], "legacy_outfit_id"):
                        del day["legacy_outfit_id"]
                days.append(day)
            trip.days = days
        await self.db.flush()
        return True

    async def _has_independent_outfit_references(self, outfit: Outfit) -> bool:
        if (
            outfit.saved_at is not None
            or outfit.rating is not None
            or outfit.rated_at is not None
            or outfit.never_at is not None
            or outfit.status == OutfitStatus.accepted
            or outfit.source in (OutfitSource.manual, OutfitSource.external, OutfitSource.pairing)
            or outfit.selfie_paths
            or outfit.name
            or outfit.notes
        ):
            return True
        return await is_referenced(
            self.db,
            OUTFIT_REFERENCES,
            outfit.id,
            select(UserFeedback.id).where(
                UserFeedback.outfit_id == outfit.id,
                or_(
                    UserFeedback.worn_at.is_not(None),
                    UserFeedback.accepted.is_(True),
                    UserFeedback.comment.is_not(None),
                    UserFeedback.actually_worn.is_(True),
                    UserFeedback.rating.is_not(None),
                    UserFeedback.comfort_rating.is_not(None),
                    UserFeedback.style_rating.is_not(None),
                ),
            ),
        )

    async def _check_overlap(self, session, user_id, request):
        if await session.scalar(
            select(Trip.id)
            .where(
                Trip.user_id == user_id,
                Trip.start_date <= request.end_date,
                Trip.end_date >= request.start_date,
            )
            .limit(1)
        ):
            raise TripOverlapError("Trip dates overlap")

    async def plan(self, user, request) -> Trip:
        require_internal_ai("text")
        if request.start_date < get_user_today(user):
            raise ValueError("Departure must be today or later")
        await self._check_overlap(self.db, user.id, request)
        dates = [
            request.start_date + timedelta(days=offset)
            for offset in range((request.end_date - request.start_date).days + 1)
        ]
        preferences = await PreferenceService(self.db).get_preferences(user.id)
        laundry_modes = preferences.laundry_modes if preferences else None
        weather = await TripWeather().for_dates(
            request.destination, dates, active_hours=wearing_hours(preferences, fallback=(10, 18))
        )
        connection = await self.db.connection()
        try:
            async with AsyncSession(
                bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
            ) as planning:
                service = RecommendationService(planning)
                service.telemetry_feature = "trip_suggestion"
                wardrobe = list(
                    (
                        await planning.execute(
                            select(ClothingItem).where(
                                ClothingItem.user_id == user.id, owned_item()
                            )
                        )
                    ).scalars()
                )
                uses = Counter()
                outfits = []
                for index, day in enumerate(dates):
                    excluded = [
                        item.id
                        for item in wardrobe
                        if item.needs_wash or uses[item.id] >= reuse_limit(item, laundry_modes)
                    ]
                    generated = await service.generate_recommendations(
                        user=user,
                        occasion=request.occasions[index % len(request.occasions)],
                        weather_override=weather[index][0],
                        exclude_items=excluded,
                        time_of_day=TimeOfDay.full_day,
                        single_outfit=True,
                        count=1,
                        scheduled_date=day,
                        origin=None,
                        check_eligibility=True,
                        planned=[
                            frozenset(entry.item_id for entry in chosen.items) for chosen in outfits
                        ],
                    )
                    outfit = generated[0]
                    types = {
                        entry.item_id: (entry.item.type or "").lower() for entry in outfit.items
                    }
                    if not BODY_SLOTS <= covered_body_slots(list(types), types):
                        raise ValueError("Not enough clothes for a complete trip")
                    if any(
                        entry.item_id in excluded
                        or uses[entry.item_id] >= reuse_limit(entry.item, laundry_modes)
                        for entry in outfit.items
                    ):
                        raise ValueError("Outfit exceeds trip reuse limits")
                    if any(kind in NEEDS_BASE_TOP_TYPES for kind in types.values()) and not any(
                        (
                            (entry.item.type or "").lower() in BASE_UNDER_LAYER_TYPES
                            and (entry.item.subtype or "").lower() not in OVER_LAYER_SUBTYPES
                        )
                        or ITEM_ROLE.get((entry.item.type or "").lower()) == "full_body"
                        for entry in outfit.items
                    ):
                        raise ValueError("Not enough clothes for a complete trip")
                    uses.update(types.keys())
                    outfits.append(outfit)
                await WearService(planning).begin(user)
                await self._check_overlap(planning, user.id, request)
                suggestions = SuggestionService(planning)
                days = []
                offered = []
                for day, outfit, (day_weather, weather_source) in zip(
                    dates, outfits, weather, strict=True
                ):
                    day_plan = {
                        "date": day.isoformat(),
                        "weather_source": weather_source,
                        "low": day_weather.window_min,
                        "high": day_weather.window_max,
                    }
                    days.append(day_plan)
                    # Asked again under the lock: Never can be pressed while the days generate.
                    if await suggestions.never_outfit(
                        user.id, [entry.item_id for entry in outfit.items]
                    ):
                        continue
                    offered.append(outfit)
                    suggestion = await suggestions.record(
                        user,
                        [
                            {
                                "item_id": str(entry.item_id),
                                "layer_type": entry.layer_type,
                                "position": entry.position,
                            }
                            for entry in outfit.items
                        ],
                        origin="on_demand",
                        suggested_for=day,
                        weather=own_text(outfit).weather,
                        occasion=outfit.occasion,
                        reasoning=own_text(outfit).reasoning,
                        ai_raw_response=outfit.ai_raw_response,
                    )
                    day_plan["outfit_id"] = str(suggestion.outfit_id)
                    day_plan["suggestion_id"] = str(suggestion.id)
                trip = Trip(
                    user_id=user.id,
                    destination=request.destination,
                    start_date=request.start_date,
                    end_date=request.end_date,
                    occasions=request.occasions,
                    days=days,
                    packing=packing_list(offered),
                )
                planning.add(trip)
                await planning.commit()
            await self.db.commit()
            return trip
        except Exception:
            await self.db.rollback()
            raise
