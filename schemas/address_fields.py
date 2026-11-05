from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import FieldTypes


class AddressFields(BaseSchema):
    """What an address is, written once for the operator and for the account, because the copy on one side is the one that stops refusing a blank line."""

    line1: FieldTypes.text(255)
    street_number: str | None = Field(None, max_length=32)
    complement: str | None = Field(None, max_length=255)
    district: str | None = Field(None, max_length=128)
    city: FieldTypes.text(128)
    state: FieldTypes.text(128)
    postal_code: FieldTypes.text(32)
    country_code: str = Field(min_length=2, max_length=2)
