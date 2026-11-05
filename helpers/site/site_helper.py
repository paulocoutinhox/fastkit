"""Everything a page of the site is built out of, settled once per request."""

import json
import logging
import posixpath
import re
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
from urllib.parse import quote, unquote

import jwt
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from enums.authentication_surface import AuthenticationSurface
from enums.consent_category import ConsentCategory
from enums.theme import Theme
from enums.user_status import UserStatus
from helpers.auth.authentication_helper import AuthenticationHelper
from helpers.auth.security_helper import SecurityHelper
from helpers.auth.signing_helper import SigningHelper
from helpers.brand import Brand
from helpers.date_helper import DateHelper
from helpers.errors.app_error import AppError
from helpers.errors.page_expired import PageExpired
from helpers.errors.page_not_found import PageNotFound
from helpers.errors.sign_in_required import SignInRequired
from helpers.i18n_helper import I18nHelper
from helpers.money_helper import MoneyHelper
from helpers.settings import settings
from helpers.site import csrf_helper
from helpers.site.consent import Consent
from helpers.site.cookie_helper import CookieHelper
from helpers.site.csrf_helper import CsrfHelper
from helpers.site.paging import Paging
from helpers.site.site_page import Page
from helpers.template_helper import TemplateHelper
from helpers.text_helper import TextHelper
from models.model_helper import BIG_INTEGER_MAX
from models.tenant import Tenant
from models.user import User

FLASH_TTL = 60


# A page with a name of its own is opened at that name, and it is the one address a link, the sitemap and the panel name it by.
NAMED_CONTENT = {"about": "/about"}


# A page past this asks for an offset no column holds, and the number would overflow inside the driver instead of answering.
LAST_PAGE = BIG_INTEGER_MAX // settings.site.page_size


