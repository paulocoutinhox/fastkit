"""The branches nothing else walks, each one a thing that happens and would be silent if it broke."""

import pytest
from sqlalchemy import select

import helpers.captcha.captcha_contract as helpers_captcha_contract_module
from enums.purchase_status import PurchaseStatus
from helpers.auth.signing_helper import SigningHelper
from helpers.settings import settings
from models.purchase import Purchase
from models.user_product import UserProduct
from services.commerce_service import commerce_service
from services.gallery_service import gallery_service
from services.gateways.gateway_helper import GatewayHelper
from services.product_service import product_service
from tests.factories import make_gallery, make_product


def test_a_value_carrying_no_signature_is_read_as_nothing():
    assert SigningHelper.unsign("flash", "no-dot-in-here") is None
    assert SigningHelper.unsign("flash", "") is None


def test_a_challenge_nobody_implemented_is_refused_where_it_is_built():
    """The base is a contract, so a provider that forgets half of it never reaches a form to fail in."""
    with pytest.raises(TypeError):
        type("Empty", (helpers_captcha_contract_module.Captcha,), {})()


async def balance_of(db, user, currency) -> int:
    """What the account holds of one currency, read from the balance the ledger of that currency explains."""
    from services.user_balance_service import user_balance_service

    held = await user_balance_service.list_for_user(db, user.id)

    return next((row.amount for row in held if row.currency_id == currency.id), 0)


def test_a_signature_header_carrying_junk_between_the_commas_is_read_past():
    moment, signatures = GatewayHelper.signature_parts("t=1,nonsense,v1=abc")

    assert moment == "1"
    assert signatures == ["abc"]


async def test_a_session_cookie_that_is_not_a_token_answers_nobody(site):
    site.cookies.set(settings.site.session_cookie, "not-a-jwt-at-all", domain="acme.test", path="/")

    answer = await site.get("/account", follow_redirects=False)

    assert answer.status_code == 303


async def test_a_flash_cookie_nobody_signed_is_read_as_no_message(site):
    site.cookies.set(settings.site.flash_cookie, "forged.by-somebody", domain="acme.test", path="/")

    answer = await site.get("/")

    assert answer.status_code == 200


async def test_the_account_removes_the_address_of_one_purpose(client, db, member, member_headers):
    payload = {"line1": "221B Baker Street", "city": "London", "state": "London", "postalCode": "NW16XE", "countryCode": "GB"}

    await client.put("/api/account/addresses/main", json=payload, headers=member_headers)

    removed = await client.delete("/api/account/addresses/main", headers=member_headers)

    assert removed.status_code == 204
    assert (await client.get("/api/account/addresses", headers=member_headers)).json()["items"] == []


async def test_removing_an_address_that_is_not_there_is_not_an_error(client, member_headers):
    assert (await client.delete("/api/account/addresses/billing", headers=member_headers)).status_code == 204


async def test_a_product_slug_naming_nothing_is_not_found(client, tenant_headers):
    assert (await client.get("/api/commerce/products/nothing-here", headers=tenant_headers)).status_code == 404


async def test_a_gallery_tag_naming_nothing_is_not_a_page(site, db, tenant):
    await make_gallery(db, tenant, tag="office")

    assert (await site.get("/gallery/nothing-here")).status_code == 404


async def test_a_sitemap_of_a_host_no_tenant_answers_for_is_not_a_page(app, monkeypatch):
    from httpx2 import ASGITransport, AsyncClient

    monkeypatch.setattr(settings.site, "default_tenant", "")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://nobody.test") as client:
        assert (await client.get("/sitemap.xml")).status_code == 404


async def test_a_recovery_the_rules_refuse_draws_the_form_again(site):
    from tests.conftest import opened

    token = await opened(site, "/account/password-recovery")

    assert (await site.post("/account/password-recovery", data={"csrf_token": token, "login": "x"})).status_code == 422


async def test_a_profile_the_rules_refuse_draws_the_form_again(signed_in):
    from tests.conftest import opened

    token = await opened(signed_in, "/account/profile")

    assert (await signed_in.post("/account/profile", data={"csrf_token": token, "username": "ab"})).status_code == 422


async def test_a_new_password_the_rules_refuse_draws_the_form_again(signed_in):
    from tests.conftest import opened

    token = await opened(signed_in, "/account/password")

    assert (await signed_in.post("/account/password", data={"csrf_token": token, "current_password": "s3cret-password", "new_password": "short"})).status_code == 422


async def test_a_gateway_with_no_key_cannot_open_a_checkout(db, tenant, member):
    from enums.provider import Provider
    from helpers.errors.app_error import AppError
    from services.checkout_service import checkout_service
    from tests.factories import make_integration

    integration = await make_integration(db, tenant, provider=Provider.STRIPE)

    with pytest.raises(AppError) as refused:
        await checkout_service.open_session(integration, {"mode": "payment"})

    assert refused.value.code == "error.checkout-unavailable"


