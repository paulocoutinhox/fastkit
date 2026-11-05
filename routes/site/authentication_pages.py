from urllib.parse import quote

from fastapi import APIRouter, Form, Query

from enums.authentication_surface import AuthenticationSurface
from enums.social_provider import SocialProvider
from helpers.auth.authentication_cookie_helper import AuthenticationCookieHelper
from helpers.auth.authentication_helper import AuthenticationHelper
from helpers.auth.authentication_route_helper import AuthenticationRouteHelper
from helpers.auth.security_helper import SecurityHelper
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.app_error import AppError
from helpers.errors.authentication_error import AuthenticationError
from helpers.errors.not_found_error import NotFoundError
from helpers.errors.page_not_found import PageNotFound
from helpers.errors.validation_error import ValidationError
from helpers.settings import settings
from helpers.site.form_helper import FormHelper
from helpers.site.site_helper import SiteHelper
from routes.site.account_pages import AccountPages
from routes.site.site_route_helper import CsrfToken, CurrentPage, PrivatePage, SiteRouteHelper
from schemas.email_login_confirmation import EmailLoginConfirmation
from schemas.email_login_request import EmailLoginRequest
from schemas.social_callback_request import SocialCallbackRequest
from services.email_login_service import email_login_service
from services.login_ticket_service import login_ticket_service
from services.social_login_service import social_login_service

router = APIRouter(include_in_schema=False)


