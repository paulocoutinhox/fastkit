from schemas.base_schema import BaseSchema
from schemas.field_types import Login


class ConfirmationRequest(BaseSchema):
    login: Login
