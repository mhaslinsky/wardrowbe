from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient, Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem, ItemStatus
from app.workers.background_removal import remove_item_background_job

IMAGE_JOB_ID = "test-image-job"


async def queue_for_worker(db_session: AsyncSession, item_id, kind: str) -> dict:
    """Put the item in the state an enqueued image job finds it in, and return its job ctx."""
    await db_session.execute(
        update(ClothingItem)
        .where(ClothingItem.id == item_id)
        .values(status=ItemStatus.processing, processing_kind=kind, ai_job_id=IMAGE_JOB_ID)
    )
    await db_session.commit()
    return {"job_id": IMAGE_JOB_ID}


async def remove_background_on_worker(
    client: AsyncClient, headers, db_session: AsyncSession, item_id, body: dict | None = None
) -> tuple[Response, dict | None]:
    """Post remove-background and run the job it queued.

    Returns the item as GET shows it afterwards and the job result, or the failed
    POST response and None when nothing was queued.
    """
    redis = AsyncMock()
    redis.enqueue_job.side_effect = lambda *args, **kwargs: MagicMock(job_id=kwargs["_job_id"])
    with patch("app.api.items.create_pool", AsyncMock(return_value=redis)):
        response = await client.post(
            f"/api/v1/items/{item_id}/remove-background", json=body or {}, headers=headers
        )
    if response.status_code != 200:
        return response, None

    (_, *job_args), job_kwargs = redis.enqueue_job.await_args
    with (
        patch("app.workers.background_removal.get_db_session", return_value=db_session),
        patch.object(db_session, "close", new_callable=AsyncMock),
    ):
        result = await remove_item_background_job(
            {"job_id": job_kwargs["_job_id"]}, *job_args, final_status=job_kwargs["final_status"]
        )
    return await client.get(f"/api/v1/items/{item_id}", headers=headers), result
