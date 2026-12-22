from collections.abc import Mapping
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import bindparam, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit

# The trigger function update_updated_at_column() reads this.
SETTING = "wardrowbe.keep_updated_at"


class KeepUpdatedAtUnsupportedError(RuntimeError):
    pass


async def require_keep_updated_at(session: AsyncSession) -> None:
    """Refuse a trigger function that ignores the setting and would restamp rows in silence."""
    source = await session.scalar(
        text("SELECT prosrc FROM pg_proc WHERE oid = 'update_updated_at_column()'::regprocedure")
    )
    if SETTING not in source:
        raise KeepUpdatedAtUnsupportedError(
            f"update_updated_at_column() does not read {SETTING}; run the database migrations"
        )


@asynccontextmanager
async def keep_updated_at(session: AsyncSession):
    """Run the block's updates without the database trigger stamping updated_at."""
    await require_keep_updated_at(session)
    # Local to the transaction, so a rollback or commit also ends it.
    switch = text(f"SELECT set_config('{SETTING}', :value, true)")
    await session.execute(switch, {"value": "on"})
    try:
        yield
    except BaseException:
        # A failed statement aborts the transaction, and its rollback undoes the setting.
        try:
            await session.execute(switch, {"value": "off"})
        except SQLAlchemyError:
            pass
        raise
    await session.execute(switch, {"value": "off"})


async def update_outfits(session: AsyncSession, column: str, values: Mapping[UUID, object]) -> None:
    """Set one column per outfit without moving updated_at, which later steps order rows by."""
    if not values:
        return
    table = Outfit.__table__
    statement = (
        update(table)
        .where(table.c.id == bindparam("outfit_id"))
        .values({column: bindparam("new_value")})
    )
    async with keep_updated_at(session):
        connection = await session.connection()
        await connection.execute(
            statement.values(updated_at=table.c.updated_at),
            [{"outfit_id": outfit_id, "new_value": value} for outfit_id, value in values.items()],
        )
