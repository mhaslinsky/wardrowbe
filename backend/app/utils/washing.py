from sqlalchemy import func
from sqlalchemy.sql.elements import ColumnElement

from app.utils.garment_vocabulary import DEFAULT_WASH_INTERVALS, NEVER_WASHED_TYPES


def never_washed(item) -> bool | ColumnElement[bool]:
    """Return a boolean for an item or a SQL condition for its model class."""
    item_type = item.type
    if isinstance(item_type, str) or item_type is None:
        return (item_type or "").strip().lower() in NEVER_WASHED_TYPES
    return func.lower(func.btrim(item_type)).in_(NEVER_WASHED_TYPES)


def clear_unneeded_wash_state(item) -> None:
    """Clear stale wash tracking for types that never require washing."""
    if never_washed(item):
        item.needs_wash = False
        item.manually_needs_wash = False
        item.wears_since_wash = 0
        item.clean_count = item.quantity


def wash_interval(item) -> int:
    if never_washed(item):
        return 999
    if item.wash_interval is not None:
        return item.wash_interval
    configured = vars(item).get("type_wash_interval")
    if configured is not None:
        return configured
    return DEFAULT_WASH_INTERVALS.get((item.type or "").lower(), 3)


def manual_laundry_mode(item, laundry_modes: object) -> bool:
    return isinstance(laundry_modes, dict) and laundry_modes.get(item.type) == "manual"


def rebuild_wash_state(item, wears_left: int, laundry_modes: object, restored_mark: bool) -> None:
    """Rebuild wash state after undo using the item's current laundry mode.

    If no wash happened, restore any Put in the wash mark that a deleted wash cleared.
    A deleted wash's flag cannot recover dirt from counted wears that the wash cleared.
    After switching back to Count wears, undo replays the remaining wears under count rules.
    """
    if never_washed(item):
        return
    if manual_laundry_mode(item, laundry_modes):
        item.wears_since_wash = wears_left
        # An existing mark can coexist with clean copies added after the mark.
        if restored_mark and not item.manually_needs_wash:
            item.manually_needs_wash = True
            item.needs_wash = True
            item.clean_count = 0
        return
    item.manually_needs_wash = item.manually_needs_wash or restored_mark
    _replay_copy_wears(item, wears_left)


def _replay_copy_wears(item, wears: int) -> None:
    """Rebuild wash state from a wear count since the last wash, the way record_wears counts it."""
    interval = wash_interval(item)
    clean_count, wears_since_wash = item.quantity, 0
    for _ in range(wears):
        wears_since_wash += 1
        if interval != 999 and wears_since_wash >= interval:
            clean_count = max(clean_count - 1, 0)
            if clean_count > 0:
                wears_since_wash = 0
    # A manual "in the wash" covers every copy, as put_item_in_the_wash records it.
    item.clean_count = 0 if item.manually_needs_wash else clean_count
    item.wears_since_wash = wears_since_wash
    item.needs_wash = item.manually_needs_wash or clean_count == 0
