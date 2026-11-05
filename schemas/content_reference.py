from schemas.base_schema import BaseSchema


class ContentReference(BaseSchema):
    id: int
    uuid: str
    title: str
    tag: str
