from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FieldTypes, OptionalReference


class ContentCategoryCreate(BaseSchema):
    tenant_id: OptionalReference
    name: FieldTypes.text(255)
    tag: str | None = Field(None, max_length=255)
    active: bool = True
