from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Protocol
from uuid import UUID

from app.utils.garment_vocabulary import ITEM_ROLE

_RIDE_ALONG_ROLES = frozenset({"socks", "neckwear", "accessory", "underwear"})
# The least an outfit is made of, so no setting can stop these counting.
_MINIMUM_ROLES = frozenset({"base_top", "bottom", "suit", "full_body", "footwear"})


class OutfitIdentityItem(Protocol):
    @property
    def id(self) -> UUID: ...

    @property
    def type(self) -> str: ...


def default_ride_along_types() -> frozenset[str]:
    """The item types that do not count toward an outfit unless a user's settings say so."""
    return frozenset(kind for kind, role in ITEM_ROLE.items() if role in _RIDE_ALONG_ROLES)


def minimum_counting_types() -> frozenset[str]:
    """The item types that always count toward an outfit."""
    return frozenset(kind for kind, role in ITEM_ROLE.items() if role in _MINIMUM_ROLES)


def counting_rule(
    type_settings: Mapping[str, bool] | None,
) -> Callable[[OutfitIdentityItem], bool]:
    """Whether a piece counts toward its outfit, under these settings."""
    overrides = type_settings if type_settings is not None else {}
    ride_alongs = default_ride_along_types()
    minimum = minimum_counting_types()
    return lambda item: (
        item.type in minimum or overrides.get(item.type, item.type not in ride_alongs)
    )


def key_for_rule(
    items: Iterable[OutfitIdentityItem],
    counts: Callable[[OutfitIdentityItem], bool],
    outfit_id: UUID,
) -> str:
    """Join sorted, distinct counting item UUIDs with commas.

    Use every item UUID if none count, or the outfit UUID itself if there are no items.
    """
    all_ids = set()
    counting_ids = set()
    for item in items:
        item_id = str(item.id)
        all_ids.add(item_id)
        if counts(item):
            counting_ids.add(item_id)
    return ",".join(sorted(counting_ids or all_ids)) if all_ids else str(outfit_id)


def key_keeping_unowned(
    items: Iterable[OutfitIdentityItem],
    counts: Callable[[OutfitIdentityItem], bool],
    outfit_id: UUID,
    unowned: Collection[UUID],
) -> str:
    """The key of these pieces, plus every one not owned yet."""
    held = list(items)
    key = key_for_rule(held, counts, outfit_id)
    # A piece not owned yet always counts, so no outfit without it can match.
    extra = {str(item.id) for item in held if item.id in unowned}
    return ",".join(sorted({*key.split(","), *extra})) if extra else key


def outfit_identity_key(
    items: Iterable[OutfitIdentityItem],
    type_settings: Mapping[str, bool] | None,
    outfit_id: UUID,
) -> str:
    return key_for_rule(items, counting_rule(type_settings), outfit_id)
