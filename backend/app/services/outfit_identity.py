from collections.abc import Iterable, Mapping
from typing import Protocol
from uuid import UUID

from app.utils.garment_vocabulary import ITEM_ROLE

_RIDE_ALONG_ROLES = frozenset({"socks", "neckwear", "accessory", "underwear"})


class OutfitIdentityItem(Protocol):
    @property
    def id(self) -> UUID: ...

    @property
    def type(self) -> str: ...


def default_ride_along_types() -> frozenset[str]:
    """The item types that do not count toward an outfit unless a user's settings say so."""
    return frozenset(kind for kind, role in ITEM_ROLE.items() if role in _RIDE_ALONG_ROLES)


def outfit_identity_key(
    items: Iterable[OutfitIdentityItem],
    type_settings: Mapping[str, bool] | None,
    outfit_id: UUID,
) -> str:
    """Join sorted, distinct counting item UUIDs with commas.

    Use every item UUID if none count, or the outfit UUID itself if there are no items.
    """
    overrides = type_settings if type_settings is not None else {}
    ride_alongs = default_ride_along_types()
    all_ids = set()
    counting_ids = set()
    for item in items:
        item_id = str(item.id)
        all_ids.add(item_id)
        if overrides.get(item.type, item.type not in ride_alongs):
            counting_ids.add(item_id)
    return ",".join(sorted(counting_ids or all_ids)) if all_ids else str(outfit_id)
