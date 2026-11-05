from urllib.parse import quote

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import select
from starlette.responses import JSONResponse

from enums.subscription_status import ELIGIBLE_SUBSCRIPTION_STATUSES
from enums.user_address_type import UserAddressType
from enums.user_gender import UserGender
from enums.user_status import UserStatus
from helpers.api.crud_helper import RecordId
from helpers.auth.security_helper import SecurityHelper
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import DatabaseHelper, DatabaseSession
from helpers.errors.app_error import AppError
from helpers.errors.page_not_found import PageNotFound
from helpers.i18n_helper import I18nHelper
from helpers.postal_code.postal_code_helper import PostalCodeHelper
from helpers.settings import settings
from helpers.site.form_helper import FormHelper
from helpers.site.site_helper import SiteHelper
from helpers.storage.storage_helper import storage
from helpers.text_helper import TextHelper
from models.social_identity import SocialIdentity
from routes.site.site_route_helper import CsrfToken, CurrentPage, PrivatePage, SiteRouteHelper
from schemas.account_address_request import AccountAddressRequest
from schemas.account_update_request import AccountUpdateRequest
from schemas.confirmation_request import ConfirmationRequest
from schemas.field_types import TIMEZONES
from schemas.new_password_request import NewPasswordRequest
from schemas.password_change_request import PasswordChangeRequest
from schemas.password_reset_request import PasswordResetRequest
from schemas.site_sign_up_request import SiteSignUpRequest
from services.auth_service import auth_service
from services.country_service import country_service
from services.credit_transaction_service import credit_transaction_service
from services.language_service import language_service
from services.purchase_service import purchase_service
from services.subscription_service import subscription_service
from services.user_address_service import user_address_service
from services.user_balance_service import user_balance_service
from services.user_entitlement_service import user_entitlement_service
from services.user_product_service import user_product_service
from services.user_service import user_service

PROFILE_FIELDS = tuple(AccountUpdateRequest.model_fields)

ADDRESS_FIELDS = ("line1", "street_number", "complement", "district", "city", "state", "postal_code", "country_code")

# Landing on one of these is landing where somebody just came from, so it is never where signing in puts them.
AUTH_PAGES = ("/account/login", "/account/signup", "/account/password-recovery", "/account/email-login", "/account/email-login/confirm")

# What the letter's page asks, which is opening the account for a sign up and taking the new address for an account that already has one.
SIGN_UP_QUESTION = {"heading": "site.confirm-sign-up-title", "lead": "site.confirm-sign-up-lead", "button": "site.confirm-sign-up-button"}

ADDRESS_QUESTION = {"heading": "site.confirm-address-title", "lead": "site.confirm-address-lead", "button": "site.confirm-address-button"}

router = APIRouter(include_in_schema=False)


