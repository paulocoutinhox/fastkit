from fastapi import APIRouter, File, Path, Response, UploadFile, status

from enums.user_address_type import UserAddressType
from helpers.api.page import Page
from helpers.api.pagination_helper import PAGE_SIZE, ListingLimit, ListingOffset
from helpers.auth.auth_helper import CurrentBrand, CurrentUser
from helpers.auth.authentication_route_helper import AuthenticationRouteHelper
from helpers.auth.security_helper import SecurityHelper
from helpers.database.database_helper import DatabaseSession
from schemas.account_address_list_response import AccountAddressListResponse
from schemas.account_address_request import AccountAddressRequest
from schemas.account_address_schema import AccountAddressSchema
from schemas.account_balance_list_response import AccountBalanceListResponse
from schemas.account_balance_schema import AccountBalanceSchema
from schemas.account_credit_schema import AccountCreditSchema
from schemas.account_entitlement_list_response import AccountEntitlementListResponse
from schemas.account_entitlement_schema import AccountEntitlementSchema
from schemas.account_schema import AccountSchema
from schemas.account_subscription_list_response import AccountSubscriptionListResponse
from schemas.account_subscription_schema import AccountSubscriptionSchema
from schemas.account_update_request import AccountUpdateRequest
from schemas.confirmation_request import ConfirmationRequest
from schemas.password_change_request import PasswordChangeRequest
from schemas.password_reset_confirm_request import PasswordResetConfirmRequest
from schemas.password_reset_request import PasswordResetRequest
from schemas.session_response import SessionResponse
from schemas.token_response import TokenResponse
from services.auth_service import auth_service
from services.credit_transaction_service import credit_transaction_service
from services.reconciliation_service import reconciliation_service
from services.subscription_service import subscription_service
from services.user_address_service import user_address_service
from services.user_balance_service import user_balance_service
from services.user_entitlement_service import user_entitlement_service
from services.user_service import user_service

router = APIRouter(prefix="/account", tags=["account"])


