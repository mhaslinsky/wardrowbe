"""Let a transaction keep updated_at without disabling the trigger.

Disabling the trigger takes a lock that blocks every write to the table until the commit,
and two transactions that already hold write locks deadlock on it (WAR-253).

Revision ID: ac1075000001
Revises: ac1070000002
"""

from alembic import op

revision = "ac1075000001"
down_revision = "ac1070000002"
branch_labels = None
depends_on = None


def _replace(body: str) -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION update_updated_at_column()
        RETURNS TRIGGER AS $$
        BEGIN
            {body}
            RETURN NEW;
        END;
        $$ language 'plpgsql';
        """
    )


def upgrade() -> None:
    _replace(
        """IF coalesce(current_setting('wardrowbe.keep_updated_at', true), '') <> 'on' THEN
                NEW.updated_at = NOW();
            END IF;"""
    )


def downgrade() -> None:
    _replace("NEW.updated_at = NOW();")
