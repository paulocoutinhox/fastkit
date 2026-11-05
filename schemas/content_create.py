from datetime import date

from pydantic import Field

from enums.content_audience import ContentAudience
from schemas.base_schema import BaseSchema
from schemas.field_types import FREE_TEXT_MAX, FieldTypes, JsonMap, OptionalReference


class ContentCreate(BaseSchema):
    tenant_id: OptionalReference
    category_id: OptionalReference
    language_id: OptionalReference
    title: FieldTypes.text(255)
    tag: str | None = Field(None, max_length=255)
    content: str | None = Field(None, max_length=FREE_TEXT_MAX)
    published_at: date | None = None
    active: bool = True
    audience: ContentAudience = ContentAudience.EVERYONE
    meta: JsonMap = Field(default_factory=dict)
