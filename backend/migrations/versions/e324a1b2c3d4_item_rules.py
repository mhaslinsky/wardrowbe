import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "e324a1b2c3d4"
down_revision = "e327a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "item_rules",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "item_id",
            UUID(as_uuid=True),
            sa.ForeignKey("clothing_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "target_item_id",
            UUID(as_uuid=True),
            sa.ForeignKey("clothing_items.id", ondelete="CASCADE"),
        ),
        sa.Column("target_type", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("kind IN ('with', 'never')", name="ck_item_rules_kind"),
        sa.CheckConstraint(
            "num_nonnulls(target_item_id, target_type) = 1", name="ck_item_rules_one_target"
        ),
        sa.CheckConstraint("target_item_id <> item_id", name="ck_item_rules_not_itself"),
        # Without the kind, so one target cannot have both a "with" and a "never".
        sa.UniqueConstraint("item_id", "target_item_id", name="uq_item_rules_target_item"),
        sa.UniqueConstraint("item_id", "target_type", name="uq_item_rules_target_type"),
    )
    # "Never" holds both ways, so the same pair the other way around is the same rule.
    op.create_index(
        "uq_item_rules_never_pair",
        "item_rules",
        [sa.text("LEAST(item_id, target_item_id)"), sa.text("GREATEST(item_id, target_item_id)")],
        unique=True,
        postgresql_where=sa.text("kind = 'never' AND target_item_id IS NOT NULL"),
    )
    op.create_index("ix_item_rules_target_item_id", "item_rules", ["target_item_id"])


def downgrade():
    op.drop_table("item_rules")
