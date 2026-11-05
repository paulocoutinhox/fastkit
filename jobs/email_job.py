import logging

from helpers.database.database_helper import AsyncSessionLocal
from helpers.scheduler_helper import app
from services.email_service import PASS_SECONDS, email_service

logger = logging.getLogger(__name__)


class EmailJob:
    @staticmethod
    @app.task("send_pending_emails", cron="*/2 * * * *", queue="email", timeout=PASS_SECONDS)
    async def send_pending_emails():
        """The pass reclaims before it sends, and it is the job that does it because one occurrence of a job is claimed by one node."""
        async with AsyncSessionLocal() as session:
            reclaimed = await email_service.reclaim_abandoned(session)

            if reclaimed:
                logger.info("[cron] handed %s abandoned emails back to the queue", reclaimed)

            logger.info("[cron] sent %s pending emails", len(await email_service.process_pending(session)))
