from fastapi import APIRouter

from helpers import cache_helper
from helpers.api.crud_helper import CrudHelper
from helpers.auth.auth_helper import CurrentBrand
from helpers.cache_helper import CacheHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.not_found_error import NotFoundError
from helpers.i18n_helper import current_locale
from helpers.storage.storage_helper import storage
from schemas.gallery_create import GalleryCreate
from schemas.gallery_list_response import GalleryListResponse
from schemas.gallery_photo_create import GalleryPhotoCreate
from schemas.gallery_photo_schema import GalleryPhotoSchema
from schemas.gallery_photo_update import GalleryPhotoUpdate
from schemas.gallery_schema import GallerySchema
from schemas.gallery_update import GalleryUpdate
from schemas.public_gallery_photo_schema import PublicGalleryPhotoSchema
from schemas.public_gallery_schema import PublicGallerySchema
from services.gallery_photo_service import gallery_photo_service
from services.gallery_service import gallery_service

public_router = APIRouter(prefix="/galleries", tags=["galleries"])


class GalleryRoutes:
    @staticmethod
    def present(gallery, photos: list) -> PublicGallerySchema:
        """One gallery as a reader receives it, where the first photo is what stands for the whole set."""
        rendered = [PublicGalleryPhotoSchema(id=photo.id, uuid=photo.uuid, image_url=storage.url(photo.image), caption=photo.caption, position=photo.position) for photo in photos]

        return PublicGallerySchema(id=gallery.id, uuid=gallery.uuid, title=gallery.title, tag=gallery.tag, description=gallery.description, published_at=gallery.published_at, cover_url=rendered[0].image_url if rendered else None, photos=rendered)

    @staticmethod
    @public_router.get("/active", response_model=GalleryListResponse, summary="List the galleries a tenant reaches")
    async def list_active(db: DatabaseSession, brand: CurrentBrand):
        language = current_locale.get()

        async def build():
            galleries = await gallery_service.list_reachable(db, brand.id, language)
            photos = await gallery_photo_service.for_galleries(db, [gallery.id for gallery in galleries])

            return [GalleryRoutes.present(gallery, photos.get(gallery.id, [])).model_dump(mode="json") for gallery in galleries]

        entries = await CacheHelper.answered(cache_helper.gallery, CacheHelper.named(surface="api", tenant=brand.id, language=language), build)

        return GalleryListResponse(items=[PublicGallerySchema(**entry) for entry in entries])

    @staticmethod
    @public_router.get("/by-tag/{tag}", response_model=PublicGallerySchema, summary="Read a gallery by its tag")
    async def read_by_tag(db: DatabaseSession, brand: CurrentBrand, tag: str):
        language = current_locale.get()

        async def build():
            gallery = await gallery_service.find_by_tag(db, tag, brand.id, language)

            if gallery is None:
                raise NotFoundError()

            return GalleryRoutes.present(gallery, await gallery_photo_service.list_of(db, gallery.id)).model_dump(mode="json")

        return PublicGallerySchema(**await CacheHelper.answered(cache_helper.gallery, CacheHelper.named(surface="api", tenant=brand.id, language=language, tag=tag), build))


router = CrudHelper.build_router(gallery_service, GallerySchema, GalleryCreate, GalleryUpdate, "/galleries", "galleries")
photo_router = CrudHelper.build_router(gallery_photo_service, GalleryPhotoSchema, GalleryPhotoCreate, GalleryPhotoUpdate, "/gallery-photos", "gallery photos")