class SiteHelper:
    @staticmethod
    def content_path(tag: str) -> str:
        """Where a content page is opened on the site."""
        return NAMED_CONTENT.get(tag, f"/content/{tag}")

    @staticmethod
    def owned_elsewhere_path(path: str) -> bool:
        """Whether a path belongs to the API or to the admin, compared exactly: `/administrators` is not the admin."""
        owners = (settings.api_path, settings.admin_path)

        return any(TextHelper.falls_under(path, owner) for owner in owners)

    @staticmethod
    def owned_elsewhere(request: Request) -> bool:
        """The API and the admin own their paths, so a page never answers for one of them however wide the site route is."""
        return SiteHelper.owned_elsewhere_path(request.url.path)

    @staticmethod
    def host_of(request: Request) -> str:
        """The host the way a brand domain is written, which drops the port and the trailing dot of a fully qualified name."""
        return (request.headers.get("host") or "").split(":")[0].lower().rstrip(".")

    @staticmethod
    async def brand_of(db: AsyncSession, request: Request) -> Brand | None:
        """Whose site this is, which the host says where this instance serves many brands and the configuration says where it serves one."""
        if not settings.multi_tenant:
            return Brand.of(None)

        host = SiteHelper.host_of(request)
        found = await db.scalar(select(Tenant).where(Tenant.domain == host, Tenant.active.is_(True)))

        if found is None and settings.site.default_tenant:
            found = await db.scalar(select(Tenant).where(Tenant.code == settings.site.default_tenant, Tenant.active.is_(True)))

        if found is None:
            # Every page of this instance is dark in this state, and the answer stays quiet so nobody outside learns how it is configured.
            logger.warning("[site] no active brand answers for %s, and the default is %s", host, settings.site.default_tenant or "not set")

            return None

        return Brand.of(found)

    @staticmethod
    def chosen_language(request: Request) -> str:
        """The language the pages are read in, which is what the reader chose on the site and otherwise what the browser asked for: the language of an account is the one its messages are written in, and never the one of the page."""
        stored = request.cookies.get(settings.site.language_cookie)

        if stored in settings.languages:
            return stored

        return I18nHelper.resolve_locale(request.headers.get("accept-language"))

    @staticmethod
    async def account_of(db: AsyncSession, request: Request, brand: Brand) -> User | None:
        """The session of the site is the same token the API mints, kept in a cookie the page never reads, and it answers only on the site of the account's own brand."""
        token = request.cookies.get(settings.site.session_cookie)

        if not token:
            return None

        try:
            claims = SecurityHelper.decode_token(token)
        except jwt.PyJWTError:
            return None

        user = await db.scalar(select(User).options(selectinload(User.language)).where(User.token == claims["sub"]))

        if user is None or user.status != UserStatus.ACTIVE or claims.get("epoch") != user.session_epoch or user.tenant_id != brand.id:
            return None

        return user

    @staticmethod
    def taken(request: Request) -> list[dict]:
        """A flash is read once, so what is on the request now is what the last response left there."""
        raw = request.cookies.get(settings.site.flash_cookie)

        if not raw:
            return []

        payload = SigningHelper.unsign("flash", raw)

        return payload["messages"] if payload else []

    @staticmethod
    def flash(response: Response, messages: list[dict]) -> None:
        CookieHelper.remember(response, settings.site.flash_cookie, SigningHelper.sign("flash", {"messages": messages}, FLASH_TTL))

    @staticmethod
    def clear_flash(response: Response) -> None:
        CookieHelper.forget(response, settings.site.flash_cookie)

    @staticmethod
    def page_number(asked: str) -> int:
        """The page that was asked for, where anything a page number cannot be is the first one."""
        # A superscript is a digit to isdigit and not to int, and a run longer than the last page is refused before the conversion that would raise on it.
        if not (asked.isascii() and asked.isdigit()) or len(asked) > len(str(LAST_PAGE)):
            return 1

        wanted = int(asked)

        return wanted if 0 < wanted <= LAST_PAGE else 1

    @staticmethod
    def paged(request: Request) -> Paging:
        """The page a visitor asked for, which is the first one whenever the query says something a page number cannot be."""
        return Paging(page=SiteHelper.page_number(request.query_params.get("page", "1")), limit=settings.site.page_size)

    @staticmethod
    def inside(path: str, default: str = "/") -> str:
        """Where a page says to go next, which is a page of this site however the value arrived."""
        # The characters go first because a browser drops them first, and `/\evil.test` is another host to one.
        wanted = STRIPPED.sub("", path or "")

        if not wanted.startswith("/") or wanted.startswith("//"):
            return default

        # The site never hands somebody to the API or to the panel, whatever the field says, judged where the browser resolves the dot segments and the server decodes the escapes.
        reached = posixpath.normpath(unquote(re.split(r"[?#]", wanted)[0]))

        if SiteHelper.owned_elsewhere_path(reached):
            return default

        return wanted

    @staticmethod
    def chosen_theme(request: Request) -> Theme:
        """The palette this browser asked for, which is the one the device already uses until somebody says otherwise."""
        written = request.cookies.get(settings.site.theme_cookie, "")

        return Theme(written) if written in set(Theme) else Theme.SYSTEM

    @staticmethod
    def remember_preference(response: Response, cookie: str, value: str, consent: Consent) -> None:
        """The language and the palette of somebody with no account live here, and how long they live is what the visitor allowed."""
        # A cookie of preference outlives the visit only where somebody said it could, and for as long as that answer lives, and the choice still holds for this one either way.
        remembered = settings.site.consent.max_age if ConsentCategory.PREFERENCES in consent else None

        CookieHelper.remember(response, cookie, value, remembered)

    @staticmethod
    def sign_in(response: Response, token: str) -> None:
        CookieHelper.remember(response, settings.site.session_cookie, token, settings.site.cookie_max_age)

    @staticmethod
    def sign_out(response: Response) -> None:
        CookieHelper.forget(response, settings.site.session_cookie)

    @staticmethod
    def asset(name: str) -> str:
        """The build writes fixed names, so what tells a browser the file changed is the moment the build wrote it."""
        written = settings.site.assets / name

        return f"{settings.site.assets_url}/{name}?v={int(written.stat().st_mtime) if written.is_file() else settings.version}"

    @staticmethod
    def assets() -> dict:
        """Read on every page rather than once, because a build that runs while the server is up has to reach the next reload."""
        return {"styles_url": SiteHelper.asset("styles.css"), "scripts_url": SiteHelper.asset("scripts.js"), "favicon_url": SiteHelper.asset("favicon.svg")}

    @staticmethod
    def offered_categories() -> list[dict]:
        """What the consent page draws a row for, named and explained here so no template ever spells a key it built."""
        return [{"name": str(category), "label": I18nHelper.translate(f"site.cookies-{category}"), "lead": I18nHelper.translate(f"site.cookies-{category}-lead")} for category in settings.site.consent.optional]

    @staticmethod
    def context_of(page: Page, extra: dict | None = None) -> dict:
        return {
            "page": page,
            "request": page.request,
            "brand": page.brand,
            "user": page.user,
            "authentication": AuthenticationHelper.methods(AuthenticationSurface.SITE),
            "language": page.language,
            "languages": settings.languages,
            "flashes": page.flashes,
            "csrf_field": csrf_helper.FIELD,
            "csrf_token": page.csrf_token,
            "consent": page.consent,
            "consent_categories": SiteHelper.offered_categories(),
            "theme": page.theme,
            "navigation": {tag: address for tag, address in NAVIGATION.items() if tag in page.pages},
            "theme_drawn_as": DRAWN_AS.get(page.theme, ""),
            "day": partial(DateHelper.read_in, zone=page.zone, shape="%Y-%m-%d"),
            "moment": partial(DateHelper.read_in, zone=page.zone, shape="%Y-%m-%d %H:%M"),
            "next_theme": NEXT_THEME[page.theme],
            **SiteHelper.assets(),
            "canonical": page.canonical,
            "summary": TextHelper.summary,
            "shared_image": None,
            "structured": None,
            **(extra or {}),
        }

    @staticmethod
    def render(page: Page, template: str, extra: dict | None = None, status_code: int = 200) -> HTMLResponse:
        """Every page of the site leaves through here, so the session cookie of the form and the flash are settled in one place."""
        # A page that failed is not the page its address names, so it is kept out of an index exactly like the pages of an account.
        indexed = page.indexed and status_code == 200
        body = TemplateHelper.render(f"site/{template}", page.brand.code, SiteHelper.context_of(page, {"indexed": indexed, **(extra or {})}))
        response = HTMLResponse(body, status_code=status_code)

        CsrfHelper.remember(response, page.csrf_token)

        if page.flashes:
            SiteHelper.clear_flash(response)

        return response

    @staticmethod
    def redirect(path: str, messages: list[dict] | None = None) -> RedirectResponse:
        """A write answers a redirect, so a reload never sends the same form twice."""
        response = RedirectResponse(path, status_code=303)

        if messages:
            SiteHelper.flash(response, messages)

        return response

    @staticmethod
    def notice(key: str, level: str = "success", **params) -> dict:
        return {"level": level, "message": I18nHelper.translate(key, **params)}

    @staticmethod
    def refusal(error: AppError) -> dict:
        """A refusal said the way it was raised, with whatever it names inside its sentence, such as the ceiling a file went past."""
        return {"level": "error", "message": error.message}

    @staticmethod
    def setup(app: FastAPI, not_found) -> None:
        """The page drawn for an address that names nothing is handed in, because it is built where every page of the site is built."""

        @app.exception_handler(PageExpired)
        async def handle_page_expired(request: Request, exc: PageExpired):
            """The form is sent back to the page it was drawn on, where a token this site issued is waiting for it."""
            answer = RedirectResponse(SiteHelper.inside(Page.came_from(request)), status_code=303)

            SiteHelper.flash(answer, [SiteHelper.notice("error.csrf-invalid", "error")])

            return answer

        @app.exception_handler(SignInRequired)
        async def handle_sign_in_required(request: Request, exc: SignInRequired):
            """Where somebody was going is carried to the sign in, and coming back is always a GET, so a form names the page it was drawn on."""
            wanted = Page.address_of(request.url) if request.method == "GET" else Page.came_from(request)

            return RedirectResponse(f"/account/login?next={quote(SiteHelper.inside(wanted), safe='')}", status_code=303)

        @app.exception_handler(PageNotFound)
        async def handle_page_not_found(request: Request, exc: PageNotFound):
            return await not_found(request)

    @staticmethod
    def structured_data(page: Page) -> str:
        """Whose site this is and what it is called, which is what a search engine reads to name the site in a result."""
        home = page.brand.address("/")
        organization = {"@type": "Organization", "@id": f"{home}#organization", "name": page.brand.name, "url": home}
        website = {"@type": "WebSite", "@id": f"{home}#website", "name": page.brand.name, "url": home, "inLanguage": page.language, "publisher": {"@id": f"{home}#organization"}}

        return SiteHelper.script_json({"@context": "https://schema.org", "@graph": [organization, website]})

    @staticmethod
    def product_data(page: Page, product) -> str:
        """A product with the offer it is sold at, which is what a search engine needs to show a price beside a result."""
        # The column keeps three decimals for every currency, and an offer is read in the decimals its currency divides into, rounded the way a gateway is charged.
        price = product.price.quantize(Decimal(1).scaleb(-MoneyHelper.places(product.currency)), rounding=ROUND_HALF_UP)
        offer = {"@type": "Offer", "price": str(price), "priceCurrency": product.currency, "availability": "https://schema.org/InStock", "url": page.canonical}
        described = {"@context": "https://schema.org", "@type": "Product", "name": product.name, "url": page.canonical, "offers": offer}

        if product.description:
            described["description"] = TextHelper.summary(product.description)

        if product.image_url:
            described["image"] = [page.absolute(product.image_url)]

        return SiteHelper.script_json(described)

    @staticmethod
    def script_json(data: dict) -> str:
        body = json.dumps(data, ensure_ascii=False)

        # This is written into a script block, and a name carrying `</script>` would close it and turn the rest of the page into markup.
        return body.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


# The pages the navigation names, because every page of the site draws these links.
NAVIGATION = {tag: SiteHelper.content_path(tag) for tag in ("about", "terms", "privacy", "cookies")}


logger = logging.getLogger(__name__)


# What a browser drops before it reads an address, and the separator it reads as a slash.
STRIPPED = re.compile(r"[\x00-\x20\x7f\\]")


# One button carries the whole choice, so it names where the next press lands.
NEXT_THEME = {Theme.SYSTEM: Theme.LIGHT, Theme.LIGHT: Theme.DARK, Theme.DARK: Theme.SYSTEM}


# What the stylesheet calls each palette, because a person chooses light or dark and the theme that draws the dark one is named after the colour it is.
DRAWN_AS = {Theme.LIGHT: "light", Theme.DARK: "black"}
