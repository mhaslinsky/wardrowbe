"""Every text, photo, file and value an old row held is where it belongs."""

import re
from collections import defaultdict

from app.services.outfit_migration.check_state import Found, State, by_column, when
from app.services.outfit_migration.snapshot import database_files, inspiration_of, selfie_files

DATE_PREFIX = re.compile(r"\d{4}-\d{2}-\d{2}: ")
# The authored fields of an external outfit that has no stored payload. Notes are a text check.
EXTERNAL_COLUMNS = ("name", "style_notes", "season", "formality", "palette")


def _said(value) -> bool:
    return bool(value and value.strip())


def whole_entries(text: str | None, candidates, prefix: re.Pattern | None = None) -> set[str]:
    """The candidates that stand as whole entries in a newline-joined text."""
    if not text:
        return set()
    edges = defaultdict(list)
    pending, seen = [0], {0}
    while pending:
        start = pending.pop()
        if prefix:
            match = prefix.match(text, start)
            if not match:
                continue
            opening = match.end()
        else:
            opening = start
        for entry in candidates:
            end = opening + len(entry)
            if not text.startswith(entry, opening):
                continue
            if end == len(text):
                edges[start].append((entry, None))
            elif text[end] == "\n":
                edges[start].append((entry, end + 1))
                if end + 1 not in seen:
                    seen.add(end + 1)
                    pending.append(end + 1)
    # Only an entry on a split that reaches the end of the text counts.
    finishing, found = set(), set()
    for start in sorted(edges, reverse=True):
        for entry, following in edges[start]:
            if following is None or following in finishing:
                finishing.add(start)
                found.add(entry)
    return found


def text(state: State) -> Found:
    failed, looked_at = set(), 0
    feedback_now = by_column(state.after["user_feedback"], "outfit_id")
    for survivor, members in state.groups.items():
        answers = {row["id"]: state.old_feedback.get(row["id"]) or {} for row in members}
        said = [row["notes"] for row in members] + [one.get("comment") for one in answers.values()]
        candidates = {entry.strip() for entry in said if _said(entry)}
        notes = (state.new_outfits.get(survivor) or {}).get("notes")
        listed = whole_entries(notes, candidates, DATE_PREFIX)
        if _said(notes) and notes.strip() in candidates:
            listed.add(notes.strip())

        for row in members:
            answer = answers[row["id"]]
            comment, change = answer.get("comment"), answer.get("modification_notes")
            day = answer.get("worn_at")
            lost = []
            if _said(row["notes"]):
                looked_at += 1
                lost.append(row["notes"].strip() not in listed)
            if day:
                wear = state.wears.get((survivor, day)) or {}
                worn = [answers[one["id"]] for one in state.expected_wears[survivor, day]]
                for value, column, source in (
                    (comment, "note", "comment"),
                    (change, "modification_notes", "modification_notes"),
                ):
                    if _said(value):
                        looked_at += 1
                        others = {one[source] for one in worn if one[source]}
                        lost.append(value not in whole_entries(wear.get(column), others))
            else:
                if _said(comment):
                    looked_at += 1
                    suggestion = state.suggestions.get(row["id"]) or {}
                    own = row["id"] == survivor and feedback_now.get(survivor, {}).get("comment")
                    lost.append(
                        suggestion.get("dismiss_comment") != comment
                        and comment.strip() not in listed
                        and own != comment
                    )
                if _said(change):
                    looked_at += 1
                    lost.append(True)
            if any(lost):
                failed.add(f"outfits/{row['id']}")
    return Found(looked_at, failed)


def photos(state: State) -> Found:
    expected, wears = defaultdict(list), defaultdict(set)
    for survivor, members in state.groups.items():
        for row in members:
            if files := selfie_files(row):
                key = survivor, frozenset(files.items())
                expected[key].append(row["id"])
                if day := state.worn_at(row["id"]):
                    wears[key].add((state.wears.get((survivor, day)) or {}).get("id"))
    failed, found = set(), set()
    for photo in state.after["outfit_photos"]:
        key = photo["outfit_id"], frozenset(photo["paths"].items())
        wrong_wear = photo["wear_id"] not in (wears.get(key) or {None})
        if key not in expected or key in found or wrong_wear:
            failed.add(f"outfit_photos/{photo['id']}")
        found.add(key)
    for key in expected.keys() - found:
        failed.update(f"outfits/{one}" for one in expected[key])
    return Found(len(expected), failed)


def files(state: State) -> Found:
    before = state.before
    named = database_files(state.after)
    failed = set()

    def exists(path: str) -> bool:
        return (state.storage_root / path).is_file()

    # No named file at all means the storage root is wrong, not that every file is gone.
    if before.named_files and not before.existing_files:
        failed.update(*before.named_files.values())
    for path in before.existing_files:
        if not exists(path):
            failed.update(before.named_files[path])
    missing_before = before.named_files.keys() - before.existing_files
    for path, holders in named.items():
        if path not in missing_before and not exists(path):
            failed.update(holders)
    return Found(len(before.named_files.keys() | named.keys()), failed)


