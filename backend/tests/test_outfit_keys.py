"""Test-built outfits get an identity key; app-built ones without one still fail."""

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.item import ClothingItem
from app.models.outfit import Outfit
from app.models.user import User
from app.services.external_outfit_service import ExternalOutfitService
from tests.identity_helpers import add_users_with_identities


async def _user(db_session) -> User:
    name = uuid4().hex
    user = User(external_id=name, email=f"{name}@example.com", display_name="Keys")
    await add_users_with_identities(db_session, user)
    return user


async def test_an_outfit_a_test_builds_inserts(db_session):
    user = await _user(db_session)
    outfit = Outfit(user_id=user.id, occasion="casual")
    db_session.add(outfit)

    await db_session.flush()

    assert outfit.identity_key


async def test_an_outfit_the_app_builds_without_a_key_is_refused(db_session):
    user = await _user(db_session)
    shirt = ClothingItem(user_id=user.id, type="shirt", image_path="shirt.jpg", status="ready")
    coat = ClothingItem(user_id=user.id, type="jacket", image_path="coat.jpg", status="ready")
    db_session.add_all([shirt, coat])
    await db_session.flush()

    with pytest.raises(IntegrityError, match="identity_key"):
        await ExternalOutfitService(db_session).create_pairing(
            user,
            source_item_id=shirt.id,
            item_ids=[coat.id],
            scheduled_for=date(2026, 1, 1),
        )
