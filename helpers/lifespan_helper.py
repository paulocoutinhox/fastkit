"""What the process does when it starts and what it stops before it ends."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

# Importing a job is what declares it on the queue, and this is what runs a worker over them, so the two travel together.
import jobs.email_job  # noqa: F401
import jobs.event_job  # noqa: F401
import jobs.retention_job  # noqa: F401
import jobs.storage_job  # noqa: F401
import jobs.subscription_job  # noqa: F401
from helpers.database.database_helper import async_engine
from helpers.database.schema_helper import SchemaHelper
from helpers.scheduler_helper import SchedulerHelper
from helpers.settings import settings

# What the published configuration writes where a secret goes, so an installation that never filled it in is one that says so.
PLACEHOLDER = "change-me"

logger = logging.getLogger(__name__)


class LifespanHelper:
    @staticmethod
    def refuse_a_secret_this_repository_publishes() -> None:
        """Every signed cookie and every stored credential rests on these, and the value the template ships is one anybody can read here."""
        carried = {"security.secret_key": settings.security.secret_key} | {f"security.encryption_keys[{index}]": key for index, key in enumerate(settings.security.encryption_keys)}
        named = sorted(name for name, value in carried.items() if PLACEHOLDER in value)

        if named:
            raise RuntimeError(f"{', '.join(named)} still carries the placeholder this repository publishes, and no environment serves with a secret anybody can read")

    @staticmethod
    def announce_a_worker_that_stopped(polling: asyncio.Task) -> None:
        """A task nobody is awaiting keeps what it raised to itself, and a node whose cron died looks exactly like one with nothing to do."""
        if polling.cancelled() or polling.exception() is None:
            return

        logger.error("[cron] the worker stopped, and nothing is scheduled on this node any more", exc_info=polling.exception())

    @staticmethod
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        LifespanHelper.refuse_a_secret_this_repository_publishes()

        try:
            await SchemaHelper.create_schema()

            if not settings.cron_enabled:
                yield

                return

            worker = SchedulerHelper.build_worker()
            logger.info("[cron] %s serving %s", worker.name, ", ".join(worker.queues))
            polling = asyncio.create_task(worker.run())
            polling.add_done_callback(LifespanHelper.announce_a_worker_that_stopped)

            try:
                yield
            finally:
                # What is already running is given the chance to finish, so a deploy never cuts a pass in half.
                worker.stop()

                # One that stopped on its own was already read by the callback, and awaiting it again would raise on the way out.
                if not polling.done():
                    await polling
        finally:
            await async_engine.dispose()
