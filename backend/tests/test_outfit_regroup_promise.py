"""What the preview says is what apply leaves in the database (WAR-44)."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models.item import ClothingItem, ItemHistory
from app.models.notification import Notification
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem
from app.models.outfit_record import OutfitIdMap, OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.trip import Trip
from app.schemas.outfit_regroup import RegroupReport
from app.services.outfit_identity import counting_rule
from app.services.outfit_regroup_plan import plan_regroup
from app.services.outfit_regroup_service import regroup_items
from tests.outfit_migration_helpers import seed_user
from tests.test_outfit_merge_service import DAY, closet, outfit, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required
from tests.test_outfit_regroup_apply import apply, belt_history
from tests.test_outfit_regroup_preview import ids, keyed, preview, set_types, sock_pair
from tests.test_outfit_regroup_references import day, notification, open_today, trip

MARKED = datetime(2026, 3, 1, tzinfo=UTC)


async def rekey_only(db, user):
    shirt, pants, belt = await closet(db, user, "shirt", "pants", "belt")
    only = await keyed(db, user, [shirt, pants, belt], never_at=MARKED, rating=5)
    await wear(db, user, only, [shirt, pants, belt])
    return {"belt": True}


async def merge(db, user):
    first, second, grey, _navy = await sock_pair(db, user, rating=2, notes="one")
    (await db.get(Outfit, second)).notes = "two"
    relative = await seed_user(db)
    for outfit_id, rating in ((first, 1), (second, 4)):
        db.add(FamilyOutfitRating(outfit_id=outfit_id, user_id=relative.id, rating=rating))
    await wear(db, user, first, grey)
    return {"socks": False}


async def split_into_existing(db, user):
    _original, _other, _worn, pieces = await belt_history(db, user)
    existing = await outfit(db, user, pieces, 1, name="Night", rating=3)
    (await db.get(Outfit, existing)).identity_key = ",".join(ids(*pieces))
    return {"belt": True}


async def split_into_new(db, user):
    await belt_history(db, user)
    return {"belt": True}


async def two_sources_one_new(db, user):
    shirt, pants, brown, black, tan, socks = await closet(
        db, user, "shirt", "pants", "belt", "belt", "belt", "socks"
    )
    first = await keyed(db, user, [shirt, pants, brown])
    second = await outfit(db, user, [shirt, pants, tan], 1)
    (await db.get(Outfit, second)).identity_key = ",".join(ids(shirt, pants, tan))
    await wear(db, user, second, [shirt, pants, black], DAY)
    await wear(db, user, first, [shirt, pants, black, socks], DAY + timedelta(days=1))
    return {"belt": True}


async def split_and_merge(db, user):
    await set_types(db, user, {"socks": True})
    shirt, pants, brown, black, grey, navy = await closet(
        db, user, "shirt", "pants", "belt", "belt", "socks", "socks"
    )
    first = await keyed(db, user, [shirt, pants, brown, grey], rating=4)
    other = await keyed(db, user, [shirt, pants, brown, navy], day=1, never_at=MARKED)
    # History on both sides of the split and on the outfit that is merged away.
    await wear(db, user, other, [shirt, pants, brown, navy], DAY + timedelta(days=2))
    await suggestion(db, user, first)
    await suggestion(db, user, other)
    await wear(db, user, first, [shirt, pants, brown, grey])
    await wear(db, user, first, [shirt, pants, black, grey], DAY + timedelta(days=1))
    return {"socks": False, "belt": True}


async def swap(db, user):
    one, two = await closet(db, user, "shirt", "shirt")
    first = await outfit(db, user, [one], never_at=MARKED)
    second = await outfit(db, user, [two], 1, rating=5)
    for outfit_id, held in ((first, two), (second, one)):
        (await db.get(Outfit, outfit_id)).identity_key = str(held.id)
        await db.flush()
    return {"socks": False}


async def worn_rated_and_marked(db, user):
    first, _second, grey, _navy = await sock_pair(db, user, never_at=MARKED)
    (await db.get(Outfit, first)).rating = 5
    await wear(db, user, first, grey)
    return {"socks": False}


async def never_set_after_the_last_wear(db, user):
    first, _second, grey, _navy = await sock_pair(
        db, user, never_at=datetime(2030, 1, 1, tzinfo=UTC)
    )
    await wear(db, user, first, grey)
    return {"socks": False}


async def collapsed_wears(db, user):
    first, second, grey, navy = await sock_pair(db, user)
    await wear(db, user, first, grey, note="morning")
    await wear(db, user, second, navy, note="evening")
    return {"socks": False}


async def unowned_piece(db, user):
    from app.models.considering import ItemPurchase

    await set_types(db, user, {"socks": True})
    shirt, pants, grey, navy = await closet(db, user, "shirt", "pants", "socks", "socks")
    db.add(ItemPurchase(item_id=navy.id, state="considering"))
    await db.flush()
    await keyed(db, user, [shirt, pants, grey])
    await keyed(db, user, [shirt, pants, navy], day=1)
    await keyed(db, user, [shirt, pants], day=2, rating=4)
    return {"socks": False}


async def read(db, user_id):
    columns = (
        Outfit.id,
        Outfit.name,
        Outfit.occasion,
        Outfit.rating,
        Outfit.never_at,
        Outfit.notes,
    )
    outfits = {
        row.id: {**row._asdict(), "items": []}
        for row in await db.execute(select(*columns).where(Outfit.user_id == user_id))
    }
    for outfit_id, item_id in await db.execute(
        select(OutfitItem.outfit_id, OutfitItem.item_id).where(OutfitItem.outfit_id.in_(outfits))
    ):
        outfits[outfit_id]["items"].append(str(item_id))
    wears = {
        row.id: row
        for row in await db.execute(
            select(OutfitWear.id, OutfitWear.outfit_id, OutfitWear.local_date).where(
                OutfitWear.user_id == user_id
            )
        )
    }
    family = {
        row.id: row
        for row in await db.execute(
            select(FamilyOutfitRating.__table__).where(FamilyOutfitRating.outfit_id.in_(outfits))
        )
    }
    merged = dict(
        (
            await db.execute(
                select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id).where(
                    OutfitIdMap.user_id == user_id
                )
            )
        ).all()
    )
    history = dict(
        (
            await db.execute(
                select(ItemHistory.id, ItemHistory.outfit_wear_id)
                .join(OutfitWear, OutfitWear.id == ItemHistory.outfit_wear_id)
                .where(OutfitWear.user_id == user_id)
            )
        ).all()
    )
    return outfits, wears, family, merged, history


async def decorate(db, user):
    """A trip, a notification and a photo on every suggestion and wear there is."""
    wears = (
        await db.execute(
            select(OutfitWear.id, OutfitWear.outfit_id).where(OutfitWear.user_id == user.id)
        )
    ).all()
    for wear_id, outfit_id in wears:
        photo = {"image_path": f"{user.id}/{wear_id}.jpg"}
        db.add(OutfitPhoto(outfit_id=outfit_id, user_id=user.id, wear_id=wear_id, paths=photo))
        (await db.get(Outfit, outfit_id)).selfie_paths = photo
    suggested = (
        await db.execute(
            select(OutfitSuggestion.id, OutfitSuggestion.outfit_id).where(
                OutfitSuggestion.user_id == user.id
            )
        )
    ).all()
    for suggestion_id, outfit_id in suggested:
        await notification(db, user, outfit_id, suggestion_id)
        await trip(db, user, day(outfit_id, suggestion_id))


async def followed(db, user_id):
    """Everything that goes with a wear or a suggestion is on the same outfit as it."""
    suggested = dict(
        (
            await db.execute(
                select(OutfitSuggestion.id, OutfitSuggestion.outfit_id).where(
                    OutfitSuggestion.user_id == user_id
                )
            )
        ).all()
    )
    for outfit_id, suggestion_id in await db.execute(
        select(Notification.outfit_id, Notification.suggestion_id).where(
            Notification.user_id == user_id
        )
    ):
        assert outfit_id == suggested[suggestion_id]
    for days in await db.scalars(select(Trip.days).where(Trip.user_id == user_id)):
        for entry in days:
            assert entry["outfit_id"] == str(suggested[UUID(entry["suggestion_id"])])
    for photo_outfit, wear_outfit in await db.execute(
        select(OutfitPhoto.outfit_id, OutfitWear.outfit_id)
        .join(OutfitWear, OutfitWear.id == OutfitPhoto.wear_id)
        .where(OutfitPhoto.user_id == user_id)
    ):
        assert photo_outfit == wear_outfit


def built(before, after):
    """The preview's report, worked out from nothing but the two readings."""
    old_outfits, old_wears, old_family, _none, old_history = before
    outfits, wears, family, merged, history = after
    # Where each old wear is now: a combined one left its history rows on the one kept.
    now_on = {old_history[row]: history[row] for row in old_history}
    results, lost = [], defaultdict(list)
    for outfit_id, now in outfits.items():
        existed = outfit_id in old_outfits
        made_of = [outfit_id] if existed else []
        made_of += [old for old, new in merged.items() if new == outfit_id]
        moved = {}
        for wear_id, old in old_wears.items():
            source = old.outfit_id
            target = wears[now_on.get(wear_id, wear_id)].outfit_id
            if target == outfit_id and source != outfit_id and source not in made_of:
                held = moved.setdefault(source, [])
                if wear_id in wears:
                    held.append(str(wear_id))
        if not moved and len(made_of) < 2:
            if existed:
                assert (now["rating"], now["never_at"]) == (
                    old_outfits[outfit_id]["rating"],
                    old_outfits[outfit_id]["never_at"],
                )
            continue
        shown = str(outfit_id) if existed else None
        results.append(
            {
                "outfit_id": shown,
                "item_ids": sorted(now["items"]),
                "occasion": now["occasion"],
                "rating": now["rating"],
                "never_at": now["never_at"],
                "made_of": sorted(
                    (
                        {
                            "id": str(one),
                            "name": old_outfits[one]["name"],
                            "item_ids": sorted(old_outfits[one]["items"]),
                        }
                        for one in made_of
                    ),
                    key=str,
                ),
                "wears_moved_in": sorted(
                    (
                        {"from_outfit_id": str(source), "wear_ids": sorted(held)}
                        for source, held in moved.items()
                    ),
                    key=str,
                ),
            }
        )
        members = [old_outfits[one] for one in made_of]
        for row in members:
            if row["rating"] is not None and row["rating"] != now["rating"]:
                lost["ratings"].append({"outfit_id": str(row["id"]), "rating": row["rating"]})
            if row["never_at"] and now["never_at"] is None:
                lost["never_marks"].append(str(row["id"]))
        if existed:
            own = old_outfits[outfit_id]
            if own["rating"] is None and now["rating"] is not None:
                lost["gained_ratings"].append(
                    {"outfit_id": str(outfit_id), "rating": now["rating"]}
                )
            if own["never_at"] is None and now["never_at"] is not None:
                lost["gained_never_marks"].append(str(outfit_id))
        noted = [row for row in members if (row["notes"] or "").strip()]
        kept = (now["notes"] or "").strip()
        # Rewritten when what the database now shows is none of the old texts.
        if kept and noted and kept not in {row["notes"].strip() for row in noted}:
            lost["notes"] += [{"outfit_id": str(row["id"]), "notes": row["notes"]} for row in noted]
        lost["family_ratings"] += [
            {"outfit_id": str(row.outfit_id), "user_id": str(row.user_id), "rating": row.rating}
            for rating_id, row in old_family.items()
            if row.outfit_id in made_of and rating_id not in family
        ]
        sources = {*made_of, *moved}
        gone = {
            row.local_date
            for wear_id, row in old_wears.items()
            if wear_id not in wears and row.outfit_id in sources
        }
        held = {row.local_date for row in wears.values() if row.outfit_id == outfit_id}
        lost["same_day_wears"] += [
            {"outfit_id": shown, "item_ids": sorted(now["items"]), "date": day.isoformat()}
            for day in gone & held
        ]
    return results, lost


