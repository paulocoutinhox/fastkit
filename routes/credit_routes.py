from fastapi import APIRouter, Depends, status

from helpers.api.crud_helper import CrudHelper
from helpers.audit_helper import AuditHelper
from helpers.auth.auth_helper import AdministratorUser, get_administrator
from helpers.database.database_helper import DatabaseSession
from schemas.credit_transaction_create import CreditTransactionCreate
from schemas.credit_transaction_schema import CreditTransactionSchema
from services.credit_transaction_service import credit_transaction_service

router = CrudHelper.build_readonly_router(credit_transaction_service, CreditTransactionSchema, "/credit-transactions", "credit transactions")

write_router = APIRouter(prefix="/credit-transactions", tags=["credit transactions"], dependencies=[Depends(get_administrator)])


class CreditRoutes:
    @staticmethod
    @write_router.post("", response_model=CreditTransactionSchema, status_code=status.HTTP_201_CREATED, summary="Move a balance by hand")
    async def create_transaction(db: DatabaseSession, administrator: AdministratorUser, payload: CreditTransactionCreate):
        """The ledger is append only, so an entry is added to correct a balance and never edited or removed."""
        entry = await credit_transaction_service.create(db, payload.model_dump(), administrator)
        await AuditHelper.written(db, administrator, "moved a balance", "credit-transactions", entry.id)

        return CreditTransactionSchema.model_validate(entry)
