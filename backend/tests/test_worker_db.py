from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.workers.db import close_db, get_db_session, init_db


class TestCloseDb:
    @pytest.mark.asyncio
    async def test_noop_on_empty_ctx(self):
        await close_db({})


class TestGetDbSession:
    def test_returns_session_from_factory(self):
        mock_session = MagicMock()
        ctx = {"db_session_factory": MagicMock(return_value=mock_session)}

        assert get_db_session(ctx) is mock_session

    def test_raises_runtime_error_before_init(self):
        with pytest.raises(RuntimeError, match="not initialized"):
            get_db_session({})


class TestDbLifecycleRoundTrip:
    @pytest.mark.asyncio
    async def test_init_then_get_session_then_close(self):
        mock_engine = MagicMock()
        mock_engine.dispose = AsyncMock()
        mock_session = MagicMock()
        mock_factory = MagicMock(return_value=mock_session)
        ctx: dict = {}

        with (
            patch("app.workers.db.create_async_engine", return_value=mock_engine),
            patch("app.workers.db.async_sessionmaker", return_value=mock_factory),
        ):
            await init_db(ctx)

        assert get_db_session(ctx) is mock_session

        await close_db(ctx)
        mock_engine.dispose.assert_awaited()

        with pytest.raises(RuntimeError, match="not initialized"):
            get_db_session(ctx)