def comparable(results, lost):
    for result in results:
        result["item_ids"] = sorted(result["item_ids"])
        for one in result["made_of"]:
            one["item_ids"] = sorted(one["item_ids"])
        result["made_of"] = sorted(result["made_of"], key=str)
        for moved in result["wears_moved_in"]:
            moved["wear_ids"] = sorted(moved["wear_ids"])
        result["wears_moved_in"] = sorted(result["wears_moved_in"], key=str)
        if isinstance(result["never_at"], str):
            result["never_at"] = datetime.fromisoformat(result["never_at"])
    for entry in lost.get("same_day_wears", []):
        entry["item_ids"] = sorted(entry["item_ids"])
    names = (
        "ratings",
        "notes",
        "never_marks",
        "family_ratings",
        "same_day_wears",
        "gained_ratings",
        "gained_never_marks",
    )
    return sorted(results, key=str), {name: sorted(lost.get(name, []), key=str) for name in names}


@pytest.mark.parametrize(
    "setup",
    [
        rekey_only,
        merge,
        split_into_existing,
        split_into_new,
        two_sources_one_new,
        split_and_merge,
        swap,
        worn_rated_and_marked,
        never_set_after_the_last_wear,
        collapsed_wears,
        unowned_piece,
    ],
    ids=lambda setup: setup.__name__,
)
async def test_apply_leaves_what_the_preview_said(
    client, auth_headers, db_session, test_user, setup
):
    user_id = test_user.id
    types = await setup(db_session, test_user)
    await decorate(db_session, test_user)
    held = await db_session.scalars(select(Outfit.id).where(Outfit.user_id == user_id))
    offered = [await open_today(db_session, test_user, outfit_id) for outfit_id in list(held)]
    await db_session.commit()
    before = await read(db_session, user_id)
    report = await preview(client, auth_headers, types)

    response = await apply(client, auth_headers, types, token=report["token"])

    assert response.status_code == 200, response.text
    after = await read(db_session, user_id)
    await followed(db_session, user_id)
    # An option closes exactly when the outfit it ends on is marked Never, so the merge and
    # the plan agree on the marks.
    for status, never_at in await db_session.execute(
        select(OutfitSuggestion.status, Outfit.never_at)
        .join(Outfit, Outfit.id == OutfitSuggestion.outfit_id)
        .where(OutfitSuggestion.id.in_(offered))
    ):
        assert (status == "skipped") is (never_at is not None)
    assert comparable(report["results"], report["lost"]) == comparable(*built(before, after))
    saved = await db_session.scalar(
        select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
    )
    assert saved == types


