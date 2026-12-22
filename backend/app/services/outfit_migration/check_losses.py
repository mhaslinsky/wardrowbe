"""Whatever the migration did not keep has its own entry in the report."""

from app.services.outfit_migration.check_references import LINKS, link_target
from app.services.outfit_migration.check_state import Found, State, by_column

DISPLAY_FIELDS = (
    "name",
    "card_image_choice",
    "season",
    "formality",
    "palette",
    "style_notes",
    "source_item_id",
)


def reported_losses(state: State) -> Found:
    report = state.report
    failed = set()
    looked_at = _ratings(state, report, failed)
    looked_at += _display(state, report, failed)
    looked_at += _occasions(state, report, failed)
    looked_at += _dropped_rows(state, report, failed)
    looked_at += _unsuggested(state, report, failed)
    looked_at += _cut_links(state, report, failed)
    return Found(looked_at, failed)


def _ratings(state: State, report: dict, failed: set[str]) -> int:
    listed = {
        candidate["outfit_id"]
        for entry in report["fields"]["ratings_differ"]
        for candidate in entry["candidates"]
    }
    listed.update(entry["outfit_id"] for entry in report["fields"]["rating_out_of_range"])
    out_of_range = {
        (entry["feedback_id"], entry["field"]) for entry in report["wears"]["rating_out_of_range"]
    }
    dropped = {
        (entry["feedback_id"], entry["field"], entry["value"])
        for entry in report["wears"]["rating_dropped"]
    }
    looked_at = 0

    for outfit_id, answer in state.old_feedback.items():
        survivor = state.survivor(outfit_id)
        if answer["rating"] is not None:
            looked_at += 1
            held = (state.new_outfits.get(survivor) or {}).get("rating")
            if held != answer["rating"] and outfit_id not in listed:
                failed.add(f"user_feedback/{answer['id']}")
        wear = state.wears.get((survivor, answer["worn_at"])) or {}
        for column in ("comfort_rating", "style_rating"):
            value = answer[column]
            if value is None:
                continue
            looked_at += 1
            entry = (answer["id"], column)
            reported = entry in out_of_range or (*entry, value) in dropped
            if wear.get(column) != value and not reported:
                failed.add(f"user_feedback/{answer['id']}")
    return looked_at


def _is_set(name: str, value) -> bool:
    if isinstance(value, str) and not value.strip():
        return False
    # Only the card image has a default that says nothing was chosen.
    if name == "card_image_choice" and value == "automatic":
        return False
    return value not in (None, [])


def _display(state: State, report: dict, failed: set[str]) -> int:
    listed = {(entry["outfit_id"], entry["field"]) for entry in report["fields"]["value_lost"]}
    looked_at = 0
    for outfit_id, old in state.old_outfits.items():
        survivor = state.new_outfits.get(state.survivor(outfit_id)) or {}
        for name in DISPLAY_FIELDS:
            if not _is_set(name, old[name]):
                continue
            looked_at += 1
            suggested = state.suggestions.get(outfit_id) or {}
            if name == "source_item_id" and suggested.get(name) == old[name]:
                continue
            if survivor.get(name) != old[name] and (outfit_id, name) not in listed:
                failed.add(f"outfits/{outfit_id}")
    return looked_at


def _occasions(state: State, report: dict, failed: set[str]) -> int:
    listed = {
        entry["outfit_id"]
        for entry in report["fields"]["value_lost"]
        if entry["field"] == "occasion"
    }
    history_now = by_column(state.after["item_history"])
    held = {
        (row["outfit_id"], history_now.get(row["id"], {}).get("occasion"))
        for row in state.before.tables["item_history"]
    }
    held.update((one, row["occasion"]) for one, row in state.suggestions.items())
    looked_at = 0
    for outfit_id, old in state.old_outfits.items():
        survivor = state.new_outfits.get(state.survivor(outfit_id)) or {}
        if old["occasion"] == survivor.get("occasion"):
            continue
        looked_at += 1
        if (outfit_id, old["occasion"]) not in held and outfit_id not in listed:
            failed.add(f"outfits/{outfit_id}")
    return looked_at


def _content(row: dict) -> dict:
    return {column: value for column, value in row.items() if column != "outfit_id"}


def _dropped_rows(state: State, report: dict, failed: set[str]) -> int:
    ratings_now = by_column(state.after["family_outfit_ratings"])
    listed = [
        (entry["user_id"], entry["outfit_id"], entry["rating"], entry["comment"])
        for entry in report["fields"]["family_rating_dropped"]
    ]
    for row in state.before.tables["family_outfit_ratings"]:
        entry = row["user_id"], row["outfit_id"], row["rating"], row["comment"]
        if row["id"] not in ratings_now and entry not in listed:
            failed.add(f"family_outfit_ratings/{row['id']}")

    dropped = report["repoint"]["dropped"]
    previews = {one["outfit_id"] for one in dropped if one["table"] == "outfit_previews"}
    comments = {one.get("id") for one in dropped if one["table"] == "preview_feedback"}
    previews_now = [_content(row) for row in state.after["outfit_previews"]]
    for row in state.before.tables["outfit_previews"]:
        if _content(row) not in previews_now and row["outfit_id"] not in previews:
            failed.add(f"outfit_previews/{row['outfit_id']}")
    comments_now = by_column(state.after["preview_feedback"])
    for row in state.before.tables["preview_feedback"]:
        if row["id"] not in comments_now and row["id"] not in comments:
            failed.add(f"preview_feedback/{row['id']}")
    return sum(
        len(state.before.tables[table])
        for table in ("family_outfit_ratings", "outfit_previews", "preview_feedback")
    )


def _unsuggested(state: State, report: dict, failed: set[str]) -> int:
    listed = {
        entry["outfit_id"]
        for kind in ("considering_preview", "undone")
        for entry in report["flags"][kind]
    }
    looked_at = 0
    for outfit_id, old in state.old_outfits.items():
        # A worn row's day is held by its wear.
        if not old["scheduled_for"] or state.worn_at(outfit_id):
            continue
        looked_at += 1
        if outfit_id not in state.suggestions and outfit_id not in listed:
            failed.add(f"outfits/{outfit_id}")
    return looked_at


def _cut_links(state: State, report: dict, failed: set[str]) -> int:
    listed = {(entry["outfit_id"], entry["column"]) for entry in report["repoint"]["cut_links"]}
    looked_at = 0
    for column in LINKS:
        for survivor in state.groups:
            row = state.new_outfits.get(survivor)
            if row is None or survivor not in state.old_outfits:
                continue
            if not link_target(state, survivor, column):
                continue
            looked_at += 1
            if row[column] is None and (survivor, column) not in listed:
                failed.add(f"outfits/{survivor}")
    return looked_at
