from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FREE_TEXT_MAX, FieldTypes, JsonMap, OptionalReference


class EntitlementCreate(BaseSchema):
    tenant_id: OptionalReference
    code: FieldTypes.text(64)
    name: FieldTypes.text(255)
    description: str | None = Field(None, max_length=FREE_TEXT_MAX)
    active: bool = True
    meta: JsonMap = Field(default_factory=dict)
