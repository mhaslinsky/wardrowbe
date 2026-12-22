"""Every reference to an outfit, and every new suggestion link, is where the map says."""

from collections import defaultdict
from uuid import UUID

from app.services.outfit_migration.check_state import Found, Phase, State, by_column, when
from app.services.outfit_migration.snapshot import row_key

# A unique key allows one of these rows per survivor, so two rows may become one.
ONE_KEPT = {
    "outfit_performances": "outfit_id",
    "outfit_previews": "outfit_id",
    "preview_feedback": "id",
    "family_outfit_ratings": "id",
}
# These rows of a merged outfit are deleted with it rather than moved.
DELETED_WITH_OUTFIT = {"outfit_items": ("outfit_id", "item_id"), "user_feedback": ("id",)}
LINKS = ("replaces_outfit_id", "cloned_from_outfit_id")
TRIP_KEYS = ("outfit_id", "legacy_outfit_id")
# No step may give one of these rows an outfit it did not have.
EMPTY_STAYS_EMPTY = ("notifications", "selfie_confirms", "inspiration_imports", "item_history")


def references(state: State) -> Found:
    failed = set()
    _outfit_rows(state, failed)
    _stayed_empty(state, failed)
    _moved(state, failed)
    _deleted_with_outfit(state, failed)
    _one_kept(state, failed)
    _links(state, failed)
    _loops(state, failed)
    _trip_days(state, failed)
    _left_behind(state, failed)
    return Found(len(state.before.references) + len(state.before.tables["trips"]), failed)


def _outfit_rows(state: State, failed: set[str]) -> None:
    expected = set(state.old_outfits)
    if state.phase == Phase.after_delete:
        expected = {state.survivor(one) for one in expected}
    failed.update(f"outfits/{one}" for one in expected ^ state.new_outfits.keys())


def _stayed_empty(state: State, failed: set[str]) -> None:
    for table, column, primary in state.foreign_keys:
        if table not in EMPTY_STAYS_EMPTY:
            continue
        after = state.keyed(table, primary)
        for row in state.before.tables[table]:
            key = row_key(row, primary)
            if row[column] is None and key in after and after[key][column] is not None:
                failed.add(f"{table}/{'/'.join(key)}")


def _moved(state: State, failed: set[str]) -> None:
    keyed = {}
    for reference in state.before.references:
        table = reference.table
        if table in ONE_KEPT or table in DELETED_WITH_OUTFIT or table == "outfits":
            continue
        if table not in keyed:
            primary = next(key for name, _column, key in state.foreign_keys if name == table)
            keyed[table] = state.keyed(table, primary)
        row = keyed[table].get(reference.key)
        if row is None or row[reference.column] != state.id_map.get(reference.outfit_id):
            failed.add(f"{table}/{'/'.join(reference.key)}")


def _deleted_with_outfit(state: State, failed: set[str]) -> None:
    for table, primary in DELETED_WITH_OUTFIT.items():
        before = {row_key(row, primary): row for row in state.before.tables[table]}
        after = state.keyed(table, primary)
        for key in before.keys() | after.keys():
            old, new = before.get(key), after.get(key)
            merged = any(row and row["outfit_id"] in state.merged for row in (old, new))
            if merged:
                wrong = new is not None if state.phase == Phase.after_delete else old != new
            else:
                # A survivor keeps its rows.
                wrong = old is not None and (new is None or new["outfit_id"] != old["outfit_id"])
            if wrong:
                failed.add(f"{table}/{'/'.join(key)}")


def _kept_key(state: State, table: str, row: dict) -> tuple:
    outfit = row["outfit_id"] and state.survivor(row["outfit_id"])
    if table == "family_outfit_ratings":
        return outfit, row["user_id"]
    if table == "preview_feedback":
        if row["kind"] == "comment" and row["preview_created_at"] and outfit:
            return row["user_id"], outfit, row["preview_created_at"]
        return ("id", row["id"])
    return (outfit,)


def _whole(row: dict) -> dict:
    return {column: value for column, value in row.items() if column != "outfit_id"}


def _one_kept(state: State, failed: set[str]) -> None:
    for table, primary in ONE_KEPT.items():
        before, after = defaultdict(list), defaultdict(list)
        for row in state.before.tables[table]:
            before[_kept_key(state, table, row)].append(row)
        for row in state.after[table]:
            after[_kept_key(state, table, row)].append(row)
        for key in before.keys() | after.keys():
            old, new = before.get(key, []), after.get(key, [])
            kept = len(old) > 0 and len(new) == 1
            if kept:
                [row] = new
                kept = any(
                    _whole(row) == _whole(source)
                    and row["outfit_id"]
                    == (source["outfit_id"] and state.survivor(source["outfit_id"]))
                    for source in old
                )
            if not kept:
                failed.update(f"{table}/{row[primary]}" for row in old or new)


def _followed(row: dict) -> str | None:
    """The next outfit of a lineage: the cloned-from one, else the replaced one."""
    return row["cloned_from_outfit_id"] or row["replaces_outfit_id"]


def _saved_looks(state: State) -> set[str]:
    """Manual undated outfits, where a lineage ends whatever they link to."""
    return {
        outfit_id
        for outfit_id, row in state.new_outfits.items()
        if row["source"] == "manual" and row["scheduled_for"] is None
    }