class AuthenticationPages:
    @staticmethod
    @router.get("/account/email-login")
    async def email_login(page: CurrentPage):
        AuthenticationRouteHelper.require_site_email()

        return SiteHelper.render(page, "account/email-login.html", {"values": {}, "errors": {}, "challenge": CaptchaHelper.issue(), "next": AccountPages.landing(page.request.query_params.get("next"))})

    @staticmethod
    @router.post("/account/email-login")
    async def request_email_code(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, email: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form(""), next_path: str = Form("", alias="next")):
        SiteRouteHelper.guard(page, csrf_token)
        AuthenticationRouteHelper.require_site_email()

        wanted = AccountPages.landing(next_path)
        payload, errors = FormHelper.validated(EmailLoginRequest, {"email": email, "captcha_answer": captcha_answer, "captcha_token": captcha_token})
        errors |= await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if errors:
            return SiteHelper.render(page, "account/email-login.html", {"values": {"email": email}, "errors": errors, "challenge": CaptchaHelper.issue(), "next": wanted}, status_code=422)

        # A code asked for again too soon is a refusal of this form, and the page says so instead of answering the API.
        try:
            challenge = await email_login_service.request(db, page.brand, str(payload.email), AuthenticationSurface.SITE)
        except AppError as error:
            return SiteHelper.render(page, "account/email-login.html", {"values": {"email": email}, "errors": {"email": error.message}, "challenge": CaptchaHelper.issue(), "next": wanted}, status_code=422)

        return SiteHelper.redirect(f"/account/email-login/confirm?challenge={quote(challenge.token, safe='')}&next={quote(wanted, safe='')}", [SiteHelper.notice("site.sign-in-code-sent")])

    @staticmethod
    @router.get("/account/email-login/confirm")
    async def email_code(page: CurrentPage):
        AuthenticationRouteHelper.require_site_email()

        return SiteHelper.render(page, "account/email-code.html", {"values": {}, "errors": {}, "challenge": page.request.query_params.get("challenge", ""), "next": AccountPages.landing(page.request.query_params.get("next"))})

    @staticmethod
    @router.post("/account/email-login/confirm")
    async def confirm_email_code(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, challenge: str = Form(""), code: str = Form(""), next_path: str = Form("", alias="next")):
        SiteRouteHelper.guard(page, csrf_token)
        AuthenticationRouteHelper.require_site_email()

        wanted = AccountPages.landing(next_path)
        payload, errors = FormHelper.validated(EmailLoginConfirmation, {"challenge": challenge, "code": code})

        # The challenge is a hidden field the person never sees, so one that is missing is a code there is nothing to confirm against.
        if "challenge" in errors:
            return SiteHelper.redirect(f"/account/email-login?next={quote(wanted, safe='')}", [SiteHelper.notice("error.sign-in-code-invalid", "error")])

        if errors:
            return SiteHelper.render(page, "account/email-code.html", {"values": {}, "errors": errors, "challenge": challenge, "next": wanted}, status_code=422)

        try:
            user = await email_login_service.confirm(db, page.brand, payload.challenge, payload.code, AuthenticationSurface.SITE)
        except AppError as error:
            return SiteHelper.render(page, "account/email-code.html", {"values": {}, "errors": {"code": error.message}, "challenge": challenge, "next": wanted}, status_code=422)

        answer = SiteHelper.redirect(wanted, [SiteHelper.notice("site.signed-in")])
        SiteHelper.sign_in(answer, SecurityHelper.create_token(user.token, user.role, user.session_epoch))

        return answer

    @staticmethod
    @router.get("/account/social/{provider}/start")
    async def start_social(page: CurrentPage, db: DatabaseSession, provider: SocialProvider, surface: AuthenticationSurface = AuthenticationSurface.SITE, next_path: str = Query("", alias="next", max_length=2048)):
        wanted = AccountPages.landing(next_path) if surface == AuthenticationSurface.SITE else SiteHelper.inside(next_path, "/")

        try:
            authorization = await social_login_service.start(db, page.brand, provider, surface, wanted)
        except NotFoundError as error:
            raise PageNotFound() from error

        answer = SiteHelper.redirect(authorization.url)
        AuthenticationCookieHelper.remember(answer, authorization.state, authorization.browser, settings.authentication.social_ttl, provider)

        return answer

    @staticmethod
    @router.get("/account/social/{provider}/callback")
    @router.post("/account/social/{provider}/callback")
    async def social_callback(page: CurrentPage, db: DatabaseSession, provider: SocialProvider):
        if page.request.method == "POST" and provider != SocialProvider.APPLE:
            raise PageNotFound()

        incoming = await page.request.form() if page.request.method == "POST" else page.request.query_params
        payload, errors = FormHelper.validated(SocialCallbackRequest, {name: incoming.get(name) for name in ("state", "code", "error")})

        if errors:
            return SiteHelper.render(page, "account/social-error.html", {"failure": SiteHelper.notice("error.social-attempt-invalid", "error")["message"]}, status_code=400)

        browser = page.request.cookies.get(AuthenticationCookieHelper.name(payload.state), "")

        try:
            attempt = await social_login_service.consume(db, page.brand, provider, payload.state, browser)
        except AppError as error:
            answer = SiteHelper.render(page, "account/social-error.html", {"failure": error.message}, status_code=400)
            AuthenticationCookieHelper.forget(answer, payload.state)

            return answer

        surface = attempt.surface
        wanted = attempt.next_path
        connecting = attempt.user_id is not None

        try:
            if payload.error:
                raise AuthenticationError("error.social-denied")

            if not payload.code:
                raise ValidationError("error.social-response-invalid")

            user = await social_login_service.complete(db, attempt, payload.code)
        except AppError as error:
            # A connection is asked for by an operator already signed in, so its failure lands back on the profile that asked and never on a login page the panel turns away from.
            if surface == AuthenticationSurface.ADMIN:
                answer = SiteHelper.redirect(f"{settings.admin_path}/{'profile' if connecting else 'login'}#sign-in-error={quote(error.code, safe='')}")
            else:
                answer = SiteHelper.redirect("/account/connections" if connecting else "/account/login", [SiteHelper.refusal(error)])

            AuthenticationCookieHelper.forget(answer, payload.state)

            return answer

        if connecting:
            if surface == AuthenticationSurface.ADMIN:
                answer = SiteHelper.redirect(f"{settings.admin_path}/profile")
            else:
                answer = SiteHelper.redirect("/account/connections", [SiteHelper.notice("site.social-connected")])
        elif surface == AuthenticationSurface.SITE:
            answer = SiteHelper.redirect(wanted, [SiteHelper.notice("site.signed-in")])
            SiteHelper.sign_in(answer, SecurityHelper.create_token(user.token, user.role, user.session_epoch))
        else:
            ticket = await login_ticket_service.create(db, page.brand.id, user, browser)
            answer = SiteHelper.redirect(f"{settings.admin_path}/login?next={quote(wanted, safe='')}#sign-in={ticket}")
            AuthenticationCookieHelper.remember(answer, ticket, browser, settings.authentication.ticket_ttl)

        AuthenticationCookieHelper.forget(answer, payload.state)

        return answer

    @staticmethod
    @router.get("/account/connections")
    async def social_connections(page: PrivatePage, db: DatabaseSession):
        methods = AuthenticationHelper.connections(AuthenticationSurface.SITE, await social_login_service.connections(db, page.user))

        return SiteHelper.render(page, "account/connections.html", {"social_methods": methods})

    @staticmethod
    @router.post("/account/connections/{provider}/connect")
    async def connect_social(page: PrivatePage, db: DatabaseSession, provider: SocialProvider, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        try:
            authorization = await social_login_service.start(db, page.brand, provider, AuthenticationSurface.SITE, "/account/connections", page.user)
        except AppError as error:
            return SiteHelper.redirect("/account/connections", [SiteHelper.refusal(error)])

        answer = SiteHelper.redirect(authorization.url)
        AuthenticationCookieHelper.remember(answer, authorization.state, authorization.browser, settings.authentication.social_ttl, provider)

        return answer

    @staticmethod
    @router.post("/account/connections/{provider}/remove")
    async def remove_social(page: PrivatePage, db: DatabaseSession, provider: SocialProvider, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        try:
            await social_login_service.disconnect(db, page.user, provider, AuthenticationSurface.SITE)
        except AppError as error:
            return SiteHelper.redirect("/account/connections", [SiteHelper.refusal(error)])

        return SiteHelper.redirect("/account/connections", [SiteHelper.notice("site.social-disconnected")])
