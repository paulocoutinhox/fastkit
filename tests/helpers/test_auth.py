import pytest

from enums.user_status import UserStatus
from helpers.auth.auth_helper import AuthHelper
from helpers.auth.security_helper import SecurityHelper
from helpers.errors.authentication_error import AuthenticationError


async def test_load_user_answers_the_account_behind_the_token(db, member):
    assert (await AuthHelper.load_user(db, SecurityHelper.create_token(member.token, member.role, member.session_epoch))).id == member.id


async def test_load_user_refuses_a_broken_token(db):
    with pytest.raises(AuthenticationError) as error:
        await AuthHelper.load_user(db, "not-a-token")

    assert error.value.code == "error.invalid-token"


async def test_load_user_refuses_a_token_of_an_account_that_is_gone(db, member):
    token = SecurityHelper.create_token(member.token, member.role, member.session_epoch)

    await db.delete(member)
    await db.commit()

    with pytest.raises(AuthenticationError) as error:
        await AuthHelper.load_user(db, token)

    assert error.value.code == "error.invalid-token"


@pytest.mark.parametrize("status,code", [(UserStatus.BLOCKED, "error.account-blocked"), (UserStatus.PENDING, "error.account-pending")])
async def test_load_user_refuses_an_unusable_account(db, member, status, code):
    member.status = status
    await db.commit()

    with pytest.raises(AuthenticationError) as error:
        await AuthHelper.load_user(db, SecurityHelper.create_token(member.token, member.role, member.session_epoch))

    assert error.value.code == code


async def test_the_optional_user_stays_none_without_credentials(db):
    assert await AuthHelper.get_optional_user(db, None) is None
