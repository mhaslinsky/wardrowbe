"""Test-built outfits get an identity key; app-built ones without one still fail."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.outfit import Outfit
from app.models.user import User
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


async def test_an_outfit_built_outside_the_tests_without_a_key_is_refused(db_session):
    user = await _user(db_session)
    # Compiled under another file name, so it counts as built by the app and no writer is needed.
    constructor = compile("Outfit(user_id=user_id, occasion='casual')", "app_writer.py", "eval")
    db_session.add(eval(constructor, {"Outfit": Outfit, "user_id": user.id}))

    with pytest.raises(IntegrityError, match="identity_key"):
        await db_session.flush()
