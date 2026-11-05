from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FieldTypes, Position, Reference


class GalleryPhotoCreate(BaseSchema):
    gallery_id: Reference
    image: FieldTypes.text(512)
    caption: str | None = Field(None, max_length=255)
    position: Position