async def sock_becomes_shoe(db, user, *, existing=None, **held):
    """An outfit worn with two pairs of socks, one of which turns out to be shoes."""
    shirt, pants, grey, navy = await closet(db, user, "shirt", "pants", "socks", "socks")
    first = await keyed(db, user, [shirt, pants, grey], **held)
    relative = await seed_user(db)
    db.add(FamilyOutfitRating(outfit_id=first, user_id=relative.id, rating=4, updated_at=MARKED))
    await wear(db, user, first, [shirt, pants, grey])
    await wear(db, user, first, [shirt, pants, navy], DAY + timedelta(days=1))
    (await db.get(ClothingItem, navy.id)).type = "shoes"
    await db.flush()
    if existing is not None:
        target = await keyed(db, user, [shirt, pants, navy], day=1, **existing)
        db.add(FamilyOutfitRating(outfit_id=target, user_id=relative.id, rating=1))
        await db.flush()
    return [navy.id]


async def typed_split(db, user):
    return await sock_becomes_shoe(
        db, user, rating=5, notes="Office", never_at=datetime(2030, 1, 1, tzinfo=UTC)
    )


async def typed_split_mark_before_a_good_rating(db, user):
    return await sock_becomes_shoe(
        db, user, rating=5, rated_at=MARKED + timedelta(days=1), never_at=MARKED
    )


