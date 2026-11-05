from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from enums.upload_purpose import UploadPurpose
from enums.user_role import EDITING
from models.gallery import Gallery
from models.gallery_photo import GalleryPhoto
from services.crud.reach import Reach
from services.crud_service import CrudService


class GalleryPhotoService(CrudService):
    model = GalleryPhoto
    shared = True
    reaches_through = Reach(GalleryPhoto.gallery_id, Gallery)
    roles = EDITING
    search_fields = ("caption",)
    filter_fields = ("gallery_id",)
    ordering_fields = ("id", "position", "created_at")
    default_ordering = "position"
    relations = ("gallery",)
    label_fields = ("caption",)
    file_fields = {"image": UploadPurpose.GALLERY_PHOTO}
    position_field = "position"

    async def list_of(self, db: AsyncSession, gallery_id: int) -> list[GalleryPhoto]:
        result = await db.execute(select(GalleryPhoto).where(GalleryPhoto.gallery_id == gallery_id).order_by(GalleryPhoto.position.asc(), GalleryPhoto.id.asc()))

        return list(result.scalars())

    async def for_galleries(self, db: AsyncSession, gallery_ids: list[int]) -> dict[int, list[GalleryPhoto]]:
        """The photos of each of these galleries, answered in one go because a listing is otherwise a query per gallery."""
        if not gallery_ids:
            return {}

        rows = (await db.execute(select(GalleryPhoto).where(GalleryPhoto.gallery_id.in_(gallery_ids)).order_by(GalleryPhoto.gallery_id.asc(), GalleryPhoto.position.asc(), GalleryPhoto.id.asc()))).scalars()
        grouped: dict[int, list[GalleryPhoto]] = {}

        for photo in rows:
            grouped.setdefault(photo.gallery_id, []).append(photo)

        return grouped

    async def covers_for(self, db: AsyncSession, gallery_ids: list[int]) -> dict[int, str]:
        """The image standing for each of these galleries, answered in one go because a card per gallery is otherwise a query per gallery."""
        if not gallery_ids:
            return {}

        # The first position stands for the whole set, so nothing carries a second way of saying which one that is.
        rows = await db.execute(select(GalleryPhoto.gallery_id, GalleryPhoto.image).where(GalleryPhoto.gallery_id.in_(gallery_ids)).order_by(GalleryPhoto.gallery_id.asc(), GalleryPhoto.position.asc(), GalleryPhoto.id.asc()))
        covers: dict[int, str] = {}

        for gallery_id, image in rows:
            covers.setdefault(gallery_id, image)

        return covers


gallery_photo_service = GalleryPhotoService()
