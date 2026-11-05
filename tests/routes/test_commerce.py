import pytest

from helpers import cache_helper
from helpers.cache_helper import CacheHelper
from services.commerce_service import commerce_service
from tests.factories import make_product


@pytest.fixture
async def caching(monkeypatch):
    """The suite leaves the cache off like the machine somebody develops on, so a test about it turns it on for itself."""
    monkeypatch.setattr(cache_helper.settings.cache, "enabled", True)

    yield

    for space in cache_helper.app.spaces.values():
        await space.clear()


async def test_a_product_search_keeps_the_assembled_answer_under_the_term(caching, client, db, tenant, tenant_headers):
    product = await make_product(db, tenant, name="Alpha manual")
    await make_product(db, tenant, name="Beta guide")

    first = await client.get("/api/commerce/products?search=Alpha", headers=tenant_headers)

    product.name = "Changed manual"
    await db.commit()

    repeated = await client.get("/api/commerce/products?search=Alpha", headers=tenant_headers)
    another_key = await client.get("/api/commerce/products?search=Changed", headers=tenant_headers)

    assert [item["name"] for item in first.json()["items"]] == ["Alpha manual"]
    assert repeated.json() == first.json()
    assert [item["name"] for item in another_key.json()["items"]] == ["Changed manual"]


async def test_the_shared_catalogue_never_keeps_one_accounts_ownership(caching, client, db, tenant, member, member_headers, tenant_headers):
    product = await make_product(db, tenant)

    anonymous = await client.get("/api/commerce/products", headers=tenant_headers)
    await commerce_service.grant(db, member.id, product.id, "test")
    signed_in = await client.get("/api/commerce/products", headers=member_headers | tenant_headers)

    kept = await cache_helper.products.get(CacheHelper.named(surface="api", tenant=tenant.id, language="en"))

    assert anonymous.json()["items"][0]["owned"] is False
    assert signed_in.json()["items"][0]["owned"] is True
    assert "owned" not in kept[0]


async def test_the_catalogue_is_asked_of_the_database_once_while_the_answer_stands(caching, client, db, tenant, tenant_headers):
    await make_product(db, tenant)
    asked = []

    original = cache_helper.products.fetch

    async def counted(key, producer, **spans):
        asked.append(key)

        return await original(key, producer, **spans)

    cache_helper.products.fetch = counted

    try:
        await client.get("/api/commerce/products", headers=tenant_headers)
        await client.get("/api/commerce/products", headers=tenant_headers)
    finally:
        cache_helper.products.fetch = original

    assert len(asked) == 2
    assert len(set(asked)) == 1


async def test_the_cache_of_a_machine_somebody_develops_on_keeps_nothing(client, db, tenant, tenant_headers):
    product = await make_product(db, tenant, name="Before")

    await client.get("/api/commerce/products", headers=tenant_headers)

    product.name = "After"
    await db.commit()

    answer = await client.get("/api/commerce/products", headers=tenant_headers)

    assert [item["name"] for item in answer.json()["items"]] == ["After"]


async def test_an_application_is_told_which_wallet_the_credits_of_a_product_fall_in(client, db, tenant, tenant_headers, member, member_headers):
    """The site draws the credits with the name of their currency, and a card answered the same to both surfaces tells the application the same."""
    from tests.factories import make_currency

    coins = await make_currency(db, tenant, name="Coins")
    product = await make_product(db, tenant, slug="pack", credits=100, credits_currency_id=coins.id)

    listed = await client.get("/api/commerce/products", headers=tenant_headers)
    read = await client.get("/api/commerce/products/pack", headers=member_headers | tenant_headers)

    assert listed.json()["items"][0]["creditsCurrency"] == "Coins"
    assert (read.json()["creditsCurrency"], read.json()["owned"]) == ("Coins", False)

    await commerce_service.grant(db, member.id, product.id, "test")

    assert (await client.get("/api/commerce/products/pack", headers=member_headers | tenant_headers)).json()["owned"] is True
