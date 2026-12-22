"""Groups, wears, history, laundry and suggestions match the old rows."""

from collections import defaultdict
from typing import NamedTuple
from uuid import UUID

from app.schemas.preference import stored_outfit_identity_types
from app.services.ai_call_query_service import linked_call_id
from app.services.outfit_identity import counting_rule, key_keeping_unowned
from app.services.outfit_migration.check_state import Found, State, by_column, when

# Dated rows of these sources are always suggestions; an on-demand one can be a preview.
ALWAYS_SUGGESTED = ("scheduled", "pairing", "external")
HISTORY_MAY_CHANGE = {"outfit_id", "outfit_wear_id", "occasion"}


class _Piece(NamedTuple):
    id: UUID
    type: str


def _pieces(rows) -> dict[str, list[dict]]:
    pieces = defaultdict(list)
    for row in sorted(rows, key=lambda row: (row["position"], row["item_id"])):
        pieces[row["outfit_id"]].append(row)
    return pieces


def grouping(state: State) -> Found:
    old = state.old_outfits
    failed = {f"outfits/{one}" for one in old.keys() ^ state.id_map.keys()}
    items = by_column(state.before.tables["clothing_items"])
    held = _pieces(state.before.tables["outfit_items"])
    held_now = _pieces(state.after["outfit_items"])
    map_users = {row["old_outfit_id"]: row["user_id"] for row in state.after["outfit_id_map"]}

    # Read from the old rows, not from what the migration worked out.
    unowned = {
        UUID(row["item_id"])
        for row in state.before.tables["item_purchases"]
        if row["state"] in ("considering", "passed")
    }

    keys = {}
    for outfit_id, row in old.items():
        owned = [
            _Piece(UUID(piece["item_id"]), items[piece["item_id"]]["type"])
            for piece in held[outfit_id]
            if items[piece["item_id"]]["user_id"] == row["user_id"]
        ]
        settings = stored_outfit_identity_types(state.before.identity_settings.get(row["user_id"]))
        keys[outfit_id] = key_keeping_unowned(
            owned, counting_rule(settings), UUID(outfit_id), unowned
        )

    holders = defaultdict(set)
    for survivor, members in state.groups.items():
        kept = state.new_outfits.get(survivor)
        if survivor not in old or kept is None or state.id_map.get(survivor) != survivor:
            failed.update(f"outfits/{row['id']}" for row in members)
            continue
        oldest = min(members, key=lambda row: (when(row["created_at"]), row["id"]))
        if oldest["id"] != survivor:
            failed.add(f"outfits/{survivor}")
        for row in members:
            same_user = row["user_id"] == old[survivor]["user_id"] == map_users.get(row["id"])
            if not same_user or keys[row["id"]] != keys[survivor]:
                failed.add(f"outfits/{row['id']}")
        if kept["identity_key"] != keys[survivor] or held_now[survivor] != held[survivor]:
            failed.add(f"outfits/{survivor}")
        holders[old[survivor]["user_id"], keys[survivor]].add(survivor)

    for survivors in holders.values():
        if len(survivors) > 1:
            failed.update(f"outfits/{one}" for one in survivors)
    return Found(len(old), failed)


def wears(state: State) -> Found:
    failed = set()
    for key, members in state.expected_wears.items():
        oldest = members[0]
        wear = state.wears.get(key)
        if wear is None or (wear["id"], wear["user_id"]) != (oldest["id"], oldest["user_id"]):
            failed.add(f"outfits/{oldest['id']}")
    for key, wear in state.wears.items():
        if key not in state.expected_wears:
            failed.add(f"outfit_wears/{wear['id']}")
    return Found(len(state.expected_wears), failed)


def history(state: State) -> Found:
    before = by_column(state.before.tables["item_history"])
    after = by_column(state.after["item_history"])
    failed = {f"item_history/{one}" for one in before.keys() ^ after.keys()}
    for history_id in before.keys() & after.keys():
        old, new = before[history_id], after[history_id]
        outfit_id = old["outfit_id"]
        changed = {
            column for column in old.keys() | new.keys() if old.get(column) != new.get(column)
        }
        wrong = bool(changed) if outfit_id is None else bool(changed - HISTORY_MAY_CHANGE)
        if outfit_id is not None:
            if "occasion" in changed:
                own = state.old_outfits.get(outfit_id, {}).get("occasion")
                wrong |= bool(old["occasion"]) or new["occasion"] != own
            day = state.worn_at(outfit_id)
            wear_id = old["outfit_wear_id"]
            if day:
                wear_id = state.expected_wears[state.survivor(outfit_id), day][0]["id"]
            wrong |= new["outfit_wear_id"] != wear_id
        if wrong:
            failed.add(f"item_history/{history_id}")
    return Found(len(before), failed)


def laundry(state: State) -> Found:
    failed, looked_at = set(), 0
    for table in ("clothing_items", "wash_history"):
        before = by_column(state.before.tables[table])
        after = by_column(state.after[table])
        looked_at += len(before)
        failed.update(
            f"{table}/{one}"
            for one in before.keys() | after.keys()
            if before.get(one) != after.get(one)
        )
    return Found(looked_at, failed)


def suggestions(state: State) -> Found:
    held = _pieces(state.before.tables["outfit_items"])
    failed = set()
    for suggestion_id, new in state.suggestions.items():
        old = state.old_outfits.get(suggestion_id)
        if old is None or not _matches(state, old, new, held[suggestion_id]):
            failed.add(f"outfit_suggestions/{suggestion_id}")
    for outfit_id, old in state.old_outfits.items():
        dated = old["scheduled_for"] and old["source"] in ALWAYS_SUGGESTED
        if dated and outfit_id not in state.suggestions:
            failed.add(f"outfits/{outfit_id}")
    return Found(len(state.suggestions), failed)


def _matches(state: State, old: dict, new: dict, pieces: list[dict]) -> bool:
    feedback = state.old_feedback.get(old["id"]) or {}
    wore_instead = None if feedback.get("worn_at") else feedback.get("wore_instead_items")
    proposed = sorted(new["proposed_items"], key=lambda entry: entry["position"])
    call_id = linked_call_id(old["ai_raw_response"])
    return (
        old["scheduled_for"] is not None
        and new["user_id"] == old["user_id"]
        and new["outfit_id"] == state.survivor(old["id"])
        and new["suggested_for"] == old["scheduled_for"]
        and [(entry["item_id"], entry["layer_type"]) for entry in proposed]
        == [(piece["item_id"], piece["layer_type"]) for piece in pieces]
        and new["ai_raw_response"] == old["ai_raw_response"]
        and new["ai_call_id"] == (str(call_id) if call_id else None)
        and (new["wore_instead_item_ids"] or None) == (wore_instead or None)
    )
