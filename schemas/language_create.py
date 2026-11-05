from schemas.base_schema import BaseSchema
from schemas.field_types import FieldTypes


class LanguageCreate(BaseSchema):
    name: FieldTypes.text(255)
    native_name: FieldTypes.text(255)
    code_iso_639_1: FieldTypes.text(8)
    code_iso_language: FieldTypes.text(16)
    active: bool = True
