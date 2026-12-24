from datetime import date, datetime
from datetime import date as Date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.outfit_record import ProposedItem
from app.services.suggestion_service import SuggestionOrigin


class SuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    outfit_id: UUID
    origin: SuggestionOrigin
    suggested_for: date
    occasion: str | None
    status: str
    origin: SuggestionOrigin
    viewed_at: datetime | None
    proposed_items: list[ProposedItem]


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outfit_id: UUID
    date: Date
    # The card being planned: the plan keeps its pieces, not the outfit's stored ones.
    suggestion_id: UUID | None = None


class DismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(None, max_length=1000, description="What was wrong with it")


class SuggestionWearRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_ids: list[UUID] | None = Field(None, min_length=1, max_length=20)


class SuggestionWearResponse(BaseModel):
    outfit_id: UUID
    wear_id: UUID | None
    worn_on: date
    already_logged: bool
    suggestion: SuggestionRead
