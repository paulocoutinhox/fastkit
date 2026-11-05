from fastapi import APIRouter, status

from helpers.api.crud_helper import CrudHelper
from helpers.auth.auth_helper import CurrentBrand
from helpers.auth.brand_account_helper import OptionalBrandAccount
from helpers.database.database_helper import DatabaseSession
from schemas.app_event_batch_request import AppEventBatchRequest
from schemas.app_event_batch_response import AppEventBatchResponse
from schemas.app_event_schema import AppEventSchema
from services.app_event_service import app_event_service

public_router = APIRouter(prefix="/events", tags=["events"])


class EventRoutes:
    @staticmethod
    @public_router.post("", response_model=AppEventBatchResponse, status_code=status.HTTP_202_ACCEPTED, summary="Report a batch of app events")
    async def ingest(db: DatabaseSession, brand: CurrentBrand, user: OptionalBrandAccount, payload: AppEventBatchRequest):
        accepted, duplicated = await app_event_service.ingest(db, brand, user, [event.model_dump() for event in payload.events])

        return AppEventBatchResponse(accepted=accepted, duplicated=duplicated)


router = CrudHelper.build_readonly_router(app_event_service, AppEventSchema, "/app-events", "app events")