async def typed_split_into_older_rating(db, user):
    return await sock_becomes_shoe(
        db,
        user,
        rating=5,
        rated_at=MARKED,
        notes="Moved",
        existing={"rating": 2, "rated_at": MARKED - timedelta(days=1), "notes": "Own"},
    )


async def typed_split_into_newer_rating(db, user):
    return await sock_becomes_shoe(
        db,
        user,
        rating=5,
        rated_at=MARKED,
        existing={"rating": 2, "rated_at": MARKED + timedelta(days=1)},
    )


async def typed_two_sources(db, user):
    shirt, pants, grey, navy, green = await closet(
        db, user, "shirt", "pants", "socks", "socks", "socks"
    )
    first = await keyed(db, user, [shirt, pants, grey], rating=5, rated_at=MARKED, notes="one")
    second = await outfit(db, user, [shirt, pants, green], 1, rating=1, notes="two")
    (await db.get(Outfit, second)).identity_key = ",".join(ids(shirt, pants, green))
    await wear(db, user, first, [shirt, pants, navy])
    await wear(db, user, second, [shirt, pants, navy], DAY + timedelta(days=1))
    (await db.get(ClothingItem, navy.id)).type = "shoes"
    await db.flush()
    return [navy.id]


async def typed_back_with_agent_lines(db, user):
    """Split once already, so the change back joins two sides holding the same words."""
    changed = await sock_becomes_shoe(
        db, user, notes="Agent tip\nMine", source_payload={"notes": "Agent tip"}
    )
    await regroup_items(db, user, changed, split_keeps_values=True)
    (await db.get(ClothingItem, changed[0])).type = "socks"
    await db.flush()
    return changed


