import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing_extensions import TypedDict

from app.database import Base
from app.models.outfit import PAIRING_OCCASION

if TYPE_CHECKING:
    from app.models.outfit import Outfit


class ProposedItem(TypedDict):
    """An ordered proposal entry whose item ID can outlive the clothing item."""

    item_id: str
    layer_type: str | None
    position: int


class OutfitSuggestion(Base):
    __tablename__ = "outfit_suggestions"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="pk_outfit_suggestions"),
        sa.CheckConstraint(
            "origin IN ('scheduled', 'on_demand', 'pairing', 'external', 'inspiration', 'manual')",
            name="ck_outfit_suggestions_origin",
        ),
        sa.CheckConstraint(
            "status IN ('suggested', 'viewed', 'worn', 'not_today', 'skipped', 'swapped', 'expired')",
            name="ck_outfit_suggestions_status",
        ),
        sa.CheckConstraint(
            "replaces_suggestion_id <> id", name="ck_outfit_suggestions_replaces_suggestion"
        ),
        sa.Index("ix_outfit_suggestions_ai_call_id", "ai_call_id"),
        sa.Index("ix_outfit_suggestions_source_item_id", "source_item_id"),
        sa.Index("ix_outfit_suggestions_replaces_suggestion_id", "replaces_suggestion_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", name="fk_outfit_suggestions_user_id", ondelete="CASCADE"),
    )
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "outfits.id",
            name="fk_outfit_suggestions_outfit_id",
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    suggested_for: Mapped[date] = mapped_column(sa.Date())
    origin: Mapped[str] = mapped_column(sa.String())
    status: Mapped[str] = mapped_column(sa.String(), server_default="suggested")
    proposed_items: Mapped[list[ProposedItem]] = mapped_column(
        JSONB(), server_default=sa.text("'[]'::jsonb")
    )
    weather_data: Mapped[dict | None] = mapped_column(JSONB())
    ai_raw_response: Mapped[dict | None] = mapped_column(JSONB())
    ai_call_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "clothing_items.id", name="fk_outfit_suggestions_source_item_id", ondelete="SET NULL"
        ),
    )
    occasion: Mapped[str | None] = mapped_column(sa.String(50))
    reasoning: Mapped[str | None] = mapped_column(sa.Text())
    dismiss_comment: Mapped[str | None] = mapped_column(sa.Text())
    wore_instead_item_ids: Mapped[list[str] | None] = mapped_column(JSONB())
    sent_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    viewed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    replaces_suggestion_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "outfit_suggestions.id",
            name="fk_outfit_suggestions_replaces_suggestion_id",
            ondelete="SET NULL",
        ),
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )

    outfit: Mapped["Outfit"] = relationship(back_populates="suggestions")

    # A day's plan. A deleted pairing also leaves "manual" rows under the pairing occasion.
    @hybrid_property
    def is_plan(self) -> bool:
        return self.origin == "manual" and self.occasion != PAIRING_OCCASION

    @is_plan.inplace.expression
    @classmethod
    def _is_plan_expression(cls) -> sa.ColumnElement[bool]:
        return sa.and_(cls.origin == "manual", cls.occasion.is_distinct_from(PAIRING_OCCASION))


class OutfitWear(Base):
    __tablename__ = "outfit_wears"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="pk_outfit_wears"),
        sa.CheckConstraint("comfort_rating BETWEEN 1 AND 5", name="ck_outfit_wears_comfort_rating"),
        sa.CheckConstraint("style_rating BETWEEN 1 AND 5", name="ck_outfit_wears_style_rating"),
        sa.CheckConstraint(
            "swapped_suggestion_id <> suggestion_id", name="ck_outfit_wears_distinct_suggestions"
        ),
        sa.UniqueConstraint("outfit_id", "local_date", name="uq_outfit_wears_outfit_id_local_date"),
        sa.Index("ix_outfit_wears_suggestion_id", "suggestion_id"),
        sa.Index("ix_outfit_wears_swapped_suggestion_id", "swapped_suggestion_id"),
        # Legacy data can contain two wears on the same day.
        sa.Index("ix_outfit_wears_user_id_local_date", "user_id", "local_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "outfits.id",
            name="fk_outfit_wears_outfit_id",
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", name="fk_outfit_wears_user_id", ondelete="CASCADE"),
    )
    local_date: Mapped[date] = mapped_column(sa.Date())
    note: Mapped[str | None] = mapped_column(sa.Text())
    modification_notes: Mapped[str | None] = mapped_column(sa.Text())
    worn_with_modifications: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.false())
    comfort_rating: Mapped[int | None] = mapped_column(sa.SmallInteger())
    style_rating: Mapped[int | None] = mapped_column(sa.SmallInteger())
    wore_instead_item_ids: Mapped[list[str] | None] = mapped_column(JSONB())
    suggestion_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "outfit_suggestions.id", name="fk_outfit_wears_suggestion_id", ondelete="SET NULL"
        ),
    )
    swapped_suggestion_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "outfit_suggestions.id",
            name="fk_outfit_wears_swapped_suggestion_id",
            ondelete="SET NULL",
        ),
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )

    outfit: Mapped["Outfit"] = relationship(back_populates="wears")


class OutfitPhoto(Base):
    __tablename__ = "outfit_photos"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="pk_outfit_photos"),
        sa.Index("ix_outfit_photos_outfit_id", "outfit_id"),
        sa.Index("ix_outfit_photos_wear_id", "wear_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey(
            "outfits.id",
            name="fk_outfit_photos_outfit_id",
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", name="fk_outfit_photos_user_id", ondelete="CASCADE"),
    )
    wear_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("outfit_wears.id", name="fk_outfit_photos_wear_id", ondelete="SET NULL"),
    )
    paths: Mapped[dict] = mapped_column(JSONB())
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )

    outfit: Mapped["Outfit"] = relationship(back_populates="photos")


class InspirationImport(Base):
    __tablename__ = "inspiration_imports"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="pk_inspiration_imports"),
        sa.Index("ix_inspiration_imports_user_id", "user_id"),
        sa.Index("ix_inspiration_imports_outfit_id", "outfit_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", name="fk_inspiration_imports_user_id", ondelete="CASCADE"),
    )
    payload: Mapped[dict] = mapped_column(JSONB())
    image_path: Mapped[str | None] = mapped_column(sa.Text())
    outfit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("outfits.id", name="fk_inspiration_imports_outfit_id", ondelete="SET NULL"),
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class OutfitIdMap(Base):
    __tablename__ = "outfit_id_map"
    __table_args__ = (
        sa.PrimaryKeyConstraint("old_outfit_id", name="pk_outfit_id_map"),
        sa.Index("ix_outfit_id_map_new_outfit_id", "new_outfit_id"),
    )

    old_outfit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    new_outfit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", name="fk_outfit_id_map_user_id", ondelete="CASCADE"),
    )
    # Keeps the merged outfit's payload and image_path.
    merged_payload: Mapped[dict | None] = mapped_column(JSONB())
    reason: Mapped[str | None] = mapped_column(sa.String())
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class OutfitMigrationRun(Base):
    __tablename__ = "outfit_migration_runs"
    __table_args__ = (sa.PrimaryKeyConstraint("id", name="pk_outfit_migration_runs"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    started_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    report: Mapped[dict] = mapped_column(JSONB())
