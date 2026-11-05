from fastapi import APIRouter, Form, Request
from starlette.responses import RedirectResponse

from enums.banner_placement import BannerPlacement
from enums.consent_category import ConsentCategory
from enums.content_audience import ContentAudience
from enums.newsletter_status import NewsletterStatus
from enums.theme import Theme
from helpers import cache_helper
from helpers.cache_helper import CacheHelper
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.not_found_error import NotFoundError
from helpers.errors.page_not_found import PageNotFound
from helpers.errors.sign_in_required import SignInRequired
from helpers.settings import settings
from helpers.site.consent import Consent
from helpers.site.form_helper import FormHelper
from helpers.site.site_helper import NAMED_CONTENT, SiteHelper
from helpers.site.visitor_helper import VisitorHelper
from helpers.storage.storage_helper import storage
from routes.newsletter_routes import NewsletterRoutes
from routes.site.site_route_helper import CsrfToken, CurrentPage, SiteRouteHelper
from schemas.catalog_entry_schema import CatalogEntrySchema
from schemas.catalog_plan_schema import CatalogPlanSchema
from schemas.contact_request import ContactRequest
from schemas.newsletter_request import NewsletterRequest
from services.banner_service import banner_service
from services.contact_service import contact_service
from services.content_service import content_service
from services.gallery_photo_service import gallery_photo_service
from services.gallery_service import gallery_service
from services.newsletter_subscription_service import newsletter_subscription_service
from services.plan_service import plan_service
from services.product_service import product_service
from services.user_product_service import user_product_service

router = APIRouter(include_in_schema=False)


