"""The engine, the session and the two writes that settle a race instead of failing one."""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, AsyncIterator
from urllib.parse import urlsplit, urlunsplit

from fastapi import Depends
from sqlalchemy import Select, case, event, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from config.database_settings import DatabaseSettings
from helpers.database.drop_dialect import DropDialect
from helpers.errors.conflict_error import ConflictError
from helpers.settings import settings

DROP_DIALECTS = {"sqlite": DropDialect("PRAGMA foreign_keys=OFF", "PRAGMA foreign_keys=ON"), "mysql": DropDialect("SET FOREIGN_KEY_CHECKS=0", "SET FOREIGN_KEY_CHECKS=1"), "postgresql": DropDialect("SET session_replication_role = replica", "SET session_replication_role = origin", cascade=True)}


logger = logging.getLogger(__name__)


class DatabaseHelper:
    @staticmethod
    def is_sqlite(url: str) -> bool:
        return url.startswith("sqlite")

    @staticmethod
    def build_engine_options(database: DatabaseSettings) -> dict:
        """SQLite is a file the tests recreate constantly so it keeps no pool, while a server engine is sized and recycled."""
        options = {"echo": database.echo, "pool_pre_ping": True, "hide_parameters": True}

        if DatabaseHelper.is_sqlite(database.url):
            options["poolclass"] = NullPool

            return options

        options["pool_size"] = database.pool_size
        options["max_overflow"] = database.max_overflow
        options["pool_recycle"] = database.pool_recycle

        # The code reads, decides and reads again inside one transaction, which under repeatable read answers the snapshot it opened with and never what another node has since committed.
        options["isolation_level"] = "READ COMMITTED"

        return options

    @staticmethod
    def ensure_sqlite_directory(url: str) -> None:
        """Creates the directory the database file sits in, which the driver never does on its own."""
        Path(url.split("///", 1)[1]).parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def enforce_foreign_keys(connection, record):
        """Turns foreign keys on for every SQLite connection, because they are off by default and the cascades of this schema depend on them."""
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    @staticmethod
    def enclose_savepoint(connection, name):
        """Keeps a released SQLite savepoint inside the caller's transaction."""
        if connection.connection.driver_connection.in_transaction:
            return

        connection.exec_driver_sql("BEGIN")

    @staticmethod
    def visible_database() -> str:
        """The url naming which database is about to be touched, without putting its password on a screen."""
        parts = urlsplit(settings.database.url)

        if not parts.password:
            return settings.database.url

        host = parts.netloc.rsplit("@", 1)[1]

        return urlunsplit(parts._replace(netloc=f"{parts.username}:***@{host}"))

    @staticmethod
    def run_scoped(coroutine):
        """A command may open more than one loop, and a connection the pool kept from one that ended cannot serve the next."""

        async def scoped():
            try:
                return await coroutine
            finally:
                await async_engine.dispose()

        return asyncio.run(scoped())

    @staticmethod
    async def get_session() -> AsyncIterator[AsyncSession]:
        """Closing the session rolls back what was left open, and the failure that left it is logged once, by whoever answers it."""
        async with AsyncSessionLocal() as session:
            yield session

    @staticmethod
    async def insert_or_read(session: AsyncSession, instance, read: Select):
        """Two callers pass the same read at once and the database settles it: the loser is handed the row the winner wrote."""
        # The row is looked for before it is written, so a caller meeting one that is already there never issues the insert that would lock it.
        settled = await session.scalar(read)

        if settled is not None:
            return settled

        # A savepoint undoes the insert alone, where a rollback would expire every object the caller already holds.
        try:
            async with session.begin_nested():
                session.add(instance)
        except IntegrityError:
            # The read is plain because the session runs at read committed, and locking the row the winner wrote is what turns a handful of losers into a deadlock.
            return await session.scalar(read)

        return instance

    @staticmethod
    @asynccontextmanager
    async def refusing(session: AsyncSession, code: str) -> AsyncIterator[None]:
        """A constraint the database enforced anywhere in here is a conflict the caller can act on, because a statement refuses where it runs and not only at the commit."""
        try:
            yield
        except IntegrityError as error:
            await session.rollback()
            logger.warning("integrity error: %s", error)

            raise ConflictError(code) from error

    @staticmethod
    async def commit(session: AsyncSession) -> None:
        """The write settled, where a key the database refused on it is a duplicate, and a refusal of another kind goes through `refusing` with its own code."""
        async with DatabaseHelper.refusing(session, "error.duplicated-record"):
            await session.commit()

    @staticmethod
    def drop_statement(dialect: DropDialect, preparer, name: str) -> str:
        """The name is quoted by the dialect itself, because MySQL reads a double quoted identifier as a string and refuses the statement."""
        quoted = preparer.quote_identifier(name)

        if dialect.cascade:
            return f"DROP TABLE IF EXISTS {quoted} CASCADE"

        return f"DROP TABLE IF EXISTS {quoted}"

    @staticmethod
    def drop_everything(connection) -> None:
        """The database is read for what it holds, so every table it carries goes and not only what the metadata declares."""
        names = inspect(connection).get_table_names()

        if not names:
            return

        dialect = DROP_DIALECTS[connection.dialect.name]
        connection.exec_driver_sql(dialect.disable)

        for name in names:
            connection.exec_driver_sql(DatabaseHelper.drop_statement(dialect, connection.dialect.identifier_preparer, name))

        connection.exec_driver_sql(dialect.enable)

    @staticmethod
    async def read(db: AsyncSession, model, identifiers: list[int], *options) -> list:
        if not identifiers:
            return []

        ordering = case({identifier: position for position, identifier in enumerate(identifiers)}, value=model.id)
        statement = select(model).where(model.id.in_(identifiers)).options(*options).order_by(ordering).execution_options(populate_existing=True)

        return list((await db.scalars(statement)).all())

    @staticmethod
    async def refresh_expired(db: AsyncSession, *records) -> None:
        for record in records:
            if record is not None and inspect(record).expired_attributes:
                await db.refresh(record)


if DatabaseHelper.is_sqlite(settings.database.url):
    DatabaseHelper.ensure_sqlite_directory(settings.database.url)


async_engine = create_async_engine(settings.database.url, **DatabaseHelper.build_engine_options(settings.database))


AsyncSessionLocal = async_sessionmaker(bind=async_engine, autoflush=False, expire_on_commit=False)


if DatabaseHelper.is_sqlite(settings.database.url):
    event.listen(async_engine.sync_engine, "connect", DatabaseHelper.enforce_foreign_keys)
    event.listen(async_engine.sync_engine, "savepoint", DatabaseHelper.enclose_savepoint)


DatabaseSession = Annotated[AsyncSession, Depends(DatabaseHelper.get_session, scope="function")]
