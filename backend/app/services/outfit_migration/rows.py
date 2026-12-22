from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import bindparam, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit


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
    connection = await session.connection()
    # A database trigger stamps updated_at on every update, whatever the statement sets.
    await connection.execute(text("ALTER TABLE outfits DISABLE TRIGGER update_outfits_updated_at"))
    await connection.execute(
        statement.values(updated_at=table.c.updated_at),
        [{"outfit_id": outfit_id, "new_value": value} for outfit_id, value in values.items()],
    )
    await connection.execute(text("ALTER TABLE outfits ENABLE TRIGGER update_outfits_updated_at"))