async def test_a_gallery_is_given_the_tag_its_title_makes(db, tenant):
    gallery = await gallery_service.create(db, {"tenant_id": tenant.id, "title": "Our Office in London"})

    assert gallery.tag == "our-office-in-london"


async def test_a_currency_is_stored_the_way_a_gateway_reads_it(db, tenant):
    product = await product_service.create(db, {"tenant_id": tenant.id, "name": "Handbook", "currency": "usd"})

    assert product.currency == "USD"


async def test_a_payment_the_gateway_reports_twice_is_settled_once(db, tenant, member, currency):
    product = await make_product(db, tenant, credits=100, credits_currency_id=currency.id)
    purchase = await commerce_service.open_purchase(db, tenant, member, product, None)

    await commerce_service.settle_purchase(db, purchase, PurchaseStatus.PAID, "pi_1")
    await commerce_service.settle_purchase(db, purchase, PurchaseStatus.PAID, "pi_1")
    await db.refresh(member)

    assert await balance_of(db, member, currency) == 100
    assert len((await db.execute(select(UserProduct))).scalars().all()) == 1


async def test_a_payment_that_did_not_go_through_hands_nothing_over(db, tenant, member):
    product = await make_product(db, tenant)
    purchase = await commerce_service.open_purchase(db, tenant, member, product, None)

    await commerce_service.settle_purchase(db, purchase, PurchaseStatus.FAILED, "pi_2")
    await db.refresh(purchase)

    assert purchase.status == PurchaseStatus.FAILED
    assert purchase.paid_at is None
    assert await db.scalar(select(UserProduct)) is None


async def test_a_refund_marks_the_payment_and_never_reaches_for_what_it_bought(db, tenant, member):
    """What entered is the account's for good, so the money going back is a status and not a repossession."""
    product = await make_product(db, tenant)
    purchase = await commerce_service.open_purchase(db, tenant, member, product, None)

    await commerce_service.settle_purchase(db, purchase, PurchaseStatus.PAID, "pi_3")
    await commerce_service.settle_purchase(db, purchase, PurchaseStatus.REFUNDED)
    await db.refresh(purchase)

    assert purchase.status == PurchaseStatus.REFUNDED
    assert await db.scalar(select(UserProduct)) is not None


async def test_a_purchase_is_found_by_the_reference_this_side_minted(db, tenant, member):
    from services.purchase_service import purchase_service

    product = await make_product(db, tenant)
    purchase = await commerce_service.open_purchase(db, tenant, member, product, None)

    assert (await purchase_service.find_by_reference(db, purchase.reference)).id == purchase.id
    assert await purchase_service.find_by_reference(db, "nobody-minted-this") is None
    assert await db.scalar(select(Purchase)) is not None


async def test_a_machine_with_no_domain_of_its_own_serves_the_tenant_the_environment_names(client, tenant):
    """A developer machine answers on localhost, which is a host no tenant will ever carry."""
    answer = await client.get("/")

    assert answer.status_code == 200
    assert tenant.name in answer.text


async def test_the_products_a_benefit_may_hand_over_are_the_ones_its_entitlement_reaches(client, db, tenant, admin_headers):
    """The form asks the API to narrow the list, so an entitlement of one tenant never offers the product of another."""
    from tests.factories import make_entitlement, make_tenant

    entitlement = await make_entitlement(db, tenant)
    mine = await make_product(db, tenant, name="Mine")
    shared = await make_product(db, name="Shared")

    await make_product(db, await make_tenant(db, code="other", domain="other.test"), name="Theirs")

    listed = await client.get(f"/api/products/lookup?entitlementId={entitlement.id}", headers=admin_headers)

    assert sorted(item["id"] for item in listed.json()["items"]) == sorted([mine.id, shared.id])


async def test_the_currencies_a_credit_benefit_may_pay_in_are_the_ones_its_entitlement_reaches(client, db, tenant, admin_headers):
    """A credit benefit needs a currency, and the form offers the ones its entitlement's brand can hold, which the service would refuse otherwise."""
    from tests.factories import make_currency, make_entitlement, make_tenant

    entitlement = await make_entitlement(db, tenant)
    mine = await make_currency(db, tenant, code="gems", name="Gems")
    shared = await make_currency(db, None, code="coins", name="Coins")

    await make_currency(db, await make_tenant(db, code="other", domain="other.test"), code="stars", name="Stars")

    listed = await client.get(f"/api/currencies/lookup?entitlementId={entitlement.id}", headers=admin_headers)

    assert sorted(item["id"] for item in listed.json()["items"]) == sorted([mine.id, shared.id])


async def test_the_plans_a_gateway_may_be_pointed_at_are_the_ones_of_its_own_tenant(client, db, tenant, admin_headers):
    from enums.provider import Provider
    from tests.factories import make_integration, make_plan, make_tenant

    integration = await make_integration(db, tenant, provider=Provider.STRIPE)
    mine = await make_plan(db, tenant, code="monthly")

    await make_plan(db, await make_tenant(db, code="other", domain="other.test"), code="theirs")

    shared = await make_plan(db, None, code="everybody")
    listed = await client.get(f"/api/plans/lookup?integrationId={integration.id}", headers=admin_headers)

    # A shared plan is one every brand sells, so its own gateway may be pointed at it too.
    assert sorted(item["id"] for item in listed.json()["items"]) == sorted([mine.id, shared.id])


