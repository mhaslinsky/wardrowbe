from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.family import FamilyRole
from app.schemas.email import EmailAddress
from app.schemas.outfit_record import OutfitPhotoResponse, WornItemResponse
from app.schemas.text import SingleLineName
from app.utils.scales import RATING_MAX, RATING_MIN


class FamilyMember(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    email: str
    avatar_url: str | None = None
    role: FamilyRole
    created_at: datetime


class PendingInvite(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    created_at: datetime
    expires_at: datetime


class FamilyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    invite_code: str
    members: list[FamilyMember] = []
    pending_invites: list[PendingInvite] = []
    created_at: datetime


class FamilyCreate(BaseModel):
    name: SingleLineName = Field(..., min_length=1, max_length=100)


class FamilyUpdate(BaseModel):
    name: SingleLineName | None = Field(None, min_length=1, max_length=100)


class FamilyCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    invite_code: str
    role: FamilyRole = FamilyRole.admin


class JoinFamilyRequest(BaseModel):
    invite_code: str = Field(..., min_length=1, max_length=20)


class JoinByTokenRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=100)


class JoinFamilyResponse(BaseModel):
    family_id: UUID
    family_name: str
    role: FamilyRole = FamilyRole.member


class InviteMemberRequest(BaseModel):
    email: EmailAddress
    role: FamilyRole = FamilyRole.member


class InviteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    expires_at: datetime
    # False when SMTP is unconfigured or the send failed, so the inviter knows to share the code.
    email_sent: bool


class InviteCodeResponse(BaseModel):
    invite_code: str


class UpdateMemberRoleRequest(BaseModel):
    role: FamilyRole


class MessageResponse(BaseModel):
    message: str


class FamilyRatingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=RATING_MIN, le=RATING_MAX)
    comment: str | None = Field(None, max_length=500)


class FamilyOutfitRatingResponse(BaseModel):
    id: UUID
    user_id: UUID
    user_display_name: str
    user_avatar_url: str | None = None
    rating: int
    comment: str | None = None
    created_at: datetime
    updated_at: datetime


class FamilyFeedEntry(BaseModel):
    wear_id: UUID
    outfit_id: UUID
    local_date: date
    name: str | None = None
    occasion: str | None = None
    items: list[WornItemResponse]
    photos: list[OutfitPhotoResponse]
    family_ratings: list[FamilyOutfitRatingResponse]
    family_rating_average: float | None = None


class FamilyFeedPage(BaseModel):
    entries: list[FamilyFeedEntry]
    total: int
    page: int
    page_size: int
    has_more: bool
