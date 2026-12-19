"""Link a wear to the original suggestion of a counting swap."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "ac1070000002"
down_revision = "ac1070000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("outfit_wears", sa.Column("swapped_suggestion_id", UUID(), nullable=True))
    op.create_foreign_key(
        "fk_outfit_wears_swapped_suggestion_id",
        "outfit_wears",
        "outfit_suggestions",
        ["swapped_suggestion_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_outfit_wears_swapped_suggestion_id", "outfit_wears", ["swapped_suggestion_id"]
    )
    op.create_check_constraint(
        "ck_outfit_wears_distinct_suggestions",
        "outfit_wears",
        "swapped_suggestion_id <> suggestion_id",
    )


def downgrade() -> None:
    op.drop_constraint("ck_outfit_wears_distinct_suggestions", "outfit_wears", type_="check")
    op.drop_index("ix_outfit_wears_swapped_suggestion_id", table_name="outfit_wears")
    op.drop_constraint("fk_outfit_wears_swapped_suggestion_id", "outfit_wears", type_="foreignkey")
    op.drop_column("outfit_wears", "swapped_suggestion_id")
