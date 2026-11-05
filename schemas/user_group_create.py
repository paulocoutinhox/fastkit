from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FieldTypes, OptionalReference


class UserGroupCreate(BaseSchema):
    tenant_id: OptionalReference
    code: str | None = Field(None, max_length=64)
    name: FieldTypes.text(255)
    active: bool = True
