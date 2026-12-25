from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from app.models.item_review import REASON_OUTCOMES, ReviewOutcome, ReviewReason
from app.schemas.item import ItemResponse


class ClearOutPiece(BaseModel):
    item: ItemResponse
    added_on: date
    turned_down: int


class ClearOutResponse(BaseModel):
    pieces: list[ClearOutPiece]
    total: int
    log_since: date | None
    days_logged: int


class ClearOutAnswer(BaseModel):
    outcome: ReviewOutcome
    reason: ReviewReason | None = None

    @model_validator(mode="after")
    def _reason_fits_outcome(self) -> "ClearOutAnswer":
        if self.reason and self.outcome not in REASON_OUTCOMES:
            raise ValueError(f"A reason only goes with {', '.join(REASON_OUTCOMES)}")
        return self


class ClearOutAnswerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: UUID
    outcome: ReviewOutcome
    reason: ReviewReason | None
    ask_again_on: date | None
