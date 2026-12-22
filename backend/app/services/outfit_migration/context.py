"""What the steps share. Plain values only, never ORM objects."""

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class MigrationContext:
    session: AsyncSession
    checks: list[str] = field(default_factory=list)