def values(state: State) -> Found:
    failed = set()
    _ratings(state, failed)
    _wear_ratings(state, failed)
    _wear_answers(state, failed)
    _image_paths(state, failed)
    failed.update(
        f"outfits/{row['id']}" for row in state.new_outfits.values() if row["never_at"] is not None
    )
    _inspirations(state, failed)
    _externals(state, failed)
    return Found(len(state.old_outfits), failed)


def _ratings(state: State, failed: set[str]) -> None:
    for survivor, members in state.groups.items():
        answers = [state.old_feedback.get(row["id"]) or {} for row in members]
        valid = [
            (one["rating"], when(one["created_at"]))
            for one in answers
            if one.get("rating") is not None and 1 <= one["rating"] <= 5
        ]
        row = state.new_outfits.get(survivor)
        if row is None:
            failed.add(f"outfits/{survivor}")
            continue
        held = row["rating"], when(row["rated_at"])
        if held not in (valid or [(None, None)]):
            failed.add(f"outfits/{survivor}")


def _wear_ratings(state: State, failed: set[str]) -> None:
    for key, members in state.expected_wears.items():
        wear = state.wears.get(key)
        if wear is None:
            continue
        answers = [state.old_feedback[row["id"]] for row in members]
        for column in ("comfort_rating", "style_rating"):
            valid = [
                one[column] for one in answers if one[column] is not None and 1 <= one[column] <= 5
            ]
            if wear[column] not in (valid or [None]):
                failed.add(f"outfit_wears/{wear['id']}")


def _wear_answers(state: State, failed: set[str]) -> None:
    for key, members in state.expected_wears.items():
        wear = state.wears.get(key)
        if wear is None:
            continue
        answers = [state.old_feedback[row["id"]] for row in members]
        said = {item for one in answers for item in one["wore_instead_items"] or []}
        changed = any(one["worn_with_modifications"] for one in answers)
        held = set(wear["wore_instead_item_ids"] or [])
        if not said <= held or bool(wear["worn_with_modifications"]) != changed:
            failed.add(f"outfit_wears/{wear['id']}")


def _image_paths(state: State, failed: set[str]) -> None:
    kept = {
        row["old_outfit_id"]: (row["merged_payload"] or {}).get("image_path")
        for row in state.after["outfit_id_map"]
    }
    after = by_column(state.after["inspiration_imports"])
    # An import is a row's own when it shares the row's ID or pointed at the row.
    own = defaultdict(set)
    for one in state.before.tables["inspiration_imports"]:
        image = after.get(one["id"], {}).get("image_path")
        own[one["id"]].add(image)
        own[one["outfit_id"]].add(image)
    for outfit_id, old in state.old_outfits.items():
        path = old["image_path"]
        survivor = state.new_outfits.get(state.survivor(outfit_id)) or {}
        if path and path not in {survivor.get("image_path"), kept.get(outfit_id), *own[outfit_id]}:
            failed.add(f"outfits/{outfit_id}")


def _inspirations(state: State, failed: set[str]) -> None:
    before = by_column(state.before.tables["inspiration_imports"])
    after = by_column(state.after["inspiration_imports"])
    expected = {
        one: (row["payload"], row["user_id"], row["outfit_id"]) for one, row in before.items()
    }
    for outfit_id, row in state.old_outfits.items():
        payload = inspiration_of(row["ai_raw_response"])
        if outfit_id not in expected and isinstance(payload, dict):
            expected[outfit_id] = payload, row["user_id"], outfit_id
    for import_id, (payload, user_id, outfit_id) in expected.items():
        new = after.get(import_id)
        survivor = outfit_id and state.survivor(outfit_id)
        if new is None or (new["payload"], new["user_id"], new["outfit_id"]) != (
            payload,
            user_id,
            survivor,
        ):
            failed.add(f"inspiration_imports/{import_id}")


def _externals(state: State, failed: set[str]) -> None:
    kept = {
        row["old_outfit_id"]: row["merged_payload"] or {} for row in state.after["outfit_id_map"]
    }
    imported = {row["id"] for row in state.before.tables["inspiration_imports"]}
    for outfit_id, old in state.old_outfits.items():
        # An inspiration's payload and survivor are its import's to hold.
        holds_import = outfit_id in imported or isinstance(
            inspiration_of(old["ai_raw_response"]), dict
        )
        if old["source"] != "external" or holds_import:
            continue
        expected = old["source_payload"] or {name: old[name] for name in EXTERNAL_COLUMNS}
        survivor = state.new_outfits.get(state.survivor(outfit_id)) or {}
        merged = kept.get(outfit_id, {})
        holders = [
            holder
            for holder in (
                (state.suggestions.get(outfit_id) or {}).get("ai_raw_response"),
                survivor,
                survivor.get("source_payload"),
                survivor.get("ai_raw_response"),
                merged.get("source_payload"),
                merged.get("ai_raw_response"),
            )
            if isinstance(holder, dict)
        ]
        for name, value in expected.items():
            if value is not None and not any(holder.get(name) == value for holder in holders):
                failed.add(f"outfits/{outfit_id}")
