"""The JSON report of a run, in a fixed order so two runs can be compared."""

import json
from collections import Counter

from app.services.outfit_migration.context import MigrationContext

SCHEMA_VERSION = 1

# What the stored report may keep of an entry: IDs, kinds, field names and lengths.
STORED_ENTRY_KEYS = frozenset(
    (
        "column feedback_id field from history_id id identity_key import_id item_ids length "
        "member_ids outfit_id reason stored_keys suggestion_id survivor_id table target_id to "
        "user_id wear_id wear_ids"
    ).split()
)
FINDING_SECTIONS = ("flags", "wears", "fields", "conflicts")
ENTRY_LISTS = ("groups", "merged_key_holders", "unlinked_imports")
COUNT_SECTIONS = ("counts", "buckets")
PLAIN_SECTIONS = ("schema_version", "mode", "checks", "steps_run", "steps_missing")


def _ordered(entries: list[dict]) -> list[dict]:
    return sorted(entries, key=lambda entry: json.dumps(entry, sort_keys=True))


def build_report(
    context: MigrationContext, *, mode: str, steps_run: list[str], steps_missing: list[str]
) -> dict:
    groups = [
        {
            "user_id": str(plan.user_id),
            "identity_key": group.identity_key,
            "survivor_id": str(group.survivor_id),
            "member_ids": [str(member) for member in group.member_ids],
        }
        for plan in context.plans
        for group in plan.groups
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "counts": context.counts,
        "buckets": context.buckets,
        "flags": {kind: _ordered(entries) for kind, entries in context.flags.items()},
        "wears": {kind: _ordered(entries) for kind, entries in context.wear_findings.items()},
        "fields": {kind: _ordered(entries) for kind, entries in context.field_findings.items()},
        "groups": sorted(groups, key=lambda group: (group["user_id"], group["survivor_id"])),
        "conflicts": {kind: _ordered(entries) for kind, entries in context.conflicts.items()},
        "repoint": {
            "moved": context.moved_references,
            "dropped": _ordered(context.dropped_rows),
            "cut_links": _ordered(context.cut_links),
        },
        "merged_key_holders": _ordered(context.merged_key_holders),
        "deleted_rows": context.deleted_rows,
        "unlinked_imports": _ordered(context.unlinked_imports),
        "checks": context.checks,
        "steps_run": steps_run,
        "steps_missing": steps_missing,
    }


def _lengths(entry: dict) -> dict:
    """A removed row's survivor and each field's length, never a value."""
    fields = {
        name: None if value is None else len(str(value)) for name, value in entry["row"].items()
    }
    return {"survivor_id": entry["survivor_id"], "fields": fields}


def stored_report(report: dict) -> dict:
    """The report without any text or path, and a count of each key left out."""
    dropped = Counter()

    def entries(rows: list[dict]) -> list[dict]:
        dropped.update(key for row in rows for key in row if key not in STORED_ENTRY_KEYS)
        return [{key: row[key] for key in row if key in STORED_ENTRY_KEYS} for row in rows]

    def counts(values: dict) -> dict:
        return {name: count for name, count in values.items() if isinstance(count, int)}

    stored = {}
    for name, section in report.items():
        if name in PLAIN_SECTIONS:
            stored[name] = section
        elif name in COUNT_SECTIONS:
            stored[name] = counts(section)
        elif name in ENTRY_LISTS:
            stored[name] = entries(section)
        elif name in FINDING_SECTIONS:
            stored[name] = {kind: entries(rows) for kind, rows in section.items()}
        elif name == "invariant_rows":
            stored[name] = {task: counts(rows) for task, rows in section.items()}
        elif name == "deleted_rows":
            stored[name] = {
                table: {key: _lengths(entry) for key, entry in rows.items()}
                for table, rows in section.items()
            }
        elif name == "repoint":
            stored[name] = {
                "moved": counts(section["moved"]),
                "dropped": entries(section["dropped"]),
                "cut_links": entries(section["cut_links"]),
            }
        else:
            dropped[name] += 1
    stored["dropped_keys"] = dict(dropped)
    return stored
