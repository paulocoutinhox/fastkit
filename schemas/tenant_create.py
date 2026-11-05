from pydantic import EmailStr, Field

from schemas.base_schema import BaseSchema
from schemas.field_types import Domain, FieldTypes, JsonMap


class TenantCreate(BaseSchema):
    code: str | None = Field(None, max_length=64)
    name: FieldTypes.text(128)
    domain: Domain
    email_contact: EmailStr = Field(min_length=3, max_length=255)
    active: bool = True
    meta: JsonMap = Field(default_factory=dict)
