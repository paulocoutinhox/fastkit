"""The queue of this application, the worker of this copy, and the trail every run leaves."""

import logging
from datetime import timedelta

from queuefy.app import Queuefy
from queuefy.run import Run
from queuefy.store.sqlalchemy import SqlAlchemyStore
from queuefy.worker import Worker

from enums.log_category import LogCategory
from enums.log_level import LogLevel
from helpers.database.database_helper import AsyncSessionLocal, async_engine
from helpers.settings import settings
from services.system_log_service import system_log_service

logger = logging.getLogger(__name__)

# The runs live in the application database, so every node sees the same schedule and only one of them claims each pass.
store = SqlAlchemyStore(async_engine)
app = Queuefy(store)


class SchedulerHelper:
    @staticmethod
    def served_queues() -> tuple[str, ...]:
        """An instance serves only the queues it was given, which is how the work is split between nodes instead of doubled."""
        return tuple(settings.cron_queues) if settings.cron_queues else tuple(sorted({task.queue for task in app.tasks.values()}))

    @staticmethod
    def build_worker() -> Worker:
        """The worker of this instance, serving the queues it was told to and reporting every run to the audit trail."""
        # The library prunes settled runs after its own week unless told not to, and how long this application keeps them is the retention setting.
        worker = Worker(app, queues=SchedulerHelper.served_queues(), concurrency=settings.cron_concurrency, poll=settings.cron_poll_seconds, lease=timedelta(seconds=settings.cron_lease_seconds), keep=None)

        worker.on_start(SchedulerHelper.started)
        worker.on_finish(SchedulerHelper.finished)
        worker.on_error(SchedulerHelper.failed)

        return worker

    @staticmethod
    async def record(name: str, level: LogLevel, description: str, meta: dict) -> None:
        async with AsyncSessionLocal() as session:
            await system_log_service.record(session, None, None, level, LogCategory.CRON, description, {"job": name, **meta})

    @staticmethod
    async def started(run: Run) -> None:
        await SchedulerHelper.record(run.name, LogLevel.INFO, f'Scheduled service "{run.name}" started', {"attempt": run.attempts})

    @staticmethod
    async def finished(run: Run, result, seconds: float) -> None:
        await SchedulerHelper.record(run.name, LogLevel.SUCCESS, f'Scheduled service "{run.name}" finished', {"duration": round(seconds, 3)})

    @staticmethod
    async def failed(run: Run, error: Exception, seconds: float, retrying: bool) -> None:
        # The library only tells its listeners, so the stack goes to the log here, where the error tracker reads it and where it survives a database the audit trail cannot reach.
        logger.error('[cron] scheduled service "%s" failed', run.name, exc_info=error)

        await SchedulerHelper.record(run.name, LogLevel.ERROR, f'Scheduled service "{run.name}" failed', {"duration": round(seconds, 3), "error": str(error), "retrying": retrying})
