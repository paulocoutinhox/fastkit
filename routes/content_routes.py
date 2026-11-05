from fastapi import APIRouter

from helpers import cache_helper
from helpers.api.crud_helper import CrudHelper
from helpers.auth.auth_helper import CurrentBrand
from helpers.auth.brand_account_helper import OptionalBrandAccount
from helpers.cache_helper import CacheHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.authentication_error import AuthenticationError
from helpers.errors.not_found_error import NotFoundError
from helpers.i18n_helper import current_locale
from schemas.content_category_create import ContentCategoryCreate
from schemas.content_category_schema import ContentCategorySchema
from schemas.content_category_update import ContentCategoryUpdate
from schemas.content_create import ContentCreate
from schemas.content_group_create import ContentGroupCreate
from schemas.content_group_schema import ContentGroupSchema
from schemas.content_group_update import ContentGroupUpdate
from schemas.content_schema import ContentSchema
from schemas.content_update import ContentUpdate
from schemas.public_content_schema import PublicContentSchema
from services.content_category_service import content_category_service
from services.content_group_service import content_group_service
from services.content_service import content_service

public_router = APIRouter(prefix="/contents", tags=["contents"])


class ContentRoutes:
    @staticmethod
    @public_router.get("/by-tag/{tag}", response_model=PublicContentSchema, summary="Read a published content by its tag")
    async def read_by_tag(db: DatabaseSession, brand: CurrentBrand, reader: OptionalBrandAccount, tag: str):
        """The page in the language the caller asked for in `Accept-Language`, the way every surface a client reads is chosen, and a page drawn for an audience answers only the readers it lets in."""
        language = current_locale.get()

        async def build():
            content = await content_service.find_by_tag(db, tag, brand.id, language)

            if content is None:
                raise NotFoundError()

            return {"page": PublicContentSchema.model_validate(content).model_dump(mode="json"), "groups": await content_service.groups_of(db, content)}

        answered = await CacheHelper.answered(cache_helper.content, CacheHelper.named(surface="api", tenant=brand.id, language=language, tag=tag), build)
        page = PublicContentSchema(**answered["page"])

        # Signing in may still let a caller with no session in, and a signed in reader the page is not drawn for reads that it does not exist.
        if not await content_service.admits(db, page.audience, answered["groups"], reader):
            if reader is None and not content_service.opens_to_nobody(page.audience, answered["groups"]):
                raise AuthenticationError()

            raise NotFoundError()

        return page


router = CrudHelper.build_router(content_service, ContentSchema, ContentCreate, ContentUpdate, "/contents", "contents")
category_router = CrudHelper.build_router(content_category_service, ContentCategorySchema, ContentCategoryCreate, ContentCategoryUpdate, "/content-categories", "content categories")
group_router = CrudHelper.build_router(content_group_service, ContentGroupSchema, ContentGroupCreate, ContentGroupUpdate, "/content-groups", "content groups")
