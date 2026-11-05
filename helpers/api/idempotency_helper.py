"""A write a client named, where sending it twice opens one payment and answers the same thing both times."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Annotated

from fastapi import Header
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from helpers.database.database_helper import DatabaseHelper
from helpers.date_helper import DateHelper
from helpers.errors.conflict_error import ConflictError
from models.client_request import ClientRequest
from models.user import User

HEADER = "Idempotency-Key"

# How long a claim holds the key while the first call is still working, after which one that died stops holding it.
ABANDONED_AFTER = timedelta(minutes=5)

IdempotencyKey = Annotated[str | None, Header(alias=HEADER, max_length=128)]


class IdempotencyHelper:
    @staticmethod
    async def once(db: AsyncSession, user: User, key: str | None, endpoint: str, work: Callable[[], Awaitable[dict]]) -> dict:
        """The write a client named runs once and answers the same thing every time it is sent."""
        named, kept = await IdempotencyHelper.claim(db, user, key, endpoint)

        if kept is not None:
            return kept

        record_id = named.id if named is not None else None

        # A write that failed did nothing the name could answer for, so the name is given back and the retry it exists for runs instead of waiting out a window.
        try:
            answer = await work()
        except Exception:
            await IdempotencyHelper.give_back(db, record_id)

            raise

        await IdempotencyHelper.settle(db, named, answer)

        return answer

    @staticmethod
    async def claim(db: AsyncSession, user: User, key: str | None, endpoint: str) -> tuple[ClientRequest | None, dict | None]:
        """The key is taken before the work starts, because two calls that both look first both do the work."""
        if not key:
            return None, None

        read = select(ClientRequest).where(ClientRequest.user_id == user.id, ClientRequest.idempotency_key == key)
        taking = ClientRequest(user_id=user.id, idempotency_key=key, endpoint=endpoint)
        named = await DatabaseHelper.insert_or_read(db, taking, read)
        await DatabaseHelper.commit(db)

        if named is taking:
            return named, None

        # The winner's call failed and gave the key back between our refused insert and our read, so it is still being settled by somebody.
        if named is None:
            raise ConflictError("error.idempotency-key-in-flight")

        if named.endpoint != endpoint:
            raise ConflictError("error.idempotency-key-reused")

        if named.answer is not None:
            return named, named.answer

        if not await IdempotencyHelper.take_over(db, named):
            raise ConflictError("error.idempotency-key-in-flight")

        return named, None

    @staticmethod
    async def take_over(db: AsyncSession, named: ClientRequest) -> bool:
        """Takes a key the first call never answered on, and says whether this caller got it: reading the window and then deciding lets every call that read it work."""
        abandoned = update(ClientRequest).where(ClientRequest.id == named.id, ClientRequest.answer.is_(None), ClientRequest.claimed_at < DateHelper.now() - ABANDONED_AFTER).values(claimed_at=DateHelper.now())
        taken = (await db.execute(abandoned)).rowcount == 1

        await db.commit()

        return taken

    @staticmethod
    async def give_back(db: AsyncSession, record_id: int | None) -> None:
        if record_id is None:
            return

        await db.rollback()
        await db.execute(delete(ClientRequest).where(ClientRequest.id == record_id, ClientRequest.answer.is_(None)))
        await db.commit()

    @staticmethod
    async def settle(db: AsyncSession, named: ClientRequest | None, answer: dict) -> None:
        if named is None:
            return

        named.answer = answer
        await DatabaseHelper.commit(db)
