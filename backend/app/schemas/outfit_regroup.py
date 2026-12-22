from datetime import date as date_type
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, field_validator

from app.schemas.preference import OutfitIdentityTypes
from app.services.outfit_identity import minimum_counting_types
from app.services.outfit_regroup_plan import RegroupPlan


class RegroupRequest(BaseModel):
    outfit_identity_types: OutfitIdentityTypes

    @field_validator("outfit_identity_types")
    @classmethod
    def keeps_the_minimum(cls, values: dict[str, bool]) -> dict[str, bool]:
        minimum = minimum_counting_types()
        refused = sorted(kind for kind, counts in values.items() if kind in minimum and not counts)
        if refused:
            raise ValueError(f"These types always count: {', '.join(refused)}")
        return values


class RegroupApply(RegroupRequest):
    token: str


class RegroupOutfit(BaseModel):
    id: UUID
    name: str | None
    item_ids: list[UUID]


class MovedWears(BaseModel):
    from_outfit_id: UUID
    wear_ids: list[UUID]


class RegroupResult(BaseModel):
    # None when it is a new outfit.
    outfit_id: UUID | None
    item_ids: list[UUID]
    occasion: str
    rating: int | None
    never_at: datetime | None
    # The surviving outfit first.
    made_of: list[RegroupOutfit]
    wears_moved_in: list[MovedWears]


class LostRating(BaseModel):
    outfit_id: UUID
    rating: int


class LostNotes(BaseModel):
    outfit_id: UUID
    notes: str


class LostFamilyRating(LostRating):
    user_id: UUID


class SharedDay(BaseModel):
    # None when it is a new outfit.
    outfit_id: UUID | None
    # Tells new outfits apart.
    item_ids: list[UUID]
    date: date_type


class RegroupLosses(BaseModel):
    ratings: list[LostRating]
    notes: list[LostNotes]
    never_marks: list[UUID]
    family_ratings: list[LostFamilyRating]
    same_day_wears: list[SharedDay]
    gained_ratings: list[LostRating]
    gained_never_marks: list[UUID]


class RegroupReport(BaseModel):
    token: str
    # Every outfit made of two or more outfits, or of wears moved from another.
    results: list[RegroupResult]
    lost: RegroupLosses

    @classmethod
    def of(cls, plan: RegroupPlan, settings: dict[str, bool]) -> "RegroupReport":
        results = []
        for result in plan.results:
            if not (result.moves or len(result.made_of) > 1):
                continue
            moved = []
            for index in result.moves:
                move = plan.moves[index]
                remaining = [one for one in move.wear_ids if one in result.moved_wear_ids]
                # A source is named also when all its wears became part of another one.
                moved.append(MovedWears(from_outfit_id=move.source_id, wear_ids=remaining))
            results.append(
                RegroupResult(
                    outfit_id=result.outfit_id,
                    item_ids=result.item_ids,
                    occasion=result.occasion,
                    rating=result.rating,
                    never_at=result.never_at,
                    made_of=[
                        RegroupOutfit(id=one, name=plan.names[one], item_ids=plan.pieces[one])
                        for one in result.made_of
                    ],
                    wears_moved_in=moved,
                )
            )
        return cls(
            token=plan.token(settings),
            results=results,
            lost=RegroupLosses.model_validate(plan.lost, from_attributes=True),
        )
