from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FieldTypes, JsonMap, OptionalReference, Position


class CurrencyCreate(BaseSchema):
    tenant_id: OptionalReference
    code: str | None = Field(None, max_length=32)
    name: FieldTypes.text(128)
    symbol: str | None = Field(None, max_length=8)
    position: Position
    active: bool = True
    meta: JsonMap = Field(default_factory=dict)
