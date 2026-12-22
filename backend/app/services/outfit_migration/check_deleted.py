"""Every row that was there before the run and is gone is in the report, unchanged."""

from app.services.outfit_migration.check_state import Found, State


def deleted_rows(state: State) -> Found:
    looked_at, failed = unlisted_rows(
        state.before.every_table,
        state.after,
        state.report["deleted_rows"],
        {(table, column) for table, column, _primary in state.foreign_keys},
        state.survivor,
        state.merged,
    )
    return Found(looked_at, failed)


def unlisted_rows(before, after, listed, references, survivor, merged) -> tuple[int, set[str]]:
    """The rows of before that are gone and not listed unchanged, as "table/key".

    before is {table: (primary key columns, rows)} and after is {table: rows}.
    """
    failed, looked_at = set(), 0
    for table, (primary, rows) in before.items():
        now = {_key(row, primary): row for row in after[table]}
        # A row keyed by its outfit alone moves to the survivor's key without being removed.
        moves = len(primary) == 1 and (table, primary[0]) in references
        claimed = set()
        for row in sorted(rows, key=lambda row: (_key(row, primary) in merged, _key(row, primary))):
            looked_at += 1
            key = _key(row, primary)
            target = survivor(key) if moves else key
            found = now.get(target)
            kept = found is not None and target not in claimed
            if kept and moves:
                kept = found | {primary[0]: row[primary[0]]} == row
            if kept:
                claimed.add(target)
            elif listed.get(table, {}).get(key, {}).get("row") != row:
                failed.add(f"{table}/{key}")
    return looked_at, failed


def _key(row: dict, primary: tuple[str, ...]) -> str:
    return "/".join(str(row[column]) for column in primary)