class AccountRoutes:
    @staticmethod
    @router.get("/me", response_model=AccountSchema, summary="Read the signed in account")
    async def read_me(db: DatabaseSession, user: CurrentUser):
        return AccountSchema.model_validate(await user_service.present(user))

    @staticmethod
    @router.put("/me", response_model=AccountSchema, summary="Update the signed in account")
    async def update_me(db: DatabaseSession, user: CurrentUser, payload: AccountUpdateRequest):
        """A new address is answered as `pendingEmail` and replaces the email only once the letter written to it is answered."""
        updated = await auth_service.settle_account(db, user, payload.model_dump(exclude_unset=True))

        return AccountSchema.model_validate(await user_service.present(updated))

    @staticmethod
    @router.post("/avatar", response_model=AccountSchema, summary="Send the picture of the signed in account")
    async def send_avatar(db: DatabaseSession, user: CurrentUser, file: UploadFile = File(...)):
        """One call: the image is stored under the avatar rule and the account already answers with the address of it."""
        return AccountSchema.model_validate(await user_service.present(await user_service.settle_avatar(db, user, file)))

    @staticmethod
    @router.delete("/avatar", response_model=AccountSchema, summary="Remove the picture of the signed in account")
    async def remove_avatar(db: DatabaseSession, user: CurrentUser):
        return AccountSchema.model_validate(await user_service.present(await user_service.discard_avatar(db, user)))

    @staticmethod
    @router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, summary="Erase the signed in account")
    async def erase_me(db: DatabaseSession, user: CurrentUser):
        await user_service.erase(db, user)

        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @staticmethod
    @router.post("/password", response_model=TokenResponse, summary="Change the password")
    async def change_password(db: DatabaseSession, user: CurrentUser, payload: PasswordChangeRequest):
        """Every other session ends here, and this one is handed the token that replaces the one it arrived with."""
        await auth_service.change_password(db, user, payload.current_password, payload.new_password)

        return await AuthenticationRouteHelper.session(user)

    @staticmethod
    @router.post("/password-reset", status_code=status.HTTP_204_NO_CONTENT, summary="Start a password reset")
    async def start_password_reset(db: DatabaseSession, brand: CurrentBrand, payload: PasswordResetRequest):
        """An unknown login answers exactly like a known one, so the endpoint never confirms who has an account here."""
        await auth_service.start_password_reset(db, brand, payload.login)

        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @staticmethod
    @router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT, summary="Confirm a password reset")
    async def confirm_password_reset(db: DatabaseSession, brand: CurrentBrand, payload: PasswordResetConfirmRequest):
        await auth_service.confirm_password_reset(db, brand.id, payload.token, payload.new_password)

        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @staticmethod
    @router.post("/confirmation", status_code=status.HTTP_204_NO_CONTENT, summary="Ask for the sign up confirmation again")
    async def resend_confirmation(db: DatabaseSession, brand: CurrentBrand, payload: ConfirmationRequest):
        """A login nobody has, one already confirmed and one still waiting all answer the same, so the endpoint never says who has an account here."""
        await auth_service.resend_confirmation(db, brand, payload.login)

        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @staticmethod
    @router.post("/confirmation/{token}", response_model=SessionResponse, summary="Confirm the address an account signed up with or moved to")
    async def confirm_sign_up(db: DatabaseSession, brand: CurrentBrand, payload_token: str = Path(alias="token", min_length=8, max_length=128)):
        """The address answered: a sign up is open and this call puts the person straight into it, and an address change is written without a session, because the letter proves the mailbox and not the account."""
        user, opened = await auth_service.confirm_sign_up(db, brand.id, payload_token)

        return SessionResponse(token=SecurityHelper.create_token(user.token, user.role, user.session_epoch) if opened else None, user=AccountSchema.model_validate(await user_service.present(user)))

    @staticmethod
    @router.get("/entitlements", response_model=AccountEntitlementListResponse, summary="List what the signed in account is entitled to")
    async def list_entitlements(db: DatabaseSession, user: CurrentUser):
        items = await user_entitlement_service.list_for_user(db, user.id)

        return AccountEntitlementListResponse(items=[AccountEntitlementSchema(code=item.entitlement.code, name=item.entitlement.name, status=item.status, started_at=item.started_at, expires_at=item.expires_at) for item in items])

    @staticmethod
    @router.get("/balances", response_model=AccountBalanceListResponse, summary="List what the signed in account holds of each currency")
    async def list_balances(db: DatabaseSession, user: CurrentUser):
        held = await user_balance_service.list_for_user(db, user.id)

        return AccountBalanceListResponse(items=[AccountBalanceSchema(currency=row.currency, amount=row.amount) for row in held])

    @staticmethod
    @router.get("/credits", response_model=Page[AccountCreditSchema], summary="List the credit ledger")
    async def list_credits(db: DatabaseSession, user: CurrentUser, limit: ListingLimit = PAGE_SIZE, offset: ListingOffset = 0):
        total, items = await credit_transaction_service.list_for_user(db, user.id, limit, offset)

        return Page[AccountCreditSchema](count=total, limit=limit, offset=offset, items=[AccountCreditSchema.model_validate(item) for item in items])

    @staticmethod
    @router.post("/subscriptions/refresh", response_model=AccountSubscriptionListResponse, summary="Read what the store holds for this account right now")
    async def refresh_subscriptions(db: DatabaseSession, user: CurrentUser):
        """The app calls this the moment a purchase goes through, so what it shows next never waits for a webhook."""
        await reconciliation_service.refresh(db, user)

        return AccountSubscriptionListResponse(items=[AccountSubscriptionSchema.model_validate(item) for item in await subscription_service.list_for_user(db, user.id)])

    @staticmethod
    @router.get("/addresses", response_model=AccountAddressListResponse, summary="List the addresses of the signed in account")
    async def list_addresses(db: DatabaseSession, user: CurrentUser):
        items = await user_address_service.list_for_user(db, user.id)

        return AccountAddressListResponse(items=[AccountAddressSchema.model_validate(item) for item in items])

    @staticmethod
    @router.put("/addresses/{address_type}", response_model=AccountAddressSchema, summary="Write the address of one purpose")
    async def save_address(db: DatabaseSession, user: CurrentUser, address_type: UserAddressType, payload: AccountAddressRequest):
        """One address per purpose, so writing it again replaces the row instead of collecting a second one."""
        address = await user_address_service.save_for_user(db, user.id, address_type, payload.model_dump())

        return AccountAddressSchema.model_validate(address)

    @staticmethod
    @router.delete("/addresses/{address_type}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove the address of one purpose")
    async def remove_address(db: DatabaseSession, user: CurrentUser, address_type: UserAddressType):
        address = await user_address_service.find_for_user(db, user.id, address_type)

        if address is not None:
            await user_address_service.delete(db, address.id)

        return Response(status_code=status.HTTP_204_NO_CONTENT)
