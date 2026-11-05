from fastapi import APIRouter

from helpers.api.crud_helper import CrudHelper
from helpers.database.database_helper import DatabaseSession
from schemas.language_create import LanguageCreate
from schemas.language_schema import LanguageSchema
from schemas.language_update import LanguageUpdate
from services.language_service import language_service

public_router = APIRouter(prefix="/languages", tags=["languages"])


class LanguageRoutes:
    @staticmethod
    @public_router.get("/active", response_model=list[LanguageSchema], summary="List the languages the apps may offer")
    async def list_offered_languages(db: DatabaseSession):
        """The languages an account may keep, which is what this instance offers and never more, so an application cannot pick one the account is then refused."""
        return [LanguageSchema.model_validate(language) for language in await language_service.offered(db)]


router = CrudHelper.build_router(language_service, LanguageSchema, LanguageCreate, LanguageUpdate, "/languages", "languages")