async def test_a_gateway_of_no_brand_is_pointed_at_the_plans_of_no_brand(client, db, admin_headers):
    """A single brand keeps every row in the null scope, and an IN over a null tenant matched nothing, so no product of a gateway could ever be mapped."""
    from enums.provider import Provider
    from tests.factories import make_integration, make_plan

    integration = await make_integration(db, None, provider=Provider.STRIPE)
    plan = await make_plan(db, None, code="monthly")

    listed = await client.get(f"/api/plans/lookup?integrationId={integration.id}", headers=admin_headers)
    nothing = await client.get("/api/plans/lookup?integrationId=999999", headers=admin_headers)

    assert [item["id"] for item in listed.json()["items"]] == [plan.id]
    assert nothing.json()["items"] == []


async def test_nothing_points_across_brands_even_from_an_operator_of_no_brand(client, db, tenant, admin_headers):
    """The form narrows each list and the service is what refuses: a gateway of one brand activating the plan of another would hand that brand's rights to the wrong buyer."""
    from enums.provider import Provider
    from tests.factories import make_currency, make_entitlement, make_integration, make_plan, make_tenant

    other = await make_tenant(db, code="other", domain="other.test")
    integration = await make_integration(db, tenant, provider=Provider.STRIPE)
    theirs = await make_plan(db, other, code="theirs")
    mine = await make_plan(db, tenant, code="mine")
    their_entitlement = await make_entitlement(db, other, code="their-right")
    my_entitlement = await make_entitlement(db, tenant, code="my-right")
    their_currency = await make_currency(db, other)

    external = await client.post("/api/external-products", json={"integrationId": integration.id, "planId": theirs.id, "externalId": "price_1"}, headers=admin_headers)
    granted = await client.post("/api/plan-entitlements", json={"planId": mine.id, "entitlementId": their_entitlement.id}, headers=admin_headers)
    benefit = await client.post("/api/benefits", json={"entitlementId": my_entitlement.id, "type": "credit", "target": "gold", "quantity": 5, "cadence": "on-activation", "currencyId": their_currency.id}, headers=admin_headers)
    product = await client.post("/api/products", json={"name": "Pack", "tenantId": tenant.id, "credits": 5, "creditsCurrencyId": their_currency.id, "currency": "USD", "price": "1"}, headers=admin_headers)

    assert (external.status_code, external.json()["errors"]) == (422, {"planId": "The related record was not found."})
    assert (granted.status_code, granted.json()["errors"]) == (422, {"entitlementId": "The related record was not found."})
    assert (benefit.status_code, benefit.json()["errors"]) == (422, {"currencyId": "The related record was not found."})
    assert (product.status_code, product.json()["errors"]) == (422, {"creditsCurrencyId": "The related record was not found."})

    shared = await make_plan(db, None, code="everybody")

    assert (await client.post("/api/external-products", json={"integrationId": integration.id, "planId": shared.id, "externalId": "price_2"}, headers=admin_headers)).status_code == 201

    # A shared plan is sold by every brand, so what it grants has to be shared too.
    shared_grant = await client.post("/api/plan-entitlements", json={"planId": shared.id, "entitlementId": my_entitlement.id}, headers=admin_headers)

    assert shared_grant.status_code == 422


@pytest.mark.parametrize("payload", [{"credits": 5}, {"credits": 0, "with_currency": True}])
async def test_credits_and_their_currency_go_together(client, db, admin_headers, payload):
    """Credits with no currency were never handed over, so the buyer paid for a pack and received nothing."""
    from tests.factories import make_currency

    body = {"name": "Pack", "currency": "USD", "price": "1", "credits": payload["credits"]}

    if payload.get("with_currency"):
        body["creditsCurrencyId"] = (await make_currency(db)).id

    answered = await client.post("/api/products", json=body, headers=admin_headers)

    assert answered.status_code == 422
    assert answered.json()["code"] == "error.product-credits-require-currency"


async def test_a_page_that_cannot_even_be_drawn_still_answers_something():
    """Whatever broke may be what the page needs, and a handler that raises leaves the visitor with no body at all."""
    from fastapi import FastAPI
    from httpx2 import ASGITransport, AsyncClient

    from helpers.errors.error_helper import ErrorHelper

    async def unreachable(request):
        raise RuntimeError("the database the page needs is the thing that broke")

    application = FastAPI()
    ErrorHelper.setup(application, None, unreachable)

    @application.get("/breaks")
    async def breaks():
        raise RuntimeError("something a bug would do")

    async with AsyncClient(transport=ASGITransport(app=application, raise_app_exceptions=False), base_url="http://probe.test") as visitor:
        answer = await visitor.get("/breaks")

    assert answer.status_code == 500
    assert answer.json()["code"] == "error.internal"
