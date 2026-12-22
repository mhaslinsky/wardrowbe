import argparse
import asyncio
import json
import sys

from app.database import engine
from app.services.outfit_migration import STEPS, MigrationRefusedError, run_migration


async def migrate(*, apply: bool) -> dict:
    try:
        return await run_migration(engine, apply=apply, steps=STEPS)
    finally:
        await engine.dispose()


def main() -> int:
    """Print the run's report; a refusal or failure changes nothing and exits nonzero."""
    parser = argparse.ArgumentParser(description="Merge duplicate outfits into one record each")
    parser.add_argument(
        "--apply", action="store_true", help="commit the changes; without it, nothing is written"
    )
    arguments = parser.parse_args()
    try:
        report = asyncio.run(migrate(apply=arguments.apply))
    except MigrationRefusedError as refusal:
        print(refusal, file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Outfit migration failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
