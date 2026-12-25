import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "e327a1b2c3d4"
down_revision = "ac1070000003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "item_reviews",
        sa.Column(
            "item_id",
            UUID(as_uuid=True),
            sa.ForeignKey("clothing_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text()),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("ask_again_on", sa.Date()),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('keep', 'not_logged', 'saving', 'wear_more', 'sell', 'donate')",
            name="ck_item_reviews_outcome",
        ),
        sa.CheckConstraint(
            "reason IS NULL OR (reason IN ('doesnt_fit', 'not_my_style') "
            "AND outcome IN ('keep', 'sell', 'donate'))",
            name="ck_item_reviews_reason",
        ),
        sa.CheckConstraint(
            "(ask_again_on IS NULL) = (outcome IN ('sell', 'donate'))",
            name="ck_item_reviews_ask_again_on",
        ),
    )


def downgrade():
    op.drop_table("item_reviews")
