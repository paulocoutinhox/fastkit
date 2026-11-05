import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from enums.credit_transaction_type import CreditTransactionType
from helpers.database.database_helper import DatabaseHelper
from helpers.errors.validation_error import ValidationError
from models.credit_transaction import CreditTransaction
from models.currency import Currency
from models.model_helper import BIG_INTEGER_MAX
from models.user import User
from services.crud.reach import Reach
from services.crud_service import CrudService
from services.upload_service import UploadService, upload_service
from services.user_balance_service import user_balance_service

# The type is what an audit reads, so it decides the direction — and an adjustment is the one that exists to carry its own.
DIRECTIONS = {CreditTransactionType.CREDIT: 1, CreditTransactionType.DEBIT: -1, CreditTransactionType.REVERSAL: -1, CreditTransactionType.ADJUSTMENT: None}


class CreditTransactionService(CrudService):
    model = CreditTransaction
    reaches_through = Reach(CreditTransaction.user_id, User)
    search_fields = ("idempotency_key",)
    text_search_fields = ("description",)
    filter_fields = ("user_id", "currency_id", "type", "benefit_grant_id")
    ordering_fields = ("id", "amount", "created_at")
    default_ordering = "-id"
    relations = ("user", "currency")
    label_fields = ("idempotency_key",)

    async def create(self, db: AsyncSession, data: dict, operator=None):
        """A manual entry from the admin moves the balance through the same path a delivery does, so the balance and the ledger never drift apart."""
        await self.ensure_references_are_reachable(db, data, operator)

        transaction = await self.write(db, data["user_id"], data["currency_id"], data["type"], data["amount"], data.get("description"), secrets.token_urlsafe(24), None, data.get("meta") or {})

        # A file named in the entry that vanished meanwhile refuses the whole entry, so the balance never moves behind a refusal.
        await upload_service.mention(db, UploadService.owner_of(transaction), self.mentioned(transaction))
        await DatabaseHelper.commit(db)

        return await self.get(db, transaction.id, operator)

    def settled_statement(self, idempotency_key: str):
        return select(CreditTransaction).where(CreditTransaction.idempotency_key == idempotency_key)

    async def settled_by_key(self, db: AsyncSession, idempotency_key: str) -> CreditTransaction | None:
        return await db.scalar(self.settled_statement(idempotency_key))

    async def move(self, db: AsyncSession, user_id: int, currency_id: int, transaction_type: CreditTransactionType, amount: int, description: str | None, idempotency_key: str, benefit_grant_id: int | None, meta: dict) -> CreditTransaction:
        """Writes the entry and commits it, which is what the engine's proof of a delivery rests on."""
        transaction = await self.write(db, user_id, currency_id, transaction_type, amount, description, idempotency_key, benefit_grant_id, meta)

        await self.persist(db)

        return transaction

    async def write(self, db: AsyncSession, user_id: int, currency_id: int, transaction_type: CreditTransactionType, amount: int, description: str | None, idempotency_key: str, benefit_grant_id: int | None, meta: dict) -> CreditTransaction:
        """Writes the entry and the balance under the lock of the wallet, leaving the commit to the caller."""
        existing = await self.settled_by_key(db, idempotency_key)

        if existing is not None:
            return existing

        # Both keys were checked to name a row before this, by the manual entry and by the engine alike.
        user = await db.get(User, user_id)
        currency = await db.get(Currency, currency_id)

        # A currency of another brand is one the account cannot hold, whoever asked for the move.
        if currency.tenant_id not in (None, user.tenant_id):
            raise ValidationError("error.related-not-found", "currency_id")

        held = await user_balance_service.held(db, user_id, currency_id)
        settled = await self.settled_by_key(db, idempotency_key)

        if settled is not None:
            return settled

        signed = CreditTransactionService.signed_amount(CreditTransactionType(transaction_type), amount)
        balance = held.amount + signed

        if balance < 0:
            raise ValidationError("error.insufficient-credits", "amount")

        # A balance past what the column holds overflows inside the driver, the same way one below zero would be a balance nobody has.
        if balance > BIG_INTEGER_MAX:
            raise ValidationError("error.balance-out-of-range", "amount")

        transaction = CreditTransaction(user_id=user_id, currency_id=currency_id, benefit_grant_id=benefit_grant_id, type=transaction_type, amount=signed, balance_after=balance, idempotency_key=idempotency_key, description=description, meta=meta)

        db.add(transaction)
        held.amount = balance
        await db.flush()

        return transaction

    async def list_for_user(self, db: AsyncSession, user_id: int, limit: int, offset: int) -> tuple[int, list[CreditTransaction]]:
        condition = CreditTransaction.user_id == user_id

        total = await db.scalar(select(func.count()).select_from(CreditTransaction).where(condition))
        result = await db.execute(self.base_statement().where(condition).order_by(CreditTransaction.id.desc()).limit(limit).offset(offset))

        return total, list(result.scalars().unique())

    @staticmethod
    def signed_amount(transaction_type: CreditTransactionType, amount: int) -> int:
        """A movement named credit never takes from the balance, and one named reversal never adds to it."""
        direction = DIRECTIONS[transaction_type]

        if direction is None:
            return amount

        # A directed movement carries a magnitude, and reading a negative one as its opposite writes the entry nobody asked for.
        if amount < 0:
            raise ValidationError("error.amount-must-be-positive", "amount")

        return direction * amount


credit_transaction_service = CreditTransactionService()
