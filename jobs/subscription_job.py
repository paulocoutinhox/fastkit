import logging

from helpers.database.database_helper import AsyncSessionLocal
from helpers.scheduler_helper import app
from services.delivery_service import delivery_service
from services.reconciliation_service import reconciliation_service
from services.webhook_service import webhook_service

logger = logging.getLogger(__name__)


class SubscriptionJob:
    @staticmethod
    async def run_subscription_cycle(session) -> dict:
        """One pass in one order: the provider speaks before the clock closes anything, and what is still open is delivered."""
        reconciled = await reconciliation_service.reconcile_stale(session)
        expired = await delivery_service.expire_subscriptions(session)
        delivered = await delivery_service.process_due(session)
        grants = await delivery_service.retry_failed_grants(session)
        events = await webhook_service.retry_failed(session)

        return {"reconciled": reconciled, "expired": len(expired), "delivered": len(delivered), "retried_grants": len(grants), "retried_events": len(events)}

    @staticmethod
    @app.task("run_subscription_cycle", cron="*/5 * * * *", queue="subscription", timeout=290)
    async def subscription_cycle():
        async with AsyncSessionLocal() as session:
            closed = await webhook_service.close_exhausted(session)

            if closed:
                logger.info("[cron] closed %s notices whose last attempt never finished", closed)

            logger.info("[cron] subscription cycle: %s", await SubscriptionJob.run_subscription_cycle(session))