class PublicPages:
    @staticmethod
    async def gallery_cards(db, galleries: list) -> list[dict]:
        """The cards for the galleries the caller decided to draw, whose covers are read in one query and never one apiece."""
        covers = await gallery_photo_service.covers_for(db, [gallery.id for gallery in galleries])

        return [{"uuid": gallery.uuid, "title": gallery.title, "tag": gallery.tag, "description": gallery.description, "cover_url": storage.url(covers[gallery.id]) if gallery.id in covers else None} for gallery in galleries]

    @staticmethod
    def offered(plan) -> dict:
        return CatalogPlanSchema.of(plan).model_dump(mode="json")

    @staticmethod
    @router.get("/")
    async def home(page: CurrentPage, db: DatabaseSession):
        async def build():
            banners = await banner_service.list_active(db, page.brand.id, BannerPlacement.HOME, language=page.language)
            products = await product_service.list_reachable(db, page.brand.id)
            plans = await plan_service.list_offered(db, page.brand.id, page.language)

            # The home draws three, so it asks for the covers of three and not of every gallery the tenant has.
            galleries = (await gallery_service.list_reachable(db, page.brand.id, page.language))[:3]

            return {
                "banners": [{"uuid": banner.uuid, "title": banner.title, "url": banner.url, "image_url": storage.url(banner.image) if banner.image else None} for banner in banners],
                "products": [CatalogEntrySchema.of(product).model_dump(mode="json") for product in products if product.featured][:6],
                "plans": [PublicPages.offered(plan) for plan in plans if plan.featured] or [PublicPages.offered(plan) for plan in plans],
                "galleries": await PublicPages.gallery_cards(db, galleries),
            }

        assembled = await CacheHelper.answered(cache_helper.home, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language), build)
        assembled = assembled | {"products": [CatalogEntrySchema(**entry) for entry in assembled["products"]], "plans": [CatalogPlanSchema(**entry) for entry in assembled["plans"]]}

        # The absolute address in structured data belongs to this request, so it never enters a value shared between hosts or schemes.
        return SiteHelper.render(page, "pages/home.html", assembled | {"structured": SiteHelper.structured_data(page)})

    # A tag with an address of its own, which is the only address it is ever read at.
    @staticmethod
    @router.get("/about")
    async def about(page: CurrentPage, db: DatabaseSession):
        """A named address for one tag, because `/about` is what a person types and what a crawler expects to find."""
        return await PublicPages.content_page(page, db, "about")

    @staticmethod
    @router.get("/contact")
    async def contact(page: CurrentPage):
        return SiteHelper.render(page, "pages/contact.html", {"challenge": CaptchaHelper.issue(), "values": {}, "errors": {}})

    @staticmethod
    @router.post("/contact")
    async def send_contact(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, name: str = Form(""), email: str = Form(""), message: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form("")):
        SiteRouteHelper.guard(page, csrf_token)

        values = {"name": name, "email": email, "message": message}
        payload, errors = FormHelper.validated(ContactRequest, values)
        refused = errors | await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if refused:
            return SiteHelper.render(page, "pages/contact.html", {"challenge": CaptchaHelper.issue(), "values": values, "errors": refused}, status_code=422)

        await contact_service.send(db, page.brand, payload.name, payload.email, payload.message)

        return SiteHelper.redirect("/contact", [SiteHelper.notice("site.contact-sent")])

    @staticmethod
    @router.get("/content/{tag}")
    async def content(page: CurrentPage, db: DatabaseSession, tag: str):
        """A tag that has an address of its own is read there and nowhere else, or the same page would be two addresses."""
        if tag in NAMED_CONTENT:
            return RedirectResponse(NAMED_CONTENT[tag], status_code=301)

        return await PublicPages.content_page(page, db, tag)

    @staticmethod
    async def content_page(page, db, tag: str):
        async def build():
            found = await content_service.find_by_tag(db, tag, page.brand.id, page.language)

            if found is None:
                raise PageNotFound()

            return {"uuid": found.uuid, "title": found.title, "content": found.content, "audience": found.audience.value, "groups": await content_service.groups_of(db, found)}

        content = await CacheHelper.answered(cache_helper.content, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language, tag=tag), build)

        # A page drawn for somebody else is one a visitor with no session may still be let into by signing in, and one a signed in reader is not let into does not exist for them.
        if not await content_service.admits(db, ContentAudience(content["audience"]), content["groups"], page.user):
            if page.user is None and not content_service.opens_to_nobody(ContentAudience(content["audience"]), content["groups"]):
                raise SignInRequired()

            raise PageNotFound()

        return SiteHelper.render(page, "pages/content.html", {"content": content})

    @staticmethod
    @router.get("/gallery")
    async def galleries(page: CurrentPage, db: DatabaseSession):
        async def build():
            return await PublicPages.gallery_cards(db, await gallery_service.list_reachable(db, page.brand.id, page.language))

        items = await CacheHelper.answered(cache_helper.gallery, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language), build)

        return SiteHelper.render(page, "pages/gallery-list.html", {"galleries": items})

    @staticmethod
    @router.get("/gallery/{tag}")
    async def gallery(page: CurrentPage, db: DatabaseSession, tag: str):
        async def build():
            found = await gallery_service.find_by_tag(db, tag, page.brand.id, page.language)

            if found is None:
                raise PageNotFound()

            photos = await gallery_photo_service.list_of(db, found.id)

            return {"gallery": {"uuid": found.uuid, "title": found.title, "description": found.description}, "photos": [{"uuid": photo.uuid, "caption": photo.caption, "image_url": storage.url(photo.image)} for photo in photos]}

        assembled = await CacheHelper.answered(cache_helper.gallery, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language, tag=tag), build)
        cover = assembled["photos"][0]["image_url"] if assembled["photos"] else None

        return SiteHelper.render(page, "pages/gallery.html", assembled | {"shared_image": page.absolute(cover)})

    @staticmethod
    @router.get("/plans")
    async def plans(page: CurrentPage, db: DatabaseSession):
        async def build():
            return [PublicPages.offered(plan) for plan in await plan_service.list_offered(db, page.brand.id, page.language)]

        items = await CacheHelper.answered(cache_helper.plans, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language), build)

        return SiteHelper.render(page, "pages/plans.html", {"plans": [CatalogPlanSchema(**entry) for entry in items]})

    @staticmethod
    @router.get("/products")
    async def products(page: CurrentPage, db: DatabaseSession):
        async def build():
            return [CatalogEntrySchema.of(product).model_dump(mode="json") for product in await product_service.list_reachable(db, page.brand.id, None)]

        items = await CacheHelper.answered(cache_helper.products, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language), build)

        return SiteHelper.render(page, "pages/products.html", {"products": [CatalogEntrySchema(**entry) for entry in items]})

    @staticmethod
    @router.get("/products/{slug}")
    async def product(page: CurrentPage, db: DatabaseSession, slug: str):
        async def build():
            found = await product_service.find_reachable(db, page.brand.id, slug)

            if found is None:
                raise PageNotFound()

            return CatalogEntrySchema.of(found).model_dump(mode="json")

        found = await CacheHelper.answered(cache_helper.products, CacheHelper.named(surface="site", tenant=page.brand.id, language=page.language, slug=slug), build)

        # Owning is of one account and the cached card is everybody's, so it is asked for each reader after the card is read.
        owned = page.user is not None and await user_product_service.owned_by(db, page.user.id, found["id"])

        card = CatalogEntrySchema(**found)

        return SiteHelper.render(page, "pages/product.html", {"product": card, "owned": owned, "shared_image": page.absolute(card.image_url), "structured": SiteHelper.product_data(page, card)})

    @staticmethod
    @router.get("/newsletter")
    async def newsletter(page: CurrentPage):
        return SiteHelper.render(page, "pages/newsletter.html", {"challenge": CaptchaHelper.issue(), "values": {}, "errors": {}})

    @staticmethod
    @router.post("/newsletter")
    async def subscribe_newsletter(page: CurrentPage, db: DatabaseSession, csrf_token: CsrfToken = None, email: str = Form(""), captcha_answer: str = Form(""), captcha_token: str = Form("")):
        """An address is written down as pending and hears nothing until it answers the confirmation, so nobody signs anybody else up."""
        SiteRouteHelper.guard(page, csrf_token)

        values = {"email": email}
        payload, errors = FormHelper.validated(NewsletterRequest, values)
        refused = errors | await SiteRouteHelper.refused_by_captcha(page, captcha_answer, captcha_token)

        if refused:
            return SiteHelper.render(page, "pages/newsletter.html", {"challenge": CaptchaHelper.issue(), "values": values, "errors": refused}, status_code=422)

        await newsletter_subscription_service.subscribe(db, page.brand, payload.email, NewsletterRoutes.confirmation_link(page.brand))

        return SiteHelper.redirect("/", [SiteHelper.notice("site.newsletter-sent")])

    @staticmethod
    @router.get("/newsletter/confirm/{token}")
    async def confirm_newsletter_question(page: CurrentPage, db: DatabaseSession, token: str):
        return await PublicPages.newsletter_question(page, db, token, "confirm")

    @staticmethod
    @router.post("/newsletter/confirm/{token}")
    async def confirm_newsletter(page: CurrentPage, db: DatabaseSession, token: str, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        return await PublicPages.settle_newsletter(page, db, token, "confirm")

    @staticmethod
    @router.get("/newsletter/unsubscribe/{token}")
    async def unsubscribe_newsletter_question(page: CurrentPage, db: DatabaseSession, token: str):
        return await PublicPages.newsletter_question(page, db, token, "unsubscribe")

    @staticmethod
    @router.post("/newsletter/unsubscribe/{token}")
    async def unsubscribe_newsletter(page: CurrentPage, db: DatabaseSession, token: str, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        return await PublicPages.settle_newsletter(page, db, token, "unsubscribe")

    @staticmethod
    async def subscription_of(page, db, token: str):
        """The token is the address proving it is the address, so a link that names nothing is a page that does not exist."""
        found = await newsletter_subscription_service.find_by_token(db, token)

        if found is None or found.tenant_id != page.brand.id:
            raise PageNotFound()

        return found

    @staticmethod
    async def newsletter_question(page, db, token: str, answer: str):
        """A mail client and the scanner in front of it open a link on their own, so the link asks and only the answer sent from the page changes anything."""
        await PublicPages.subscription_of(page, db, token)
        _, heading, lead, button, _ = NEWSLETTER_ANSWERS[answer]

        return SiteHelper.render(page, "pages/answer.html", {"heading": heading, "lead": lead, "button": button, "next": None})

    @staticmethod
    async def settle_newsletter(page, db, token: str, answer: str):
        found = await PublicPages.subscription_of(page, db, token)
        status, _, _, _, message = NEWSLETTER_ANSWERS[answer]

        await newsletter_subscription_service.settle(db, found, status)

        return SiteHelper.redirect("/", [SiteHelper.notice(message)])

    @staticmethod
    @router.get("/cookies")
    async def cookies(page: CurrentPage):
        """Withdrawing has to be as easy as giving, so the answer has a page of its own and not only a banner."""
        return SiteHelper.render(page, "pages/cookies.html")

    @staticmethod
    @router.post("/cookies")
    async def settle_cookies(page: CurrentPage, csrf_token: CsrfToken = None, action: str = Form(""), next_path: str = Form("/", alias="next")):
        """Allowing everything and refusing everything are one click each, and choosing between them is the same form."""
        SiteRouteHelper.guard(page, csrf_token)

        answer = RedirectResponse(SiteHelper.inside(next_path), status_code=303)
        allowed = Consent.wanted(await page.request.form(), action)

        Consent.remember(answer, allowed)

        # The answer decides how long a cookie of preference lives, so the ones already written are rewritten under it.
        settled = Consent(allowed=frozenset(allowed), answered=True)

        # Only a choice somebody made is rewritten: writing the language the browser happened to ask for would turn it into a choice nobody made.
        if settings.site.language_cookie in page.request.cookies:
            SiteHelper.remember_preference(answer, settings.site.language_cookie, page.language, settled)

        if settings.site.theme_cookie in page.request.cookies:
            SiteHelper.remember_preference(answer, settings.site.theme_cookie, page.theme.value, settled)

        # Counting a reader is what the analytics category names, so withdrawing it takes the name away instead of keeping it unused.
        if ConsentCategory.ANALYTICS in allowed:
            VisitorHelper.remember(answer, VisitorHelper.carried(page.request))
        else:
            VisitorHelper.forget(answer)

        return answer

    @staticmethod
    @router.post("/language")
    async def choose_language(page: CurrentPage, csrf_token: CsrfToken = None, language: str = Form(""), next_path: str = Form("/", alias="next")):
        """The language the pages are read in, kept in a cookie: the language of the messages an account receives is chosen on its profile, and this never touches it."""
        SiteRouteHelper.guard(page, csrf_token)

        if language not in settings.languages:
            raise PageNotFound()

        answer = RedirectResponse(SiteHelper.inside(next_path), status_code=303)
        SiteHelper.remember_preference(answer, settings.site.language_cookie, language, page.consent)

        return answer

    @staticmethod
    @router.post("/theme")
    async def choose_theme(page: CurrentPage, csrf_token: CsrfToken = None, theme: str = Form(""), next_path: str = Form("/", alias="next")):
        """The palette follows the person and not the address, so the page is one address however it is drawn."""
        SiteRouteHelper.guard(page, csrf_token)

        if theme not in set(Theme):
            raise PageNotFound()

        answer = RedirectResponse(SiteHelper.inside(next_path), status_code=303)
        SiteHelper.remember_preference(answer, settings.site.theme_cookie, Theme(theme).value, page.consent)

        return answer

    @staticmethod
    @router.get("/{path:path}")
    async def anything_else(request: Request, path: str):
        """The site takes what is left, and a path of the API is an error and never a page dressed as a success."""
        if SiteHelper.owned_elsewhere(request):
            raise NotFoundError()

        raise PageNotFound()


# What each link of a newsletter letter asks, and what answering it does.
NEWSLETTER_ANSWERS = {
    "confirm": (NewsletterStatus.CONFIRMED, "site.newsletter-confirm-title", "site.newsletter-confirm-lead", "site.newsletter-confirm-button", "site.newsletter-confirmed"),
    "unsubscribe": (NewsletterStatus.UNSUBSCRIBED, "site.newsletter-unsubscribe-title", "site.newsletter-unsubscribe-lead", "site.newsletter-unsubscribe-button", "site.newsletter-unsubscribed"),
}
