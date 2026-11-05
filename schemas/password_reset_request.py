from schemas.base_schema import BaseSchema
from schemas.field_types import Login


class PasswordResetRequest(BaseSchema):
    login: Login
