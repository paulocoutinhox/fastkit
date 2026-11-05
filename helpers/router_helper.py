"""The order every router is registered in, which is what keeps a literal path from being swallowed."""

from fastapi import APIRouter, FastAPI

from helpers.api.crud_helper import RESOURCES
from helpers.settings import settings
from routes import (
    account_routes,
    auth_routes,
    authentication_routes,
    banner_routes,
    commerce_routes,
    contact_routes,
    content_routes,
    country_routes,
    credit_routes,
    currency_routes,
    email_routes,
    event_routes,
    gallery_routes,
    integration_routes,
    language_routes,
    meta_routes,
    newsletter_routes,
    report_routes,
    subscription_routes,
    system_log_routes,
    tenant_routes,
    upload_routes,
    user_routes,
    webhook_routes,
)
from routes.site import account_pages as site_account
from routes.site import authentication_pages as site_authentication
from routes.site import checkout_pages as site_checkout
from routes.site import public_pages as site_pages
from routes.site import seo_pages as site_seo

# The specific paths of a module come before its crud router, so a literal segment is never swallowed by the record id route.
ROUTERS: tuple[APIRouter, ...] = (
    meta_routes.router,
    auth_routes.router,
    authentication_routes.router,
    webhook_routes.router,
    account_routes.router,
    commerce_routes.account_router,
    upload_routes.router,
    report_routes.router,
    language_routes.public_router,
    country_routes.public_router,
    newsletter_routes.public_router,
    contact_routes.router,
    content_routes.public_router,
    banner_routes.public_router,
    gallery_routes.public_router,
    commerce_routes.public_router,
    event_routes.public_router,
    subscription_routes.public_router,
    subscription_routes.account_router,
    subscription_routes.activation_router,
    tenant_routes.router,
    language_routes.router,
    country_routes.router,
    user_routes.router,
    user_routes.address_router,
    user_routes.group_router,
    user_routes.group_member_router,
    content_routes.router,
    content_routes.category_router,
    content_routes.group_router,
    banner_routes.router,
    gallery_routes.router,
    gallery_routes.photo_router,
    commerce_routes.router,
    commerce_routes.purchase_router,
    commerce_routes.user_product_router,
    subscription_routes.plan_router,
    subscription_routes.entitlement_router,
    subscription_routes.plan_entitlement_router,
    subscription_routes.benefit_router,
    subscription_routes.router,
    subscription_routes.user_entitlement_router,
    subscription_routes.subscription_benefit_router,
    subscription_routes.benefit_grant_router,
    integration_routes.router,
    integration_routes.external_product_router,
    integration_routes.webhook_event_router,
    event_routes.router,
    email_routes.router,
    newsletter_routes.router,
    system_log_routes.router,
    credit_routes.write_router,
    credit_routes.router,
    currency_routes.router,
    currency_routes.balance_router,
)


RESOURCES.update(router.served for router in ROUTERS if hasattr(router, "served"))


# The site takes the root and its pages end in a catch all, so every router with paths of its own is registered before that one.
SITE_ROUTERS: tuple[APIRouter, ...] = (site_seo.router, site_account.router, site_authentication.router, site_checkout.router, site_pages.router)


class RouterHelper:
    @staticmethod
    def setup(app: FastAPI):
        for router in ROUTERS:
            app.include_router(router, prefix=settings.api_path)

    @staticmethod
    def setup_site(app: FastAPI):
        for router in SITE_ROUTERS:
            app.include_router(router)
