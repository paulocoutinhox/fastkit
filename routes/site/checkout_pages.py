from fastapi import APIRouter
from starlette.responses import RedirectResponse

from enums.purchase_status import PurchaseStatus
from helpers.database.database_helper import DatabaseSession
from helpers.errors.app_error import AppError
from helpers.errors.page_not_found import PageNotFound
from helpers.site.site_helper import SiteHelper
from routes.site.site_route_helper import CsrfToken, CurrentPage, PrivatePage, SiteRouteHelper
from services.checkout_service import checkout_service
from services.plan_service import plan_service
from services.product_service import product_service
from services.purchase_service import purchase_service

router = APIRouter(include_in_schema=False)


class CheckoutPages:
    @staticmethod
    def endpoints(page) -> tuple[str, str]:
        """Where a gateway sends the buyer back, which is the site of the brand and never the host this request happened to name."""
        return page.brand.address("/checkout/success"), page.brand.address("/checkout/error")

    @staticmethod
    @router.post("/checkout/product/{slug}")
    async def buy_product(page: PrivatePage, db: DatabaseSession, slug: str, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        product = await product_service.find_reachable(db, page.brand.id, slug)

        if product is None:
            raise PageNotFound()

        success_url, cancel_url = CheckoutPages.endpoints(page)

        try:
            return RedirectResponse(await checkout_service.for_product(db, page.brand, page.user, product, success_url, cancel_url), status_code=303)
        except AppError as refused:
            return SiteHelper.redirect(f"/products/{slug}", [SiteHelper.refusal(refused)])

    @staticmethod
    @router.post("/checkout/plan/{code}")
    async def subscribe(page: PrivatePage, db: DatabaseSession, code: str, csrf_token: CsrfToken = None):
        SiteRouteHelper.guard(page, csrf_token)

        plan = next((offer for offer in await plan_service.list_offered(db, page.brand.id, page.language) if offer.code == code), None)

        if plan is None:
            raise PageNotFound()

        success_url, cancel_url = CheckoutPages.endpoints(page)

        try:
            return RedirectResponse(await checkout_service.for_plan(db, page.brand, page.user, plan, success_url, cancel_url), status_code=303)
        except AppError as refused:
            return SiteHelper.redirect("/plans", [SiteHelper.refusal(refused)])

    @staticmethod
    def drawn(settled: tuple[str, str, str], record) -> dict:
        """Trying again starts where the buyer left from, and what was bought is listed where it is kept, which is the product a purchase was for and the plans where a subscription writes none."""
        outcome, title_key, lead_key = settled

        if record is None:
            return {"outcome": outcome, "title_key": title_key, "lead_key": lead_key, "again": "/plans", "onward": "/account/subscriptions", "onward_key": "site.subscriptions"}

        return {"outcome": outcome, "title_key": title_key, "lead_key": lead_key, "again": f"/products/{record.product.slug}", "onward": "/account/purchases", "onward_key": "site.purchases"}

    @staticmethod
    async def mine(db, page, reference: str):
        """The purchase the gateway sent the buyer back about, when it is this account's."""
        if not reference or page.user is None:
            return None

        record = await purchase_service.find_by_reference(db, reference)

        return record if record is not None and record.user_id == page.user.id else None

    @staticmethod
    @router.get("/checkout/success")
    async def paid(page: CurrentPage, db: DatabaseSession, purchase: str = ""):
        """A card is charged before the buyer is back and a boleto is not, so the page reads the row instead of assuming, and a subscription writes no purchase of ours to read."""
        record = await CheckoutPages.mine(db, page, purchase)

        return SiteHelper.render(page, "checkout/result.html", CheckoutPages.drawn(ARRIVED if record is None else OUTCOMES[record.status], record))

    @staticmethod
    @router.get("/checkout/error")
    async def cancelled(page: CurrentPage, db: DatabaseSession, purchase: str = ""):
        return SiteHelper.render(page, "checkout/result.html", CheckoutPages.drawn(REFUSED, await CheckoutPages.mine(db, page, purchase)))


ARRIVED = ("paid", "site.checkout-success", "site.checkout-success-lead")

ON_ITS_WAY = ("pending", "site.checkout-pending", "site.checkout-pending-lead")

REFUSED = ("refused", "site.checkout-error", "site.checkout-error-lead")

OUTCOMES = {PurchaseStatus.PENDING: ON_ITS_WAY, PurchaseStatus.PAID: ARRIVED, PurchaseStatus.CANCELED: REFUSED, PurchaseStatus.FAILED: REFUSED, PurchaseStatus.REFUNDED: REFUSED, PurchaseStatus.CHARGED_BACK: REFUSED}
