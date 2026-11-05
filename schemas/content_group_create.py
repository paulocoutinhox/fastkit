from schemas.base_schema import BaseSchema
from schemas.field_types import Reference


class ContentGroupCreate(BaseSchema):
    content_id: Reference
    group_id: Reference
