from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.outfit_record import ProposedItem


class SuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    viewed_at: datetime | None
    proposed_items: list[ProposedItem]
