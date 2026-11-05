from typing import Callable

from fastapi import APIRouter, Request, status

from enums.newsletter_status import NewsletterStatus
from helpers.api.crud_helper import CrudHelper
from helpers.auth.auth_helper import CurrentBrand
from helpers.brand import Brand
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.not_found_error import NotFoundError
from helpers.errors.validation_error import ValidationError
from schemas.newsletter_request import NewsletterRequest
from schemas.newsletter_subscription_schema import NewsletterSubscriptionSchema
from services.newsletter_subscription_service import newsletter_subscription_service

public_router = APIRouter(prefix="/newsletter", tags=["newsletter"])


class NewsletterRoutes:
    @staticmethod
    def confirmation_link(brand: Brand) -> Callable[[str], str]:
        """The link is clicked in a mail client and never inside the application, so it points at the site of the brand."""
        return lambda token: brand.address(f"/newsletter/confirm/{token}")

    @staticmethod
    @public_router.post("", status_code=status.HTTP_204_NO_CONTENT, summary="Ask to hear from a tenant")
    async def subscribe(request: Request, db: DatabaseSession, brand: CurrentBrand, payload: NewsletterRequest):
        """The address is written down as pending and hears nothing until it answers the confirmation."""
        if not await CaptchaHelper.verify(payload.captcha_answer, payload.captcha_token, request.client.host if request.client else None):
            raise ValidationError("error.captcha-invalid", "captcha_answer")

        await newsletter_subscription_service.subscribe(db, brand, payload.email, NewsletterRoutes.confirmation_link(brand))

    @staticmethod
    @public_router.post("/confirm/{token}", status_code=status.HTTP_204_NO_CONTENT, summary="Confirm a subscription")
    async def confirm(db: DatabaseSession, brand: CurrentBrand, token: str):
        await NewsletterRoutes.settle(db, brand, token, NewsletterStatus.CONFIRMED)

    @staticmethod
    @public_router.post("/unsubscribe/{token}", status_code=status.HTTP_204_NO_CONTENT, summary="Leave a newsletter")
    async def unsubscribe(db: DatabaseSession, brand: CurrentBrand, token: str):
        await NewsletterRoutes.settle(db, brand, token, NewsletterStatus.UNSUBSCRIBED)

    @staticmethod
    async def settle(db, brand: Brand, token: str, status_wanted: NewsletterStatus) -> None:
        """The token is the address proving it is the address, so one that names nothing is one that does not exist."""
        found = await newsletter_subscription_service.find_by_token(db, token)

        if found is None or found.tenant_id != brand.id:
            raise NotFoundError()

        await newsletter_subscription_service.settle(db, found, status_wanted)


router = CrudHelper.build_readonly_router(newsletter_subscription_service, NewsletterSubscriptionSchema, "/newsletter-subscriptions", "newsletter-subscriptions")
