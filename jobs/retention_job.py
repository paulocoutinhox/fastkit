import logging

from helpers.database.database_helper import AsyncSessionLocal
from helpers.scheduler_helper import app
from services.retention_service import retention_service

logger = logging.getLogger(__name__)


class RetentionJob:
    @staticmethod
    @app.task("discard_expired_records", cron="20 4 * * *", queue="retention", timeout=3600)
    async def discard_expired_records():
        async with AsyncSessionLocal() as session:
            logger.info("[cron] retention: %s", await retention_service.discard(session))
