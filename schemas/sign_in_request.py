from pydantic import Field

from schemas.base_schema import BaseSchema
from schemas.field_types import Login


class SignInRequest(BaseSchema):
    login: Login
    password: str = Field(min_length=1, max_length=128)
