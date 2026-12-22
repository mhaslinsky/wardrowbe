"""Require an outfit's identity key and make it unique per user."""

import sqlalchemy as sa
from alembic import op

revision = "ac1070000003"
down_revision = "ac1075000001"
branch_labels = None
depends_on = None

LISTED_IDS = 20


def upgrade() -> None:
    _refuse_unready_outfits()
    op.alter_column("outfits", "identity_key", existing_type=sa.Text(), nullable=False)
    op.create_index(
        "uq_outfits_user_identity_key", "outfits", ["user_id", "identity_key"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_outfits_user_identity_key", table_name="outfits")
    op.alter_column("outfits", "identity_key", existing_type=sa.Text(), nullable=True)


def _refuse_unready_outfits() -> None:
    """Fail with counts and IDs only; the outfit migration has to fill the keys first."""
    connection = op.get_bind()
    missing = list(
        connection.scalars(sa.text("SELECT id FROM outfits WHERE identity_key IS NULL ORDER BY id"))
    )
    shared = list(
        connection.scalars(
            sa.text(
                "SELECT id FROM outfits WHERE (user_id, identity_key) IN ("
                "SELECT user_id, identity_key FROM outfits WHERE identity_key IS NOT NULL "
                "GROUP BY user_id, identity_key HAVING count(*) > 1) ORDER BY id"
            )
        )
    )
    if missing or shared:
        listed = ", ".join(str(one) for one in [*missing, *shared][:LISTED_IDS])
        raise RuntimeError(
            f"outfits is not ready: {len(missing)} with no key, {len(shared)} sharing one. "
            f"IDs: {listed}. Run the outfit data migration first "
            "(python -m app.cli.migrate_outfits --apply)."
        )
