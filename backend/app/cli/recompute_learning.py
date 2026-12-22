import argparse
import asyncio
import sys

from sqlalchemy import select

from app.database import async_session_maker, engine
from app.models.user import User
from app.services.learning_service import LearningService


async def recompute_all() -> int:
    """Rebuild every active user's learning, returning the process exit code."""
    rebuilt = 0
    failed = 0
    try:
        async with async_session_maker() as db:
            user_ids = list(await db.scalars(select(User.id).where(User.is_active.is_(True))))
        if not user_ids:
            # At the cutover an empty result means the command reached the wrong database.
            print("Learning recompute found no active users", file=sys.stderr)
            return 1
        for user_id in user_ids:
            try:
                async with async_session_maker() as db:
                    await LearningService(db).recompute_learning_profile(user_id)
                rebuilt += 1
            except Exception as error:
                failed += 1
                print(f"{user_id}: {type(error).__name__}: {error}", file=sys.stderr)
    finally:
        await engine.dispose()
    print(f"Rebuilt: {rebuilt}, failed: {failed}")
    return 1 if failed else 0


def main() -> int:
    """Run the recompute, reporting a failure to reach the users as nonzero."""
    argparse.ArgumentParser(description="Recompute learning for every active user").parse_args()
    try:
        return asyncio.run(recompute_all())
    except Exception as error:
        print(f"Learning recompute failed: {type(error).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
