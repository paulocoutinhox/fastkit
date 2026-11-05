from typing import Annotated

from fastapi import Depends, Form, Request
from starlette.responses import PlainTextResponse, Response

from helpers import cache_helper
from helpers.cache_helper import CacheHelper
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import AsyncSessionLocal, DatabaseSession
from helpers.errors.page_expired import PageExpired
from helpers.errors.page_not_found import PageNotFound
from helpers.errors.sign_in_required import SignInRequired
from helpers.i18n_helper import I18nHelper, current_locale
from helpers.site import csrf_helper
from helpers.site.consent import Consent
from helpers.site.csrf_helper import CsrfHelper
from helpers.site.site_helper import NAVIGATION, SiteHelper
from helpers.site.site_page import Page
from services.content_service import content_service


class SiteRouteHelper:
    @staticmethod
    async def page_of(db, request: Request) -> Page | None:
        """The one place a page of the site is built, the drawn not found and error pages included, so the brand, the language, the session, the answer about cookies and the navigation are settled once."""
        brand = await SiteHelper.brand_of(db, request)

        if brand is None:
            return None

        user = await SiteHelper.account_of(db, request, brand)
        language = SiteHelper.chosen_language(request)

        # An address of the site says nothing about language, so what the person chose is what the page is rendered in.
        current_locale.set(language)

        async def answered():
            return sorted(await content_service.tags_that_answer(db, tuple(NAVIGATION), brand.id, language))

        drawn = await CacheHelper.answered(cache_helper.content, CacheHelper.named(surface="navigation", tenant=brand.id, language=language), answered)

        return Page(request=request, brand=brand, language=language, user=user, flashes=SiteHelper.taken(request), csrf_token=CsrfHelper.issue(request), consent=Consent.given(request), theme=SiteHelper.chosen_theme(request), pages=frozenset(drawn))

    @staticmethod
    async def get_page(request: Request, db: DatabaseSession) -> Page:
        page = await SiteRouteHelper.page_of(db, request)

        if page is None:
            raise PageNotFound()

        return page

    @staticmethod
    async def drawn(request: Request, template: str, status_code: int) -> Response | None:
        """A page of the site the visitor lands on instead of a body written for a client, and nothing at all where the address belongs elsewhere."""
        if SiteHelper.owned_elsewhere(request):
            return None

        async with AsyncSessionLocal() as session:
            page = await SiteRouteHelper.page_of(session, request)

        # No brand answers for this host, so there is no site here to draw a page with.
        if page is None:
            return PlainTextResponse("not found", status_code=status_code)

        return SiteHelper.render(page, template, status_code=status_code)

    @staticmethod
    async def not_found(request: Request) -> Response | None:
        return await SiteRouteHelper.drawn(request, "pages/not-found.html", 404)

    @staticmethod
    async def broke(request: Request) -> Response | None:
        return await SiteRouteHelper.drawn(request, "pages/error.html", 500)

    @staticmethod
    async def get_private_page(request: Request, db: DatabaseSession) -> Page:
        page = await SiteRouteHelper.get_page(request, db)

        if page.user is None:
            raise SignInRequired()

        return page

    @staticmethod
    def guard(page: Page, sent: str | None) -> None:
        """Every form of the site proves it was drawn by this site, because a post from anywhere else is one nobody meant to send."""
        if not CsrfHelper.valid(page.request, sent):
            raise PageExpired()

    @staticmethod
    async def refused_by_captcha(page: Page, answer: str | None, token: str | None) -> dict:
        """What the form draws next to the challenge when it was not answered, because a page of the site never leaves as JSON."""
        if await CaptchaHelper.verify(answer, token, page.request.client.host if page.request.client else None):
            return {}

        return {"captcha_answer": I18nHelper.translate("error.captcha-invalid")}


CurrentPage = Annotated[Page, Depends(SiteRouteHelper.get_page)]
PrivatePage = Annotated[Page, Depends(SiteRouteHelper.get_private_page)]
CsrfToken = Annotated[str | None, Form(alias=csrf_helper.FIELD)]
