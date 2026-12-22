import enum
import uuid
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    and_,
    event,
    func,
    inspect,
    or_,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.item import ClothingItem
    from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
    from app.models.user import User


class OutfitStatus(enum.StrEnum):
    pending = "pending"
    sent = "sent"
    viewed = "viewed"
    accepted = "accepted"
    rejected = "rejected"
    skipped = "skipped"
    expired = "expired"


# Statuses the day view still offers; rejected, skipped and expired options are gone from it.
LIVE_OUTFIT_STATUSES = (
    OutfitStatus.pending,
    OutfitStatus.sent,
    OutfitStatus.viewed,
    OutfitStatus.accepted,
)


class TimeOfDay(enum.StrEnum):
    morning = "morning"
    afternoon = "afternoon"
    evening = "evening"
    night = "night"
    full_day = "full day"


class OutfitSource(enum.StrEnum):
    scheduled = "scheduled"
    on_demand = "on_demand"
    manual = "manual"
    pairing = "pairing"
    external = "external"


class Outfit(Base):
    __tablename__ = "outfits"
    __table_args__ = (
        CheckConstraint(
            "card_image_choice IN ('automatic', 'photo', 'preview')",
            name="ck_outfit_card_image_choice",
        ),
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_outfits_rating"),
        Index("uq_outfits_user_identity_key", "user_id", "identity_key", unique=True),
    )

    selfie_paths: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    rated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    never_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    identity_key: Mapped[str] = mapped_column(Text)
    image_path: Mapped[str | None] = mapped_column(Text)
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    card_image_choice: Mapped[str] = mapped_column(
        Text, default="automatic", server_default="automatic"
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    # Context
    weather_data: Mapped[dict | None] = mapped_column(JSONB)
    occasion: Mapped[str] = mapped_column(String(50), nullable=False)
    scheduled_for: Mapped[date | None] = mapped_column(Date, nullable=True)

    # AI output
    reasoning: Mapped[str | None] = mapped_column(Text)
    style_notes: Mapped[str | None] = mapped_column(Text)
    ai_raw_response: Mapped[dict | None] = mapped_column(JSONB)

    # Authoring attributes
    season: Mapped[str | None] = mapped_column(String(20), nullable=True)
    formality: Mapped[str | None] = mapped_column(String(50), nullable=True)
    palette: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Status
    status: Mapped[OutfitStatus] = mapped_column(
        Enum(OutfitStatus, name="outfit_status", create_type=False),
        default=OutfitStatus.pending,
    )
    source: Mapped[OutfitSource] = mapped_column(
        Enum(OutfitSource, name="outfit_source", create_type=False),
        default=OutfitSource.scheduled,
    )

    # Source item for pairings
    source_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("clothing_items.id", ondelete="SET NULL"),
        nullable=True,
    )

    name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    replaces_outfit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("outfits.id", ondelete="SET NULL"),
        nullable=True,
    )

    cloned_from_outfit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("outfits.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Timestamps
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="outfits")
    wears: Mapped[list["OutfitWear"]] = relationship(back_populates="outfit", passive_deletes="all")
    suggestions: Mapped[list["OutfitSuggestion"]] = relationship(
        back_populates="outfit", passive_deletes="all"
    )
    photos: Mapped[list["OutfitPhoto"]] = relationship(
        back_populates="outfit", passive_deletes="all"
    )
    items: Mapped[list["OutfitItem"]] = relationship(
        "OutfitItem", back_populates="outfit", cascade="all, delete-orphan"
    )
    feedback: Mapped[Optional["UserFeedback"]] = relationship(
        "UserFeedback", back_populates="outfit", uselist=False, cascade="all, delete-orphan"
    )
    family_ratings: Mapped[list["FamilyOutfitRating"]] = relationship(
        "FamilyOutfitRating", back_populates="outfit", cascade="all, delete-orphan"
    )
    source_item: Mapped[Optional["ClothingItem"]] = relationship(
        "ClothingItem", foreign_keys=[source_item_id]
    )
    replaces: Mapped[Optional["Outfit"]] = relationship(
        "Outfit",
        foreign_keys=[replaces_outfit_id],
        remote_side="Outfit.id",
        post_update=True,
    )
    cloned_from: Mapped[Optional["Outfit"]] = relationship(
        "Outfit",
        foreign_keys=[cloned_from_outfit_id],
        remote_side="Outfit.id",
        post_update=True,
    )


class OutfitItem(Base):
    __tablename__ = "outfit_items"

    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outfits.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clothing_items.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    layer_type: Mapped[str | None] = mapped_column(String(20))

    # Relationships
    outfit: Mapped["Outfit"] = relationship("Outfit", back_populates="items")
    item: Mapped["ClothingItem"] = relationship("ClothingItem")


class UserFeedback(Base):
    __tablename__ = "user_feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("outfits.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    accepted: Mapped[bool | None] = mapped_column(Boolean)
    rating: Mapped[int | None] = mapped_column(Integer)
    comfort_rating: Mapped[int | None] = mapped_column(Integer)
    style_rating: Mapped[int | None] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text)
    comment_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    worn_at: Mapped[date | None] = mapped_column(Date)
    worn_with_modifications: Mapped[bool] = mapped_column(Boolean, default=False)
    modification_notes: Mapped[str | None] = mapped_column(Text)

    # Tracking what user actually wore
    actually_worn: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    wore_instead_items: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )  # List of item UUIDs worn instead

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Relationship
    outfit: Mapped["Outfit"] = relationship("Outfit", back_populates="feedback")


class FamilyOutfitRating(Base):
    __tablename__ = "family_outfit_ratings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outfits.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    outfit: Mapped["Outfit"] = relationship("Outfit", back_populates="family_ratings")
    user: Mapped["User"] = relationship("User")


@event.listens_for(UserFeedback, "before_insert")
@event.listens_for(UserFeedback, "before_update")
def _update_comment_timestamp(_mapper, _connection, feedback: UserFeedback) -> None:
    if inspect(feedback).attrs.comment.history.has_changes():
        feedback.comment_updated_at = (
            datetime.now(UTC) if feedback.comment and feedback.comment.strip() else None
        )


# A pairing is an internally-generated row, or an externally-authored one carrying the
# server-set "pairing" occasion (external rows with any other occasion are suggestions).
# Keyed on occasion rather than source_item_id because that column is ON DELETE SET NULL:
# hard-deleting the source item must not silently reclassify the row as a suggestion.
# "pairing" is absent from the occasion vocabulary, so an authoring client cannot forge it.
PAIRING_OCCASION = "pairing"

PAIRING_SOURCE_CLAUSE = or_(
    Outfit.source == OutfitSource.pairing,
    and_(Outfit.source == OutfitSource.external, Outfit.occasion == PAIRING_OCCASION),
)
