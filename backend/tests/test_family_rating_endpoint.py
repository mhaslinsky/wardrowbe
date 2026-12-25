from datetime import date
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import create_access_token
from app.models.family import Family
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.user import User
from tests.identity_helpers import add_users_with_identities


def _make_item(user_id) -> ClothingItem:
    return ClothingItem(
        user_id=user_id,
        type="shirt",
        image_path=f"test/{uuid4()}.jpg",
        status=ItemStatus.ready,
    )


def _make_outfit(user_id, items: list[ClothingItem]) -> Outfit:
    return Outfit(
        user_id=user_id,
        occasion="casual",
        scheduled_for=date.today(),
        status=OutfitStatus.pending,
        source=OutfitSource.on_demand,
        items=[
            OutfitItem(item_id=item.id, position=position) for position, item in enumerate(items)
        ],
    )


class TestFamilyRatingEndpoint:
    @pytest.mark.asyncio
    async def test_cannot_rate_own_outfit(
        self, client: AsyncClient, test_user, auth_headers, db_session: AsyncSession
    ):
        family = Family(
            name="Test Family", invite_code=f"FAM{uuid4().hex[:6]}", created_by=test_user.id
        )
        db_session.add(family)
        await db_session.flush()

        test_user.family_id = family.id
        await db_session.flush()

        item = _make_item(test_user.id)
        db_session.add(item)
        await db_session.flush()

        outfit = _make_outfit(test_user.id, [item])
        db_session.add(outfit)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/outfits/{outfit.id}/family-rating",
            json={"rating": 5},
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert "Cannot rate your own" in response.json()["detail"]

    @pytest.mark.asyncio
    async def test_family_member_can_rate(
        self, client: AsyncClient, test_user, db_session: AsyncSession
    ):
        family = Family(
            name="Test Family", invite_code=f"FAM{uuid4().hex[:6]}", created_by=test_user.id
        )
        db_session.add(family)
        await db_session.flush()

        test_user.family_id = family.id

        rater = User(
            id=uuid4(),
            external_id=f"rater-{uuid4()}",
            email=f"rater-{uuid4()}@example.com",
            display_name="Family Rater",
            timezone="UTC",
            is_active=True,
            family_id=family.id,
        )
        (rater_identity,) = await add_users_with_identities(db_session, rater)
        await db_session.flush()

        item = _make_item(test_user.id)
        db_session.add(item)
        await db_session.flush()

        outfit = _make_outfit(test_user.id, [item])
        db_session.add(outfit)
        await db_session.commit()

        rater_token = create_access_token(rater.id, rater_identity.id)
        rater_headers = {"Authorization": f"Bearer {rater_token}"}

        response = await client.post(
            f"/api/v1/outfits/{outfit.id}/family-rating",
            json={"rating": 4, "comment": "Looks great!"},
            headers=rater_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["rating"] == 4
        assert data["comment"] == "Looks great!"

    @pytest.mark.asyncio
    async def test_non_family_member_cannot_rate(
        self, client: AsyncClient, test_user, db_session: AsyncSession
    ):
        item = _make_item(test_user.id)
        db_session.add(item)
        await db_session.flush()

        outfit = _make_outfit(test_user.id, [item])
        db_session.add(outfit)

        outsider = User(
            id=uuid4(),
            external_id=f"outsider-{uuid4()}",
            email=f"outsider-{uuid4()}@example.com",
            display_name="Outsider",
            timezone="UTC",
            is_active=True,
        )
        (outsider_identity,) = await add_users_with_identities(db_session, outsider)
        await db_session.commit()

        outsider_token = create_access_token(outsider.id, outsider_identity.id)
        outsider_headers = {"Authorization": f"Bearer {outsider_token}"}

        response = await client.post(
            f"/api/v1/outfits/{outfit.id}/family-rating",
            json={"rating": 3},
            headers=outsider_headers,
        )
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test_rating_upsert(self, client: AsyncClient, test_user, db_session: AsyncSession):
        family = Family(
            name="Test Family", invite_code=f"FAM{uuid4().hex[:6]}", created_by=test_user.id
        )
        db_session.add(family)
        await db_session.flush()

        test_user.family_id = family.id

        rater = User(
            id=uuid4(),
            external_id=f"rater-{uuid4()}",
            email=f"rater-{uuid4()}@example.com",
            display_name="Rater",
            timezone="UTC",
            is_active=True,
            family_id=family.id,
        )
        (rater_identity,) = await add_users_with_identities(db_session, rater)
        await db_session.flush()

        item = _make_item(test_user.id)
        db_session.add(item)
        await db_session.flush()

        outfit = _make_outfit(test_user.id, [item])
        db_session.add(outfit)
        await db_session.commit()

        rater_token = create_access_token(rater.id, rater_identity.id)
        rater_headers = {"Authorization": f"Bearer {rater_token}"}

        # First rating
        response = await client.post(
            f"/api/v1/outfits/{outfit.id}/family-rating",
            json={"rating": 3},
            headers=rater_headers,
        )
        assert response.status_code == 200
        assert response.json()["rating"] == 3

        # Update (upsert)
        response = await client.post(
            f"/api/v1/outfits/{outfit.id}/family-rating",
            json={"rating": 5, "comment": "Changed my mind!"},
            headers=rater_headers,
        )
        assert response.status_code == 200
        assert response.json()["rating"] == 5
        assert response.json()["comment"] == "Changed my mind!"
