from fastapi import APIRouter, Request, status

from enums.user_status import UserStatus
from helpers.auth.auth_helper import CurrentBrand
from helpers.auth.authentication_route_helper import AuthenticationRouteHelper
from helpers.auth.security_helper import SecurityHelper
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.validation_error import ValidationError
from helpers.site.site_helper import SiteHelper
from schemas.account_schema import AccountSchema
from schemas.admin_sign_in_request import AdminSignInRequest
from schemas.session_response import SessionResponse
from schemas.sign_in_request import SignInRequest
from schemas.sign_up_request import SignUpRequest
from schemas.token_response import TokenResponse
from services.auth_service import auth_service
from services.user_service import user_service

router = APIRouter(tags=["auth"])


class AuthRoutes:
    @staticmethod
    @router.post("/signin", response_model=TokenResponse, summary="Sign in")
    async def sign_in(db: DatabaseSession, brand: CurrentBrand, payload: SignInRequest):
        """An identity is unique inside a tenant, so the caller states which one it is signing in to."""
        user = await auth_service.authenticate(db, brand.id, payload.login, payload.password)

        return await AuthenticationRouteHelper.session(user)

    @staticmethod
    @router.post("/signup", response_model=SessionResponse, status_code=status.HTTP_201_CREATED, summary="Sign up")
    async def sign_up(db: DatabaseSession, brand: CurrentBrand, payload: SignUpRequest):
        """An account whose address still has to answer is created without a session, and the token of nothing is what says so."""
        user = await auth_service.register(db, brand, payload.model_dump())
        minted = SecurityHelper.create_token(user.token, user.role, user.session_epoch) if user.status == UserStatus.ACTIVE else None

        return SessionResponse(token=minted, user=AccountSchema.model_validate(await user_service.present(user)))

    @staticmethod
    @router.post("/admin/signin", response_model=TokenResponse, summary="Sign in to the admin")
    async def admin_sign_in(request: Request, db: DatabaseSession, payload: AdminSignInRequest):
        """The panel accepts the roles that work in it, so an account of a reader is refused here even with the right password."""
        if not await CaptchaHelper.verify(payload.captcha_answer, payload.captcha_token, request.client.host if request.client else None):
            raise ValidationError("error.captcha-invalid", "captcha_answer")

        # The panel resolves its brand the way the site does, by the host it was opened on.
        opened_on = await SiteHelper.brand_of(db, request)
        user = await auth_service.authenticate_for_panel(db, opened_on.id if opened_on else None, payload.login, payload.password)

        return await AuthenticationRouteHelper.session(user)