def _loop_from(rows: dict[str, dict], start: str, ends: set[str]) -> list[str]:
    """The loop a lineage from this outfit ends in, or nothing when it ends."""
    path, current = {}, start
    while current in rows and current not in path:
        path[current] = len(path)
        current = None if current in ends else _followed(rows[current])
    return list(path)[path[current] :] if current in path else []


def _cut_to_break_a_loop(state: State, survivor: str, column: str, target: str) -> bool:
    """Whether keeping the link would close a loop on whose youngest outfit this one is."""
    kept = state.new_outfits[survivor] | {column: target}
    loop = _loop_from(state.new_outfits | {survivor: kept}, survivor, _saved_looks(state))
    if survivor not in loop or _followed(kept) != target:
        return False
    rows = state.new_outfits
    return survivor == max(loop, key=lambda one: (when(rows[one]["created_at"]), one))


def link_target(state: State, survivor: str, column: str) -> str | None:
    """Where the map sends a survivor's link: its own target, else one its group passes on."""
    own = state.old_outfits[survivor][column]
    expected = own and state.survivor(own)
    if expected == survivor != own:
        expected = None
    return expected or _inherited(state, survivor, column)


def _inherited(state: State, survivor: str, column: str) -> str | None:
    """The link of the oldest merged outfit that has one leading outside the group."""
    for member in state.groups[survivor]:
        target = member[column] and state.survivor(member[column])
        if member["id"] != survivor and target != survivor and target:
            return target
    return None


def _links(state: State, failed: set[str]) -> None:
    for column in LINKS:
        for survivor in state.groups:
            row = state.new_outfits.get(survivor)
            if row is None or survivor not in state.old_outfits:
                failed.add(f"outfits/{survivor}")
                continue
            expected = link_target(state, survivor, column)
            actual = row[column]
            if actual is None and expected:
                wrong = not _cut_to_break_a_loop(state, survivor, column, expected)
            else:
                wrong = actual != expected
            if wrong:
                failed.add(f"outfits/{survivor}")


def _loops(state: State, failed: set[str]) -> None:
    """No survivor's lineage may loop, unless that same loop was there before."""
    ends = _saved_looks(state)
    for survivor in state.groups:
        loop = _loop_from(state.new_outfits, survivor, ends)
        if not loop:
            continue
        before = _loop_from(state.old_outfits, loop[0], ends)
        if set(before) != set(loop):
            failed.update(f"outfits/{one}" for one in loop)


def _as_id(value) -> str | None:
    try:
        return str(UUID(value))
    except (AttributeError, TypeError, ValueError):
        return None


def trip_days(state: State):
    """Each old trip day beside the new one, with the trip's user and a name for the day."""
    after = by_column(state.after["trips"])
    for trip in state.before.tables["trips"]:
        old_days = trip["days"]
        new_days = after.get(trip["id"], {}).get("days")
        name = f"trips/{trip['id']}"
        if not isinstance(old_days, list):
            if new_days != old_days:
                yield trip["user_id"], name, None, None
            continue
        if not isinstance(new_days, list) or len(new_days) != len(old_days):
            yield trip["user_id"], name, None, None
            continue
        for number, (old, new) in enumerate(zip(old_days, new_days, strict=True)):
            yield trip["user_id"], f"{name}/days/{number}", old, new


def _trip_days(state: State, failed: set[str]) -> None:
    for _user, name, old, new in trip_days(state):
        if not isinstance(old, dict) or not isinstance(new, dict):
            if old != new or old is None:
                failed.add(name)
            continue
        for key in TRIP_KEYS:
            value = old.get(key)
            merged = _as_id(value) in state.merged
            expected = state.id_map[_as_id(value)] if merged else value
            actual = new.get(key)
            # A legacy ID that now repeats the outfit ID is dropped.
            if key == "legacy_outfit_id" and actual is None and expected == new.get("outfit_id"):
                continue
            if actual != expected:
                failed.add(name)


def _left_behind(state: State, failed: set[str]) -> None:
    for table, column, primary in state.foreign_keys:
        if table in DELETED_WITH_OUTFIT:
            continue
        for row in state.after[table]:
            # A merged outfit's own links go with it.
            if table == "outfits" and row["id"] in state.merged:
                continue
            if row[column] in state.merged:
                failed.add(f"{table}/{'/'.join(row_key(row, primary))}")


def suggestion_links(state: State) -> Found:
    failed = set()
    suggested = {(row["id"], row["user_id"]) for row in state.suggestions.values()}
    notifications = by_column(state.after["notifications"])
    looked_at = 0

    for old in state.before.tables["notifications"]:
        looked_at += 1
        expected = old["suggestion_id"]
        if expected is None and (old["outfit_id"], old["user_id"]) in suggested:
            expected = old["outfit_id"]
        new = notifications.get(old["id"])
        if new is None or new["suggestion_id"] != expected:
            failed.add(f"notifications/{old['id']}")

    for user_id, name, old, new in trip_days(state):
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        looked_at += 1
        expected = old.get("suggestion_id")
        outfit_id = old.get("outfit_id")
        if not expected and isinstance(outfit_id, str) and (outfit_id, user_id) in suggested:
            expected = outfit_id
        if new.get("suggestion_id") != expected:
            failed.add(name)
    return Found(looked_at, failed)
