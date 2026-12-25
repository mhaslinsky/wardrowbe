from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.utils.garment_vocabulary import TYPES
from app.utils.piece_rules import NEVER, WITH

RuleKind = Literal[WITH, NEVER]


class ItemRuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RuleKind
    target_item_id: UUID | None = None
    target_type: str | None = None

    @field_validator("target_type")
    @classmethod
    def _known_type(cls, value: str | None) -> str | None:
        if value is not None and value not in TYPES:
            raise ValueError("Unknown type")
        return value

    @model_validator(mode="after")
    def _one_target(self) -> "ItemRuleCreate":
        if (self.target_item_id is None) == (self.target_type is None):
            raise ValueError("Choose one piece or one type")
        return self
