"""Add the one-outfit schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "ac1070000001"
down_revision = "ac1056000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outfit_suggestions",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", name="fk_outfit_suggestions_user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "outfit_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "outfits.id",
                name="fk_outfit_suggestions_outfit_id",
                ondelete="NO ACTION",
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=False,
        ),
        sa.Column("suggested_for", sa.Date(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="suggested"),
        sa.Column("proposed_items", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("weather_data", JSONB()),
        sa.Column("ai_raw_response", JSONB()),
        sa.Column("ai_call_id", UUID(as_uuid=True)),
        sa.Column(
            "source_item_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "clothing_items.id",
                name="fk_outfit_suggestions_source_item_id",
                ondelete="SET NULL",
            ),
        ),
        sa.Column("occasion", sa.String(50)),
        sa.Column("reasoning", sa.Text()),
        sa.Column("dismiss_comment", sa.Text()),
        sa.Column("wore_instead_item_ids", JSONB()),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("viewed_at", sa.DateTime(timezone=True)),
        sa.Column("responded_at", sa.DateTime(timezone=True)),
        sa.Column(
            "replaces_suggestion_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "outfit_suggestions.id",
                name="fk_outfit_suggestions_replaces_suggestion_id",
                ondelete="SET NULL",
            ),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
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
    )
    op.create_index("ix_outfit_suggestions_ai_call_id", "outfit_suggestions", ["ai_call_id"])
    op.create_index(
        "ix_outfit_suggestions_source_item_id", "outfit_suggestions", ["source_item_id"]
    )
    op.create_index(
        "ix_outfit_suggestions_replaces_suggestion_id",
        "outfit_suggestions",
        ["replaces_suggestion_id"],
    )

    op.create_table(
        "outfit_wears",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "outfit_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "outfits.id",
                name="fk_outfit_wears_outfit_id",
                ondelete="NO ACTION",
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", name="fk_outfit_wears_user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("modification_notes", sa.Text()),
        sa.Column(
            "worn_with_modifications", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("comfort_rating", sa.SmallInteger()),
        sa.Column("style_rating", sa.SmallInteger()),
        sa.Column("wore_instead_item_ids", JSONB()),
        sa.Column(
            "suggestion_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "outfit_suggestions.id", name="fk_outfit_wears_suggestion_id", ondelete="SET NULL"
            ),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outfit_wears"),
        sa.CheckConstraint("comfort_rating BETWEEN 1 AND 5", name="ck_outfit_wears_comfort_rating"),
        sa.CheckConstraint("style_rating BETWEEN 1 AND 5", name="ck_outfit_wears_style_rating"),
        sa.UniqueConstraint("outfit_id", "local_date", name="uq_outfit_wears_outfit_id_local_date"),
    )
    op.create_index("ix_outfit_wears_suggestion_id", "outfit_wears", ["suggestion_id"])
    op.create_index("ix_outfit_wears_user_id_local_date", "outfit_wears", ["user_id", "local_date"])

    op.create_table(
        "outfit_photos",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "outfit_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "outfits.id",
                name="fk_outfit_photos_outfit_id",
                ondelete="NO ACTION",
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", name="fk_outfit_photos_user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wear_id",
            UUID(as_uuid=True),
            sa.ForeignKey("outfit_wears.id", name="fk_outfit_photos_wear_id", ondelete="SET NULL"),
        ),
        sa.Column("paths", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outfit_photos"),
    )
    op.create_index("ix_outfit_photos_outfit_id", "outfit_photos", ["outfit_id"])
    op.create_index("ix_outfit_photos_wear_id", "outfit_photos", ["wear_id"])

    op.create_table(
        "inspiration_imports",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", name="fk_inspiration_imports_user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("image_path", sa.Text()),
        sa.Column(
            "outfit_id",
            UUID(as_uuid=True),
            sa.ForeignKey(
                "outfits.id", name="fk_inspiration_imports_outfit_id", ondelete="SET NULL"
            ),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name="pk_inspiration_imports"),
    )
    op.create_index("ix_inspiration_imports_user_id", "inspiration_imports", ["user_id"])
    op.create_index("ix_inspiration_imports_outfit_id", "inspiration_imports", ["outfit_id"])

    op.create_table(
        "outfit_id_map",
        sa.Column("old_outfit_id", UUID(as_uuid=True), nullable=False),
        sa.Column("new_outfit_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", name="fk_outfit_id_map_user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("merged_payload", JSONB()),
        sa.Column("reason", sa.String()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("old_outfit_id", name="pk_outfit_id_map"),
    )
    op.create_index("ix_outfit_id_map_new_outfit_id", "outfit_id_map", ["new_outfit_id"])

    op.create_table(
        "outfit_migration_runs",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("report", JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_outfit_migration_runs"),
    )

    op.add_column("outfits", sa.Column("rating", sa.SmallInteger()))
    op.create_check_constraint("ck_outfits_rating", "outfits", "rating BETWEEN 1 AND 5")
    op.add_column("outfits", sa.Column("rated_at", sa.DateTime(timezone=True)))
    op.add_column("outfits", sa.Column("never_at", sa.DateTime(timezone=True)))
    op.add_column("outfits", sa.Column("saved_at", sa.DateTime(timezone=True)))
    op.add_column("outfits", sa.Column("identity_key", sa.Text()))
    op.add_column("outfits", sa.Column("image_path", sa.Text()))
    op.add_column("outfits", sa.Column("source_payload", JSONB()))

    op.add_column("item_history", sa.Column("outfit_wear_id", UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_item_history_outfit_wear_id",
        "item_history",
        "outfit_wears",
        ["outfit_wear_id"],
        ["id"],
        ondelete="NO ACTION",
        deferrable=True,
        initially="DEFERRED",
    )
    op.create_index("ix_item_history_outfit_wear_id", "item_history", ["outfit_wear_id"])

    op.add_column("notifications", sa.Column("suggestion_id", UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_notifications_suggestion_id",
        "notifications",
        "outfit_suggestions",
        ["suggestion_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_notifications_suggestion_id", "notifications", ["suggestion_id"])

    op.add_column("user_preferences", sa.Column("outfit_identity_types", JSONB()))
    op.create_check_constraint(
        "ck_user_preferences_outfit_identity_types",
        "user_preferences",
        "outfit_identity_types IS NULL OR jsonb_typeof(outfit_identity_types) = 'object'",
    )


def downgrade() -> None:
    op.drop_column("item_history", "outfit_wear_id")
    op.drop_column("notifications", "suggestion_id")
    op.drop_column("outfits", "rating")
    op.drop_column("outfits", "rated_at")
    op.drop_column("outfits", "never_at")
    op.drop_column("outfits", "saved_at")
    op.drop_column("outfits", "identity_key")
    op.drop_column("outfits", "image_path")
    op.drop_column("outfits", "source_payload")
    op.drop_column("user_preferences", "outfit_identity_types")

    op.drop_table("outfit_photos")
    op.drop_table("outfit_wears")
    op.drop_table("outfit_suggestions")
    op.drop_table("inspiration_imports")
    op.drop_table("outfit_id_map")
    op.drop_table("outfit_migration_runs")