class AccountPages:
    @staticmethod
    def landing(wanted: str | None) -> str:
        """Where signing in puts somebody: back where they were going, and on their account when they were going nowhere."""
        settled = SiteHelper.inside(wanted, "/account")

        return "/account" if settled.split("?")[0] in AUTH_PAGES else settled

    @staticmethod
    def avatar_of(user) -> str | None:
        return storage.url(user.avatar) if user.avatar else None

    @staticmethod
    async def profile_context(db, page, values: dict, errors: dict) -> dict:
        """A number is written the way its country writes it, and the country of an account is the one it writes its address in."""
        held = await user_address_service.find_for_user(db, page.user.id, UserAddressType.MAIN)
        country = await country_service.find_by_code(db, held.country_code) if held else None

        return {
            "values": values,
            "errors": errors,
            "avatar_url": AccountPages.avatar_of(page.user),
            "has_social_connections": await db.scalar(select(SocialIdentity.id).where(SocialIdentity.user_id == page.user.id).limit(1)) is not None,
            "display_name": TextHelper.display_name(page.user),
            "phone_mask": country.phone_mask if country else None,
            "language_options": [(language.id, language.native_name) for language in await language_service.offered(db)],
            "gender_options": [(gender.value, I18nHelper.translate(f"enum.user_gender.{gender.value}")) for gender in UserGender],
            "timezone_options": [(zone, zone) for zone in TIMEZONES],
        }

    @staticmethod
    @router.get("/account/login")
    async def login(page: CurrentPage):
        wanted = AccountPages.landing(page.request.query_params.get("next"))

        if page.user is not None:
            return SiteHelper.redirect(wanted)

        return SiteHelper.render(page, "account/login.html", {"challenge": CaptchaHelper.issue(), "values": {}, "errors": {}, "next": wanted, "confirms_sign_up": settings.confirm_sign_up})

    @staticmethod
    @router.post("/account/login")
    async def sign_in_page(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, login: str = Form(""), password: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form(""), next_path: str = Form("", alias="next")):
        SiteRouteHelper.guard(page, csrf_token)

        wanted = AccountPages.landing(next_path)

        def again(errors):
            return SiteHelper.render(page, "account/login.html", {"challenge": CaptchaHelper.issue(), "values": {"login": login}, "errors": errors, "next": wanted, "confirms_sign_up": settings.confirm_sign_up}, status_code=422)

        refused_here = await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if refused_here:
            return again(refused_here)

        try:
            user = await auth_service.authenticate(db, page.brand.id, login, password)
        except AppError as refused:
            return again({"login": refused.message})

        answer = SiteHelper.redirect(wanted, [SiteHelper.notice("site.signed-in")])
        SiteHelper.sign_in(answer, SecurityHelper.create_token(user.token, user.role, user.session_epoch))

        return answer

    @staticmethod
    @router.post("/account/logout")
    async def logout(page: CurrentPage, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        # Landing on the home signed out is the whole message, so there is no notice to read.
        answer = SiteHelper.redirect("/")
        SiteHelper.sign_out(answer)

        return answer

    @staticmethod
    @router.get("/account/signup")
    async def signup(page: CurrentPage):
        wanted = AccountPages.landing(page.request.query_params.get("next"))

        if page.user is not None:
            return SiteHelper.redirect(wanted)

        return SiteHelper.render(page, "account/signup.html", {"challenge": CaptchaHelper.issue(), "values": {}, "errors": {}, "next": wanted})

    @staticmethod
    @router.post("/account/signup")
    async def register(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, first_name: str = Form(""), last_name: str = Form(""), email: str = Form(""), password: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form(""), next_path: str = Form("", alias="next")):
        SiteRouteHelper.guard(page, csrf_token)

        values = {"first_name": first_name, "last_name": last_name or None, "email": email, "password": password}
        payload, errors = FormHelper.validated(SiteSignUpRequest, values)
        wanted = AccountPages.landing(next_path)

        def again(refused):
            return SiteHelper.render(page, "account/signup.html", {"challenge": CaptchaHelper.issue(), "values": values, "errors": refused, "next": wanted}, status_code=422)

        refused_here = errors | await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if refused_here:
            return again(refused_here)

        try:
            user = await auth_service.register(db, page.brand, payload.model_dump(), wanted)
        except AppError as refused:
            return again({refused.field or "email": refused.message})

        # An account still waiting on its address has nothing to be signed in to, so the page says where to look instead.
        if user.status == UserStatus.PENDING:
            return SiteHelper.redirect("/account/login", [SiteHelper.notice("site.sign-up-confirmation-sent")])

        answer = SiteHelper.redirect(wanted, [SiteHelper.notice("site.signed-up")])
        SiteHelper.sign_in(answer, SecurityHelper.create_token(user.token, user.role, user.session_epoch))

        return answer

    @staticmethod
    @router.get("/account/confirm/{token}")
    async def confirmation_question(page: CurrentPage, db: DatabaseSession, token: str):
        """A mail client and the scanner in front of it open a link on their own, so the link asks and only the answer sent from the page opens the account."""
        waiting = await auth_service.awaiting_confirmation(db, page.brand.id, token)

        if waiting is None:
            return SiteHelper.redirect("/account/login", [SiteHelper.notice("error.confirmation-token-invalid", "error")])

        asked = ADDRESS_QUESTION if waiting.pending_email is not None else SIGN_UP_QUESTION

        return SiteHelper.render(page, "pages/answer.html", {**asked, "next": page.request.query_params.get("next")})

    @staticmethod
    @router.post("/account/confirm/{token}")
    async def confirm_sign_up(page: CurrentPage, db: DatabaseSession, token: str, csrf_token: CsrfToken = None, next_path: str = Form("", alias="next")):
        """Answering puts the person where they were going before the account existed."""
        SiteRouteHelper.guard(page, csrf_token)

        try:
            user, opened = await auth_service.confirm_sign_up(db, page.brand.id, token)
        except AppError as refused:
            return SiteHelper.redirect("/account/login", [SiteHelper.refusal(refused)])

        if not opened:
            return SiteHelper.redirect(AccountPages.landing(next_path or None), [SiteHelper.notice("site.address-confirmed")])

        answer = SiteHelper.redirect(AccountPages.landing(next_path or None), [SiteHelper.notice("site.sign-up-confirmed")])
        SiteHelper.sign_in(answer, SecurityHelper.create_token(user.token, user.role, user.session_epoch))

        return answer

    @staticmethod
    @router.get("/account/confirmation")
    async def confirmation_page(page: CurrentPage):
        return SiteHelper.render(page, "account/confirmation.html", {"challenge": CaptchaHelper.issue(), "values": {}, "errors": {}})

    @staticmethod
    @router.post("/account/confirmation")
    async def resend_confirmation(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, login: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form("")):
        """An address that never got the letter has no other way back in, and the answer is the same one whatever the login names."""
        SiteRouteHelper.guard(page, csrf_token)

        payload, errors = FormHelper.validated(ConfirmationRequest, {"login": login})
        refused = errors | await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if refused:
            return SiteHelper.render(page, "account/confirmation.html", {"challenge": CaptchaHelper.issue(), "values": {"login": login}, "errors": refused}, status_code=422)

        await auth_service.resend_confirmation(db, page.brand, payload.login)

        return SiteHelper.redirect("/account/login", [SiteHelper.notice("site.confirmation-resent")])

    @staticmethod
    @router.get("/account/password-recovery")
    async def password_recovery(page: CurrentPage):
        return SiteHelper.render(page, "account/password-recovery.html", {"challenge": CaptchaHelper.issue(), "values": {}, "errors": {}, "next": AccountPages.landing(page.request.query_params.get("next"))})

    @staticmethod
    @router.post("/account/password-recovery")
    async def start_recovery(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, login: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form(""), next_path: str = Form("", alias="next")):
        """Where the person was going travels inside the letter, because the recovery is a wait the browser never crosses."""
        SiteRouteHelper.guard(page, csrf_token)

        wanted = AccountPages.landing(next_path)
        payload, errors = FormHelper.validated(PasswordResetRequest, {"login": login})
        refused = errors | await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if refused:
            return SiteHelper.render(page, "account/password-recovery.html", {"challenge": CaptchaHelper.issue(), "values": {"login": login}, "errors": refused, "next": wanted}, status_code=422)

        await auth_service.start_password_reset(db, page.brand, payload.login, wanted)

        # An unknown login answers exactly like a known one, so the page never says who has an account here.
        return SiteHelper.redirect("/account/password-recovery", [SiteHelper.notice("site.recovery-sent")])

    @staticmethod
    @router.get("/account/reset-password/{token}")
    async def reset_password(page: CurrentPage, db: DatabaseSession, token: str):
        """A link that was spent, replaced or left to expire draws no form that can never succeed, and sends the person to ask for another."""
        try:
            await auth_service.recoverable(db, page.brand.id, token)
        except AppError as refused:
            return SiteHelper.redirect("/account/password-recovery", [SiteHelper.refusal(refused)])

        return SiteHelper.render(page, "account/reset-password.html", {"errors": {}, "next": AccountPages.landing(page.request.query_params.get("next"))})

    @staticmethod
    @router.post("/account/reset-password/{token}")
    async def confirm_reset(page: CurrentPage, db: DatabaseSession, token: str, csrf_token: CsrfToken = None, new_password: str = Form(""), next_path: str = Form("", alias="next")):
        SiteRouteHelper.guard(page, csrf_token)

        wanted = AccountPages.landing(next_path)
        payload, errors = FormHelper.validated(NewPasswordRequest, {"new_password": new_password})

        if payload is None:
            return SiteHelper.render(page, "account/reset-password.html", {"errors": errors, "next": wanted}, status_code=422)

        try:
            await auth_service.confirm_password_reset(db, page.brand.id, token, payload.new_password)
        except AppError as refused:
            return SiteHelper.redirect("/account/password-recovery", [SiteHelper.refusal(refused)])

        return SiteHelper.redirect(f"/account/login?next={quote(wanted, safe='')}", [SiteHelper.notice("site.password-changed")])

    @staticmethod
    @router.get("/account")
    async def account(page: PrivatePage, db: DatabaseSession):
        """The hub of the account, which is a list of the places a person goes and never a menu that has to be opened."""
        rights = await user_entitlement_service.list_for_user(db, page.user.id)
        balances = await user_balance_service.list_for_user(db, page.user.id)

        return SiteHelper.render(page, "account/index.html", {"avatar_url": AccountPages.avatar_of(page.user), "display_name": TextHelper.display_name(page.user), "identity": user_service.identity_of(page.user), "entitlements": rights, "balances": balances})

    @staticmethod
    @router.get("/account/profile")
    async def edit_profile(page: PrivatePage, db: DatabaseSession):
        return SiteHelper.render(page, "account/profile.html", await AccountPages.profile_context(db, page, {name: getattr(page.user, name) for name in PROFILE_FIELDS}, {}))

    @staticmethod
    @router.post("/account/profile")
    async def save_profile(page: PrivatePage, db: DatabaseSession, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        values = FormHelper.payload_of(await page.request.form(), PROFILE_FIELDS)
        payload, errors = FormHelper.validated(AccountUpdateRequest, values)

        if payload is None:
            return SiteHelper.render(page, "account/profile.html", await AccountPages.profile_context(db, page, values, errors), status_code=422)

        try:
            await auth_service.settle_account(db, page.user, payload.model_dump(exclude_unset=True))
        except AppError as refused:
            # A key the database refused rolls the session back, which expires the account the page is drawn for.
            await DatabaseHelper.refresh_expired(db, page.user)

            return SiteHelper.render(page, "account/profile.html", await AccountPages.profile_context(db, page, values, {refused.field or "email": refused.message}), status_code=422)

        return SiteHelper.redirect("/account/profile", [SiteHelper.notice("site.profile-saved")])

    @staticmethod
    @router.post("/account/avatar")
    async def save_avatar(page: PrivatePage, db: DatabaseSession, csrf_token: CsrfToken = None, file: UploadFile = File(...)):
        SiteRouteHelper.guard(page, csrf_token)

        try:
            await user_service.settle_avatar(db, page.user, file)
        except AppError as refused:
            return SiteHelper.redirect("/account/profile", [SiteHelper.refusal(refused)])

        return SiteHelper.redirect("/account/profile", [SiteHelper.notice("site.avatar-saved")])

    @staticmethod
    @router.post("/account/avatar/remove")
    async def remove_avatar(page: PrivatePage, db: DatabaseSession, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)
        await user_service.discard_avatar(db, page.user)

        return SiteHelper.redirect("/account/profile", [SiteHelper.notice("site.avatar-removed")])

    @staticmethod
    @router.get("/account/password")
    async def password(page: PrivatePage):
        return SiteHelper.render(page, "account/password.html", {"errors": {}})

    @staticmethod
    @router.post("/account/password")
    async def change_password(page: PrivatePage, db: DatabaseSession, csrf_token: CsrfToken = None, current_password: str = Form(""), new_password: str = Form("")):
        SiteRouteHelper.guard(page, csrf_token)

        payload, errors = FormHelper.validated(PasswordChangeRequest, {"current_password": current_password, "new_password": new_password})

        if payload is None:
            return SiteHelper.render(page, "account/password.html", {"errors": errors}, status_code=422)

        try:
            await auth_service.change_password(db, page.user, payload.current_password, payload.new_password)
        except AppError as refused:
            # A password changed by another request meanwhile rolls the session back, which expires the account the page is drawn for.
            await DatabaseHelper.refresh_expired(db, page.user)

            return SiteHelper.render(page, "account/password.html", {"errors": {"current_password": refused.message}}, status_code=422)

        # Every other session ended, and this one is handed the token that replaces the one it arrived with.
        answer = SiteHelper.redirect("/account", [SiteHelper.notice("site.password-changed")])
        SiteHelper.sign_in(answer, SecurityHelper.create_token(page.user.token, page.user.role, page.user.session_epoch))

        return answer

    @staticmethod
    async def address_context(db, values: dict, errors: dict) -> dict:
        """The country comes first because it is what decides whether the postal code is a field somebody can be helped with."""
        offered = await country_service.list_offered(db)

        return {"values": values, "errors": errors, "countries": [(country.code_iso_3166_1, country.name) for country in offered], "postal_code_countries": ",".join(country.code_iso_3166_1 for country in offered if country.postal_code_provider)}

    @staticmethod
    @router.get("/account/address")
    async def address(page: PrivatePage, db: DatabaseSession):
        held = await user_address_service.find_for_user(db, page.user.id, UserAddressType.MAIN)

        return SiteHelper.render(page, "account/address.html", await AccountPages.address_context(db, {name: getattr(held, name, None) for name in ADDRESS_FIELDS}, {}))

    @staticmethod
    @router.post("/account/address")
    async def save_address(page: PrivatePage, db: DatabaseSession, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        values = FormHelper.payload_of(await page.request.form(), ADDRESS_FIELDS)
        payload, errors = FormHelper.validated(AccountAddressRequest, values)

        if payload is None:
            return SiteHelper.render(page, "account/address.html", await AccountPages.address_context(db, values, errors), status_code=422)

        try:
            await user_address_service.save_for_user(db, page.user.id, UserAddressType.MAIN, payload.model_dump())
        except AppError as refused:
            return SiteHelper.render(page, "account/address.html", await AccountPages.address_context(db, values, {refused.field or "country_code": refused.message}), status_code=422)

        return SiteHelper.redirect("/account/address", [SiteHelper.notice("site.address-saved")])

    @staticmethod
    @router.get("/account/address/postal-code")
    async def read_postal_code(page: PrivatePage, db: DatabaseSession, country: str = "", code: str = ""):
        """What a postal code stands for, answered only for a country that has somebody to ask and only to a session of this site."""
        found = await country_service.find_by_code(db, country) if country else None

        if found is None or found.postal_code_provider is None:
            raise PageNotFound()

        place = await PostalCodeHelper.find(found.postal_code_provider, code)

        if place is None:
            return JSONResponse({"code": "error.postal-code-not-found"}, status_code=404)

        return JSONResponse({"line1": place.line1, "district": place.district, "city": place.city, "state": place.state})

    @staticmethod
    @router.get("/account/subscriptions")
    async def subscriptions(page: PrivatePage, db: DatabaseSession):
        return SiteHelper.render(page, "account/subscriptions.html", {"subscriptions": await subscription_service.list_for_user(db, page.user.id), "renewing": ELIGIBLE_SUBSCRIPTION_STATUSES})

    @staticmethod
    @router.get("/account/subscriptions/{subscription_id}")
    async def subscription(page: PrivatePage, db: DatabaseSession, subscription_id: RecordId):
        held = await subscription_service.find_for_user(db, page.user.id, subscription_id)

        if held is None:
            raise PageNotFound()

        paging = SiteHelper.paged(page.request)
        total, payments = await subscription_service.list_transactions(db, page.user.id, subscription_id, paging.limit, paging.offset)

        return SiteHelper.render(page, "account/subscription.html", {"subscription": held, "payments": payments, "paging": paging.of(total), "renewing": ELIGIBLE_SUBSCRIPTION_STATUSES})

    @staticmethod
    @router.get("/account/purchases")
    async def purchases(page: PrivatePage, db: DatabaseSession):
        paging = SiteHelper.paged(page.request)
        total, items = await purchase_service.list_for_user(db, page.user.id, paging.limit, paging.offset)

        return SiteHelper.render(page, "account/purchases.html", {"purchases": items, "paging": paging.of(total)})

    @staticmethod
    @router.get("/account/purchases/{purchase_id}")
    async def purchase(page: PrivatePage, db: DatabaseSession, purchase_id: RecordId):
        held = await purchase_service.find_for_user(db, page.user.id, purchase_id)

        if held is None:
            raise PageNotFound()

        owned = await user_product_service.owned_by(db, page.user.id, held.product_id)

        return SiteHelper.render(page, "account/purchase.html", {"purchase": held, "owned": owned})

    @staticmethod
    @router.get("/account/products")
    async def owned(page: PrivatePage, db: DatabaseSession):
        held = await user_product_service.list_for_user(db, page.user.id)

        return SiteHelper.render(
            page, "account/products.html", {"products": [{"name": row.product.name, "slug": row.product.slug, "granted_at": row.granted_at, "image_url": storage.url(row.product.image) if row.product.image else None, "file_url": storage.url(row.product.file) if row.product.file else None} for row in held]}
        )

    @staticmethod
    @router.get("/account/credits")
    async def credits(page: PrivatePage, db: DatabaseSession):
        paging = SiteHelper.paged(page.request)
        total, items = await credit_transaction_service.list_for_user(db, page.user.id, paging.limit, paging.offset)
        balances = await user_balance_service.list_for_user(db, page.user.id)

        return SiteHelper.render(page, "account/credits.html", {"transactions": items, "balances": balances, "paging": paging.of(total)})

    @staticmethod
    @router.get("/account/delete")
    async def delete_account(page: PrivatePage):
        return SiteHelper.render(page, "account/delete.html", {"identity": user_service.identity_of(page.user), "errors": {}})

    @staticmethod
    @router.post("/account/delete")
    async def confirm_delete(page: PrivatePage, db: DatabaseSession, csrf_token: CsrfToken = None, confirmation: str = Form("")):
        SiteRouteHelper.guard(page, csrf_token)

        identity = user_service.identity_of(page.user)

        if confirmation.strip().lower() != identity.lower():
            return SiteHelper.render(page, "account/delete.html", {"identity": identity, "errors": {"confirmation": SiteHelper.notice("error.confirmation-mismatch", "error")["message"]}}, status_code=422)

        await user_service.erase(db, page.user)

        answer = SiteHelper.redirect("/", [SiteHelper.notice("site.account-erased")])
        SiteHelper.sign_out(answer)

        return answer
