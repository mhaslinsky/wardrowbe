"""The JSON report of a run, in a fixed order so two runs can be compared."""

import json

from app.services.outfit_migration.context import MigrationContext

SCHEMA_VERSION = 1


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
        "unlinked_imports": _ordered(context.unlinked_imports),
        "checks": context.checks,
        "steps_run": steps_run,
        "steps_missing": steps_missing,
    }
