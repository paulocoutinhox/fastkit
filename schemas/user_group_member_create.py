from schemas.base_schema import BaseSchema
from schemas.field_types import Reference


class UserGroupMemberCreate(BaseSchema):
    group_id: Reference
    user_id: Reference
