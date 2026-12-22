"""Every row the run removes, as it was before the first step."""

import json
from uuid import UUID

from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base

# The rows as read, by table and then by primary key.
Rows = dict[str, dict[str, dict]]


def _outfit_columns(table) -> list[str]:
    return [key.parent.name for key in table.foreign_keys if key.column.table.name == "outfits"]


async def read(session: AsyncSession, user_id: UUID | None = None) -> Rows:
    """Every row, or with a user only the tables and rows that belong to that user."""
    rows = {}
    for table in Base.metadata.sorted_tables:
        primary = [column.name for column in table.primary_key.columns]
        query = select(func.to_jsonb(literal_column(f'"{table.name}"'))).select_from(table)
        if user_id is not None:
            owned = _belongs_to(table, user_id)
            if owned is None:
                continue
            query = query.where(owned)
        found = await session.scalars(query)
        rows[table.name] = {"/".join(str(row[name]) for name in primary): row for row in found}
    return rows


def _belongs_to(table, user_id: UUID, seen: frozenset[str] = frozenset()):
    """A row is the user's when any path leads to them, whoever wrote it; None if none can."""
    if table.name == "users":
        return table.c.id == user_id
    paths = [table.c.user_id == user_id] if "user_id" in table.c else []
    for key in table.foreign_keys:
        parent = key.column.table
        if parent is table:
            if "user_id" in table.c:
                own = table.alias()
                theirs = select(own.c[key.column.name]).where(own.c.user_id == user_id)
                paths.append(key.parent.in_(theirs))
        elif parent.name == "users":
            paths.append(key.parent == user_id)
        elif parent.name not in seen:
            owned = _belongs_to(parent, user_id, seen | {table.name})
            if owned is not None:
                paths.append(key.parent.in_(select(key.column).where(owned)))
    return or_(*paths) if paths else None


def removed(before: Rows, after: Rows, survivors: dict[str, str]) -> Rows:
    """The rows of before that are gone, each with the survivor of the outfit it belonged to."""
    gone = {}
    for name, rows in before.items():
        table = Base.metadata.tables[name]
        outfit_columns = ["id"] if name == "outfits" else _outfit_columns(table)
        primary = [column.name for column in table.primary_key.columns]
        # One row per outfit is keyed by it, so a moved row changes its key and stays.
        keyed_by_outfit = name != "outfits" and primary == outfit_columns
        claimed = set()
        # An outfit's own row claims its key before a merged one does.
        for key, row in sorted(
            rows.items(), key=lambda one: (survivors.get(one[0], one[0]) != one[0], one[0])
        ):
            survivor = next((survivors.get(row[column]) for column in outfit_columns), None)
            target = survivors.get(key, key) if keyed_by_outfit else key
            now = after[name].get(target)
            kept = now is not None and target not in claimed
            if kept and keyed_by_outfit:
                kept = _without(now, primary) == _without(row, primary)
            if kept:
                claimed.add(target)
            else:
                gone.setdefault(name, {})[key] = {"survivor_id": survivor, "row": row}
    return gone


def _without(row: dict, columns: list[str]) -> str:
    return json.dumps(
        {name: value for name, value in row.items() if name not in columns}, sort_keys=True
    )
