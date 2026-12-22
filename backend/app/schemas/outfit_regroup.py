from datetime import date
from uuid import UUID

from pydantic import BaseModel

from app.schemas.preference import OutfitIdentityTypes
from app.services.outfit_regroup_plan import RegroupPlan


class RegroupRequest(BaseModel):
    outfit_identity_types: OutfitIdentityTypes


class RegroupApply(RegroupRequest):
    token: str


class RegroupOutfit(BaseModel):
    id: UUID
    name: str | None
    item_ids: list[UUID]


class RegroupMerge(BaseModel):
    outfit_id: UUID
    # The survivor first.
    outfits: list[RegroupOutfit]


class RegroupSplit(BaseModel):
    outfit_id: UUID
    name: str | None
    # None when the split makes a new outfit.
    target_outfit_id: UUID | None
    item_ids: list[UUID]
    wear_ids: list[UUID]


class LostRating(BaseModel):
    outfit_id: UUID
    rating: int


class LostNotes(BaseModel):
    outfit_id: UUID
    notes: str


class LostFamilyRating(LostRating):
    user_id: UUID


class RegroupLosses(BaseModel):
    ratings: list[LostRating]
    notes: list[LostNotes]
    never_marks: list[UUID]
    family_ratings: list[LostFamilyRating]
    same_day_wears: list[date]


class RegroupReport(BaseModel):
    token: str
    merges: list[RegroupMerge]
    splits: list[RegroupSplit]
    lost: RegroupLosses

    @classmethod
    def of(cls, plan: RegroupPlan, settings: dict[str, bool]) -> "RegroupReport":
        merges = [
            RegroupMerge(
                outfit_id=group.outfit_ids[0],
                outfits=[
                    RegroupOutfit(id=one, name=plan.names[one], item_ids=plan.pieces[one])
                    for one in group.outfit_ids
                ],
            )
            for group in plan.groups
            if len(group.outfit_ids) > 1
        ]
        survivors = {group.key: group.outfit_ids[0] for group in plan.groups if group.outfit_ids}
        splits = [
            RegroupSplit(
                outfit_id=move.source_id,
                name=plan.names[move.source_id],
                target_outfit_id=survivors.get(move.key),
                item_ids=move.item_ids,
                wear_ids=move.wear_ids,
            )
            for move in plan.moves
        ]
        return cls(
            token=plan.token(settings),
            merges=merges,
            splits=splits,
            lost=RegroupLosses.model_validate(plan.lost, from_attributes=True),
        )