@pytest.mark.parametrize(
    "setup",
    [
        typed_back_with_agent_lines,
        typed_split,
        typed_split_mark_before_a_good_rating,
        typed_split_into_older_rating,
        typed_split_into_newer_rating,
        typed_two_sources,
    ],
    ids=lambda setup: setup.__name__,
)
async def test_a_type_change_leaves_what_its_plan_said(db_session, test_user, setup):
    user_id = test_user.id
    changed = await setup(db_session, test_user)
    await decorate(db_session, test_user)
    held = await db_session.scalars(select(Outfit.id).where(Outfit.user_id == user_id))
    offered = [await open_today(db_session, test_user, outfit_id) for outfit_id in list(held)]
    await db_session.commit()
    before = await read(db_session, user_id)
    plan = await plan_regroup(
        db_session, user_id, counting_rule({}), changed, split_keeps_values=True
    )
    report = RegroupReport.of(plan, {}).model_dump(mode="json")

    await regroup_items(db_session, test_user, changed, split_keeps_values=True)
    await db_session.commit()

    after = await read(db_session, user_id)
    await followed(db_session, user_id)
    for status, never_at in await db_session.execute(
        select(OutfitSuggestion.status, Outfit.never_at)
        .join(Outfit, Outfit.id == OutfitSuggestion.outfit_id)
        .where(OutfitSuggestion.id.in_(offered))
    ):
        assert (status == "skipped") is (never_at is not None)
    assert comparable(report["results"], report["lost"]) == comparable(*built(before, after))
