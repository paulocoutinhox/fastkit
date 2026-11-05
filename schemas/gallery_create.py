from datetime import date

from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FREE_TEXT_MAX, FieldTypes, JsonMap, OptionalReference, Position


class GalleryCreate(BaseSchema):
    tenant_id: OptionalReference
    language_id: OptionalReference
    title: FieldTypes.text(255)
    tag: str | None = Field(None, max_length=255)
    description: str | None = Field(None, max_length=FREE_TEXT_MAX)
    published_at: date | None = None
    position: Position
    active: bool = True
    meta: JsonMap = Field(default_factory=dict)
