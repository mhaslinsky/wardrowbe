"""The database as it was before the first step, read with SQL of its own.

The checks compare against this, so nothing here comes from a step or the classifier.
"""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.preview import preview_file_paths
from app.services.inspiration_service import inspiration_image_path

TABLES = (
    "outfits",
    "outfit_items",
    "user_feedback",
    "item_history",
    "clothing_items",
    "item_purchases",
    "wash_history",
    "family_outfit_ratings",
    "outfit_previews",
    "preview_feedback",
    "outfit_performances",
    "inspiration_imports",
    "outfit_photos",
    "outfit_id_map",
    "notifications",
    "trips",
    "selfie_confirms",
)


@dataclass(frozen=True)
class Reference:
    """One foreign key value that pointed at an outfit."""

    table: str
    key: tuple[str, ...]
    column: str
    outfit_id: str


@dataclass(frozen=True)
class Snapshot:
    tables: dict[str, tuple[dict, ...]]
    references: tuple[Reference, ...]
    identity_settings: dict[str, object]
    # Each file path the database named, with the rows that named it.
    named_files: dict[str, frozenset[str]]
    existing_files: frozenset[str]
    # Every table of the database, with its primary key columns and rows.
    every_table: dict[str, tuple[tuple[str, ...], tuple[dict, ...]]]


async def read_rows(session: AsyncSession, table: str) -> list[dict]:
    return list(await session.scalars(text(f'SELECT to_jsonb(entry) FROM "{table}" AS entry')))


async def outfit_foreign_keys(session: AsyncSession) -> list[tuple[str, str, tuple[str, ...]]]:
    """Every (table, column, primary key) whose column references outfits."""
    rows = await session.execute(
        text(
            """
            SELECT source.relname, attribute.attname,
                   ARRAY(
                       SELECT member.attname::text
                       FROM pg_index AS index_entry
                       CROSS JOIN unnest(index_entry.indkey) WITH ORDINALITY AS part(number, place)
                       JOIN pg_attribute AS member
                         ON member.attrelid = source.oid AND member.attnum = part.number
                       WHERE index_entry.indrelid = source.oid AND index_entry.indisprimary
                       ORDER BY part.place
                   )
            FROM pg_constraint AS key
            JOIN pg_class AS source ON source.oid = key.conrelid
            JOIN pg_attribute AS attribute
              ON attribute.attrelid = source.oid AND attribute.attnum = key.conkey[1]
            WHERE key.contype = 'f' AND key.confrelid = 'public.outfits'::regclass
            ORDER BY 1, 2
            """
        )
    )
    return [(table, column, tuple(primary)) for table, column, primary in rows]


async def primary_keys(session: AsyncSession) -> dict[str, tuple[str, ...]]:
    """Each table's primary key columns, asked of the database rather than the models."""
    rows = await session.execute(
        text(
            """
            SELECT source.relname, attribute.attname
            FROM pg_index AS index_entry
            JOIN pg_class AS source ON source.oid = index_entry.indrelid
            JOIN pg_namespace AS space ON space.oid = source.relnamespace
            CROSS JOIN unnest(index_entry.indkey) WITH ORDINALITY AS part(number, place)
            JOIN pg_attribute AS attribute
              ON attribute.attrelid = source.oid AND attribute.attnum = part.number
            WHERE index_entry.indisprimary AND space.nspname = 'public'
              AND source.relname <> 'alembic_version'
            ORDER BY source.relname, part.place
            """
        )
    )
    keys: dict[str, list[str]] = {}
    for table, column in rows:
        keys.setdefault(table, []).append(column)
    return {table: tuple(columns) for table, columns in keys.items()}


def row_key(row: dict, columns: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(str(row[column]) for column in columns)


def selfie_files(outfit: dict) -> dict[str, str]:
    paths = outfit.get("selfie_paths") or {}
    return {name: path for name, path in paths.items() if name != "created_at" and path}


def inspiration_of(payload) -> object:
    return payload.get("inspiration") if isinstance(payload, dict) else None


def database_files(tables: dict) -> dict[str, frozenset[str]]:
    """Each path the given rows name, with "table/id" for the rows naming it."""
    named: dict[str, set[str]] = {}

    def name(path, holder: str) -> None:
        if isinstance(path, str) and path:
            named.setdefault(path, set()).add(holder)

    for outfit in tables["outfits"]:
        holder = f"outfits/{outfit['id']}"
        for path in selfie_files(outfit).values():
            name(path, holder)
        name(outfit.get("image_path"), holder)
    for table, column in (("outfit_previews", "outfit_id"), ("preview_feedback", "id")):
        for row in tables[table]:
            for path in preview_file_paths(row.get("paths") or {}):
                name(path, f"{table}/{row[column]}")
    for row in tables["inspiration_imports"]:
        name(row.get("image_path"), f"inspiration_imports/{row['id']}")
    for row in tables["outfit_photos"]:
        for path in preview_file_paths(row.get("paths") or {}):
            name(path, f"outfit_photos/{row['id']}")
    for row in tables["outfit_id_map"]:
        kept = row.get("merged_payload") or {}
        name(kept.get("image_path"), f"outfit_id_map/{row['old_outfit_id']}")
    return {path: frozenset(holders) for path, holders in named.items()}


async def take_snapshot(session: AsyncSession, storage_root: Path) -> Snapshot:
    tables = {name: tuple(await read_rows(session, name)) for name in TABLES}

    references = []
    for table, column, primary in await outfit_foreign_keys(session):
        rows = tables.get(table)
        if rows is None:
            rows = await read_rows(session, table)
        references.extend(
            Reference(table, row_key(row, primary), column, row[column])
            for row in rows
            if row[column] is not None
        )

    settings = await session.execute(
        text("SELECT user_id::text, outfit_identity_types FROM user_preferences")
    )

    named = database_files(tables)
    # An old inspiration's photo sits at a path no column holds yet.
    imported = {row["id"] for row in tables["inspiration_imports"]}
    for outfit in tables["outfits"]:
        response = outfit.get("ai_raw_response")
        if not isinstance(response, dict) or "inspiration" not in response:
            continue
        # An empty payload still gets the path as its image_path, unless it already has one.
        if response["inspiration"] is not None or not (
            outfit.get("image_path") or outfit["id"] in imported
        ):
            path = inspiration_image_path(outfit["user_id"], outfit["id"])
            named[path] = named.get(path, frozenset()) | {f"outfits/{outfit['id']}"}

    every_table = {
        name: (primary, tuple(await read_rows(session, name)))
        for name, primary in (await primary_keys(session)).items()
    }

    return Snapshot(
        every_table=every_table,
        tables=tables,
        references=tuple(references),
        identity_settings=dict(settings.tuples().all()),
        named_files=named,
        existing_files=frozenset(path for path in named if (storage_root / path).is_file()),
    )
