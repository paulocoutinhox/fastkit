import logging

from helpers.database.database_helper import AsyncSessionLocal
from helpers.scheduler_helper import app
from services.app_event_service import app_event_service

logger = logging.getLogger(__name__)


class EventJob:
    @staticmethod
    @app.task("process_pending_events", cron="*/10 * * * *", queue="event", timeout=590)
    async def process_pending_events():
        async with AsyncSessionLocal() as session:
            closed = await app_event_service.close_exhausted(session)

            if closed:
                logger.info("[cron] closed %s reported events whose last attempt never finished", closed)

            logger.info("[cron] processed %s reported events", len(await app_event_service.process_pending(session)))
