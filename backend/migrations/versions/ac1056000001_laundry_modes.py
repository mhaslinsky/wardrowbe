"""Add per-type laundry modes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "ac1056000001"
down_revision = "b8e2f4a6c1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_preferences", sa.Column("laundry_modes", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("user_preferences", "laundry_modes")
