"""What every check compares: the snapshot and the database as it is now."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from functools import cached_property
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.outfit_migration.snapshot import (
    TABLES,
    Snapshot,
    outfit_foreign_keys,
    read_rows,
    row_key,
)

WRITTEN = ("outfit_suggestions", "outfit_wears")


class Phase(StrEnum):
    before_delete = "before_delete"
    after_delete = "after_delete"


@dataclass
class Found:
    """How many rows a check looked at, and the rows that failed it."""

    looked_at: int
    failed: set[str]


def when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def by_column(rows, column: str = "id") -> dict[str, dict]:
    return {row[column]: row for row in rows}


@dataclass
class State:
    before: Snapshot
    after: dict[str, list[dict]]
    foreign_keys: list[tuple[str, str, tuple[str, ...]]]
    storage_root: Path
    phase: Phase
    # All a check is given of what the steps did.
    report: dict

    @cached_property
    def id_map(self) -> dict[str, str]:
        return {row["old_outfit_id"]: row["new_outfit_id"] for row in self.after["outfit_id_map"]}

    @cached_property
    def merged(self) -> set[str]:
        return {old for old, new in self.id_map.items() if old != new}

    def survivor(self, outfit_id: str) -> str:
        return self.id_map.get(outfit_id, outfit_id)

    @cached_property
    def old_outfits(self) -> dict[str, dict]:
        return by_column(self.before.tables["outfits"])

    @cached_property
    def new_outfits(self) -> dict[str, dict]:
        return by_column(self.after["outfits"])

    @cached_property
    def old_feedback(self) -> dict[str, dict]:
        return by_column(self.before.tables["user_feedback"], "outfit_id")

    @cached_property
    def suggestions(self) -> dict[str, dict]:
        return by_column(self.after["outfit_suggestions"])

    @cached_property
    def groups(self) -> dict[str, list[dict]]:
        """Each survivor's old rows, oldest first."""
        groups = defaultdict(list)
        ordered = sorted(
            self.old_outfits.values(), key=lambda row: (when(row["created_at"]), row["id"])
        )
        for row in ordered:
            groups[self.survivor(row["id"])].append(row)
        return dict(groups)

    def worn_at(self, outfit_id: str) -> str | None:
        return (self.old_feedback.get(outfit_id) or {}).get("worn_at")

    @cached_property
    def expected_wears(self) -> dict[tuple[str, str], list[dict]]:
        """The old worn rows each (survivor, day) stands for, oldest first."""
        wears = defaultdict(list)
        for survivor, members in self.groups.items():
            for row in members:
                if day := self.worn_at(row["id"]):
                    wears[survivor, day].append(row)
        return dict(wears)

    @cached_property
    def wears(self) -> dict[tuple[str, str], dict]:
        return {(row["outfit_id"], row["local_date"]): row for row in self.after["outfit_wears"]}

    def keyed(self, table: str, columns: tuple[str, ...]) -> dict[tuple[str, ...], dict]:
        return {row_key(row, columns): row for row in self.after[table]}


async def read_state(
    session: AsyncSession, snapshot: Snapshot, storage_root: Path, phase: Phase, report: dict
) -> State:
    foreign_keys = await outfit_foreign_keys(session)
    names = {*TABLES, *WRITTEN, *(table for table, _column, _primary in foreign_keys)}
    names |= snapshot.every_table.keys()
    after = {name: await read_rows(session, name) for name in sorted(names)}
    return State(snapshot, after, foreign_keys, storage_root, phase, report)
