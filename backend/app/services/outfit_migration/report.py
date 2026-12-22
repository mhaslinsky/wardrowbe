"""The JSON report of a run, in a fixed order so two runs can be compared."""

from app.services.outfit_migration.context import MigrationContext

SCHEMA_VERSION = 1


def build_report(
    context: MigrationContext, *, mode: str, steps_run: list[str], steps_missing: list[str]
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "checks": context.checks,
        "steps_run": steps_run,
        "steps_missing": steps_missing,
    }
