import asyncio

import pytest_asyncio


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def session_fixture_loop():
    return asyncio.get_running_loop()


@pytest_asyncio.fixture
async def function_fixture_loop():
    return asyncio.get_running_loop()


async def test_session_and_function_fixtures_share_test_loop(
    session_fixture_loop, function_fixture_loop
):
    assert asyncio.get_running_loop() is session_fixture_loop
    assert function_fixture_loop is session_fixture_loop
