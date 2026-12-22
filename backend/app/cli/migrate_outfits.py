import argparse
import asyncio
import json
import sys

from sqlalchemy.exc import DBAPIError

from app.database import engine
from app.services.outfit_migration import STEPS, MigrationRefusedError, run_migration
from app.services.outfit_migration.checks import MigrationCheckError

FAILED, REFUSED = 1, 3
LISTED_IDS = 50


async def migrate(*, apply: bool) -> dict:
    # Echoed SQL carries row values, and goes to stdout.
    engine.sync_engine.echo = False
    try:
        return await run_migration(engine, apply=apply, steps=STEPS)
    finally:
        try:
            await engine.dispose()
        except Exception as error:
            # The run has already ended one way or the other; this must not change which.
            print(f"Closing the database failed: {type(error).__name__}", file=sys.stderr)


def database_state(error: DBAPIError) -> str:
    cause = getattr(error.orig, "__cause__", None)
    return (
        f"{type(error).__name__}: SQLSTATE {getattr(error.orig, 'sqlstate', None)}, "
        f"constraint {getattr(cause, 'constraint_name', None)}"
    )


def describe(error: Exception) -> list[str]:
    """What failed, without any stored value: an error's own text can hold row data."""
    phase = getattr(error, "migration_phase", "startup")
    lines = [f"Outfit migration failed in {phase}."]
    if isinstance(error, MigrationCheckError):
        for name, rows in error.failures.items():
            lines.append(f"{name} ({len(rows)}): {', '.join(rows[:LISTED_IDS])}")
        if error.interrupted:
            cause = error.__cause__
            what = database_state(cause) if isinstance(cause, DBAPIError) else error.interrupted
            lines.append(f"A later check could not run: {what}")
    elif isinstance(error, DBAPIError):
        lines.append(database_state(error))
    else:
        lines.append(type(error).__name__)
    if phase == "commit":
        lines.append(
            "The commit was not confirmed. A row in outfit_migration_runs means it happened."
        )
    else:
        lines.append("The run was rolled back.")
    return lines


def partial_note() -> str | None:
    if missing := [step.task for step in STEPS if not step.built]:
        return f"This dry run is partial, steps not built: {', '.join(missing)}"
    return None


def main() -> int:
    """Print the run's report; a refusal or failure changes nothing and exits nonzero."""
    parser = argparse.ArgumentParser(
        description="Merge duplicate outfits into one record each", allow_abbrev=False
    )
    parser.add_argument(
        "--apply", action="store_true", help="commit the changes; without it, nothing is written"
    )
    arguments = parser.parse_args()
    try:
        report = asyncio.run(migrate(apply=arguments.apply))
        printed = json.dumps(report, indent=2)
    except MigrationRefusedError as refusal:
        print(refusal, file=sys.stderr)
        return REFUSED
    except Exception as error:
        print("\n".join(describe(error)), file=sys.stderr)
        if not arguments.apply and (note := partial_note()):
            print(note, file=sys.stderr)
        return FAILED
    if note := partial_note():
        print(note, file=sys.stderr)
    print(printed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
