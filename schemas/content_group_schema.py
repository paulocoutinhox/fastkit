from schemas.content_reference import ContentReference
from schemas.timestamp_schema import TimestampSchema
from schemas.user_group_reference import UserGroupReference


class ContentGroupSchema(TimestampSchema):
    id: int
    content_id: int
    content: ContentReference | None
    group_id: int
    group: UserGroupReference | None
