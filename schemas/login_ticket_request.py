from schemas.base_schema import BaseSchema
from schemas.field_types import SignInToken


class LoginTicketRequest(BaseSchema):
    ticket: SignInToken
