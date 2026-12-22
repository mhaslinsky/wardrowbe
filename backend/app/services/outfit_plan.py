"""Which outfits become which, shared by the migration and by later folds and regroups."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class OutfitGroup:
    identity_key: str
    survivor_id: UUID
    # Survivor first, then the merged outfits in the order they were created.
    member_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class OutfitPlan:
    user_id: UUID
    groups: Sequence[OutfitGroup]

    @property
    def id_map(self) -> dict[UUID, UUID]:
        """Every old outfit ID to the outfit that now stands for it, itself if unmerged."""
        return {member: group.survivor_id for group in self.groups for member in group.member_ids}
