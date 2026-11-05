"""The account of a call, which is an account of the brand the call names and of no other."""

from typing import Annotated

from fastapi import Depends

from helpers.auth.auth_helper import CurrentBrand, CurrentUser, OptionalUser
from helpers.errors.permission_error import PermissionError
from models.user import User


class BrandAccountHelper:
    @staticmethod
    async def get_brand_account(user: CurrentUser, named: CurrentBrand) -> User:
        """An account is an account of one brand, so a call that names another brand is refused and never written into it, which is what the site already answers."""
        if user.tenant_id != named.id:
            raise PermissionError("error.account-of-another-brand")

        return user

    @staticmethod
    async def get_optional_brand_account(user: OptionalUser, named: CurrentBrand) -> User | None:
        """The same account read where nobody has to be signed in, where one of another brand is nobody here."""
        return user if user is not None and user.tenant_id == named.id else None


BrandAccount = Annotated[User, Depends(BrandAccountHelper.get_brand_account)]
OptionalBrandAccount = Annotated[User | None, Depends(BrandAccountHelper.get_optional_brand_account)]
