"""What another machine answered is read as a map or as nothing, because a body nobody can parse is not a yes."""

import httpx2
import pytest

import helpers.postal_code.via_cep as helpers_via_cep_module
from helpers.errors.app_error import AppError
from helpers.remote_helper import RemoteHelper
from services.checkout_service import checkout_service


def answered(body: bytes, content_type: str = "application/json") -> httpx2.Response:
    return httpx2.Response(200, content=body, headers={"content-type": content_type})


def test_a_body_that_is_a_map_is_the_map():
    assert RemoteHelper.body_of(answered(b'{"url": "https://gateway.acme.com/x"}')) == {"url": "https://gateway.acme.com/x"}


@pytest.mark.parametrize("body", [b"<html>maintenance</html>", b"", b"[1, 2, 3]", b'"a string"', b"null"])
def test_a_body_that_is_not_a_map_is_nothing_at_all(body):
    """A gateway behind a proxy answers 200 with a page, and reading that as an answer is how a 500 reaches a buyer."""
    assert RemoteHelper.body_of(answered(body, "text/html")) == {}


async def test_a_captcha_answered_with_something_unreadable_is_a_refusal(monkeypatch):
    """The rule is that anything but a clean pass is a refusal, and a 200 nobody can parse is not a clean pass."""
    from helpers.captcha.captcha_helper import CaptchaHelper
    from helpers.settings import settings

    monkeypatch.setattr(settings.captcha, "provider", "recaptcha-v3")
    monkeypatch.setattr(settings.captcha, "secret_key", "secret")

    async def answer(self, *args, **kwargs):
        return answered(b"<html>down</html>", "text/html")

    monkeypatch.setattr(httpx2.AsyncClient, "post", answer)

    assert await CaptchaHelper.verify("token", None, None) is False


async def test_a_postal_code_answered_with_something_unreadable_is_not_found(monkeypatch):

    async def answer(self, *args, **kwargs):
        return answered(b"<html>down</html>", "text/html")

    monkeypatch.setattr(httpx2.AsyncClient, "get", answer)

    assert await helpers_via_cep_module.ViaCep().find("01001000") is None


async def test_a_checkout_the_gateway_never_named_a_session_for_is_refused(db, tenant, member, monkeypatch):
    """A 200 with no address is a session that was never opened, and sending a buyer nowhere is worse than saying so."""
    from tests.factories import make_integration, make_product

    integration = await make_integration(db, tenant)
    product = await make_product(db, tenant)

    monkeypatch.setattr(checkout_service, "gateway_of", lambda *args: _answered(integration))

    async def answer(self, *args, **kwargs):
        return answered(b"{}")

    monkeypatch.setattr(httpx2.AsyncClient, "post", answer)
    monkeypatch.setattr("services.integration_service.integration_service.read_secret", lambda integration: "sk_test")

    with pytest.raises(AppError) as refused:
        await checkout_service.for_product(db, tenant, member, product, "https://acme.com/ok", "https://acme.com/no")

    assert refused.value.code == "error.checkout-refused"


async def _answered(value):
    return value


async def silent(self, *args, **kwargs):
    raise httpx2.ConnectTimeout("nobody answered")


async def test_a_captcha_whose_verifier_never_answered_is_a_refusal(monkeypatch):
    """A network that did not answer is not a visitor that passed, and it is never a five hundred on the sign in either."""
    from helpers.captcha.captcha_helper import CaptchaHelper
    from helpers.settings import settings

    monkeypatch.setattr(settings.captcha, "provider", "recaptcha-v3")
    monkeypatch.setattr(settings.captcha, "secret_key", "secret")
    monkeypatch.setattr(httpx2.AsyncClient, "post", silent)

    assert await CaptchaHelper.verify("token", None, None) is False


async def test_a_postal_code_whose_service_never_answered_is_not_found(monkeypatch):

    monkeypatch.setattr(httpx2.AsyncClient, "get", silent)

    assert await helpers_via_cep_module.ViaCep().find("01001000") is None


async def test_a_checkout_whose_gateway_never_answered_is_refused_and_closes_the_purchase(db, tenant, member, monkeypatch):
    """No session opened means the buyer never left, so the purchase closes instead of waiting for good on a notice nobody will send."""
    from sqlalchemy import select

    from enums.purchase_status import PurchaseStatus
    from models.purchase import Purchase
    from tests.factories import make_integration, make_product

    integration = await make_integration(db, tenant)
    product = await make_product(db, tenant)

    monkeypatch.setattr(checkout_service, "gateway_of", lambda *args: _answered(integration))
    monkeypatch.setattr(httpx2.AsyncClient, "post", silent)
    monkeypatch.setattr("services.integration_service.integration_service.read_secret", lambda integration: "sk_test")

    with pytest.raises(AppError) as refused:
        await checkout_service.for_product(db, tenant, member, product, "https://acme.com/ok", "https://acme.com/no")

    assert refused.value.code == "error.checkout-refused"
    assert (await db.scalar(select(Purchase))).status == PurchaseStatus.FAILED
