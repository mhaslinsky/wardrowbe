"""Every row that was there before the run and is gone is in the report, unchanged."""

from app.services.outfit_migration.check_state import Found, State


def deleted_rows(state: State) -> Found:
    listed = state.report["deleted_rows"]
    references = {(table, column) for table, column, _primary in state.foreign_keys}
    failed, looked_at = set(), 0
    for table, (primary, rows) in state.before.every_table.items():
        now = {_key(row, primary): row for row in state.after[table]}
        # A row keyed by its outfit alone moves to the survivor's key without being removed.
        moves = len(primary) == 1 and (table, primary[0]) in references
        claimed = set()
        for row in sorted(
            rows, key=lambda row: (_key(row, primary) in state.merged, _key(row, primary))
        ):
            looked_at += 1
            key = _key(row, primary)
            target = state.survivor(key) if moves else key
            found = now.get(target)
            kept = found is not None and target not in claimed
            if kept and moves:
                kept = found | {primary[0]: row[primary[0]]} == row
            if kept:
                claimed.add(target)
            elif listed.get(table, {}).get(key, {}).get("row") != row:
                failed.add(f"{table}/{key}")
    return Found(looked_at, failed)


def _key(row: dict, primary: tuple[str, ...]) -> str:
    return "/".join(str(row[column]) for column in primary)
