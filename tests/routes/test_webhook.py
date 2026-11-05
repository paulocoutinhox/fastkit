import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

import httpx2
import pytest
from sqlalchemy import select, update

from enums.normalized_action import NormalizedAction
from enums.provider import Provider
from enums.subscription_status import SubscriptionStatus
from enums.webhook_event_status import WebhookEventStatus
from helpers.auth.security_helper import SecurityHelper
from helpers.date_helper import DateHelper
from models.external_product import ExternalProduct
from models.subscription import Subscription
from models.webhook_event import WebhookEvent
from services.gateways.gateway_helper import TOLERANCE
from tests.factories import make_integration, make_plan, save

SECRET = "sk-revenuecat"


def instant(days: float) -> str:
    return (DateHelper.now() + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def holds(**overrides) -> dict:
    return {"expires_date": instant(30), "period_type": "NORMAL", "store": "APP_STORE", "is_sandbox": False, "store_transaction_id": "txn-1", "purchase_date": instant(-1)} | overrides


def answering(subscriptions: dict | None = None):
    async def responder(self, request):
        return httpx2.Response(200, json={"subscriber": {"non_subscriptions": {}, "subscriptions": subscriptions if subscriptions is not None else {"mensal": holds()}}})

    return responder


async def wire(db, tenant, member, **overrides):
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT, revenuecat_api_key_encrypted=SecurityHelper.encrypt(SECRET), **overrides)
    plan = await make_plan(db, tenant)

    await save(db, ExternalProduct(integration_id=integration.id, plan_id=plan.id, external_id="mensal", active=True, meta={}))

    return integration, plan


def event(kind: str, member, **overrides) -> dict:
    payload = {"id": "evt-1", "type": kind, "app_user_id": member.token, "product_id": "mensal", "original_transaction_id": "txn-1", "price": 3.9, "price_in_purchased_currency": 19.9, "currency": "BRL", "environment": "PRODUCTION"} | overrides

    return {"api_version": "1.0", "event": payload}


@pytest.fixture(autouse=True)
def provider_answers(monkeypatch):
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", answering())


async def test_an_event_is_a_trigger_and_what_the_provider_holds_is_what_is_written(client, db, tenant, member):
    """The body of an event never decides the state, so a lost or reordered one can never leave a wrong answer behind."""
    integration, plan = await wire(db, tenant, member)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member))
    subscription = await db.scalar(select(Subscription))

    assert response.json() == {"status": "completed", "action": "activate"}
    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.plan_id == plan.id


async def test_an_event_whose_type_this_side_never_learned_still_reads_the_account(client, db, tenant, member):
    """What matters is that something moved for that account, and the provider is asked what it was."""
    integration, _ = await wire(db, tenant, member)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("PAYWALL_IMPRESSION", member))

    assert response.json()["status"] == WebhookEventStatus.COMPLETED
    assert await db.scalar(select(Subscription)) is not None


async def test_the_same_event_arriving_twice_is_one_row_and_one_reading(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member)
    payload = event("INITIAL_PURCHASE", member)

    await client.post(f"/api/webhooks/{integration.webhook_key}", json=payload)
    await client.post(f"/api/webhooks/{integration.webhook_key}", json=payload)

    events = (await db.execute(select(WebhookEvent))).scalars().all()
    subscriptions = (await db.execute(select(Subscription))).scalars().all()

    assert len(events) == 1
    assert len(subscriptions) == 1


async def test_a_row_another_delivery_already_wrote_is_read_instead_of_erroring(db, tenant, member):
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)

    def arriving():
        return WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-race", payload_hash="h", status=WebhookEventStatus.RECEIVED, payload={}, meta={})

    winner = await module.webhook_service.store(db, arriving())
    loser = await module.webhook_service.store(db, arriving())

    assert loser.id == winner.id


async def test_an_event_naming_an_account_of_another_tenant_is_ignored(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member, app_user_id="00000000-0000-0000-0000-000000000000"))
    record = await db.scalar(select(WebhookEvent))

    assert response.json()["status"] == WebhookEventStatus.IGNORED
    assert record.error_code == "unresolved"
    assert await db.scalar(select(Subscription)) is None


async def test_an_event_naming_nobody_is_ignored(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member, app_user_id=None))

    assert response.json()["status"] == WebhookEventStatus.IGNORED


async def test_the_kind_of_event_is_kept_for_the_operator_to_read(client, db, tenant, member):
    """It decides nothing, and it is still what the grid of events is filtered and understood by."""
    integration, _ = await wire(db, tenant, member)

    await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("CANCELLATION", member, cancel_reason="CUSTOMER_SUPPORT"))
    record = await db.scalar(select(WebhookEvent))

    # The name the gateway gave it stays in the payload, and what this side acts on is the action it became.
    assert record.payload["event"]["type"] == "CANCELLATION"
    assert record.action == NormalizedAction.REFUND


async def test_what_the_buyer_paid_is_kept_in_the_currency_they_paid_it(client, db, tenant, member, member_headers):
    """What `price` carries is the dollar figure, and `price_in_purchased_currency` is the money that left their account."""
    integration, _ = await wire(db, tenant, member)

    await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member))

    subscription = await db.scalar(select(Subscription))
    items = (await client.get(f"/api/subscriptions/{subscription.id}/transactions", headers=member_headers)).json()["items"]

    assert Decimal(items[0]["amount"]) == Decimal("19.90")
    assert items[0]["currency"] == "BRL"


@pytest.mark.parametrize("overrides", [{"currency": None}, {"currency": "USDX"}, {"price_in_purchased_currency": "not a number"}, {"price_in_purchased_currency": "NaN"}, {"price_in_purchased_currency": True}, {"price_in_purchased_currency": 10_000_000_000_000}])
async def test_an_amount_that_cannot_be_read_as_money_is_kept_as_no_amount(client, db, tenant, member, member_headers, overrides):
    """A figure without its currency draws nothing a reader can use, and one that is not a number would fail the notice every time it is delivered."""
    integration, _ = await wire(db, tenant, member)

    answer = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member, **overrides))

    subscription = await db.scalar(select(Subscription))
    items = (await client.get(f"/api/subscriptions/{subscription.id}/transactions", headers=member_headers)).json()["items"]

    assert answer.json()["status"] == WebhookEventStatus.COMPLETED
    assert items[0]["amount"] is None


async def test_a_sandbox_event_is_read_like_any_other(client, db, tenant, member):
    """A test purchase has to work end to end, or there is no way to test the thing that takes money."""
    integration, _ = await wire(db, tenant, member)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member, environment="SANDBOX"))

    assert response.json()["status"] == WebhookEventStatus.COMPLETED


async def test_a_gateway_that_calls_with_get_is_answered_the_same(client, db, tenant):
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    response = await client.get(f"/api/webhooks/{integration.webhook_key}?topic=payment&id=123")
    record = await db.scalar(select(WebhookEvent))

    assert response.status_code == 200
    assert record.meta["method"] == "GET"
    assert record.meta["query"] == {"topic": "payment", "id": "123"}


async def test_a_gateway_that_posts_a_form_is_written_down_whole(client, db, tenant):
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    await client.post(f"/api/webhooks/{integration.webhook_key}", data={"type": "payment", "data_id": "123"})
    record = await db.scalar(select(WebhookEvent))

    assert record.payload == {"type": "payment", "data_id": "123"}


async def test_a_body_that_is_not_json_at_all_is_kept_as_it_came(client, db, tenant):
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    await client.post(f"/api/webhooks/{integration.webhook_key}", content=b"<xml><pago/></xml>", headers={"Content-Type": "application/xml"})
    record = await db.scalar(select(WebhookEvent))

    assert record.payload == {"body": "<xml><pago/></xml>"}


async def test_the_headers_are_kept_except_the_one_that_proves_who_called(client, db, tenant):
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    await client.post(f"/api/webhooks/{integration.webhook_key}", json={"type": "payment"}, headers={"Authorization": "segredo", "X-Signature": "ts=1,v1=abc"})
    record = await db.scalar(select(WebhookEvent))

    assert record.meta["headers"]["x-signature"] == "ts=1,v1=abc"
    assert "authorization" not in record.meta["headers"]


async def test_a_call_that_carries_nothing_is_not_written_down(client, db, tenant):
    """A gateway probing the address is not an event, and a row for every probe would be noise forever."""
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    response = await client.get(f"/api/webhooks/{integration.webhook_key}")

    assert response.status_code == 200
    assert await db.scalar(select(WebhookEvent)) is None


async def test_a_json_body_that_is_not_what_the_gateway_sends_is_kept_and_not_read(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json={"hello": "world"})
    record = await db.scalar(select(WebhookEvent))

    assert response.json()["status"] == WebhookEventStatus.IGNORED
    assert record.error_code == "unread"


async def test_a_wrong_secret_never_reaches_the_payload(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member, revenuecat_webhook_secret_encrypted=SecurityHelper.encrypt("whsec-certo"))

    wrong = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member), headers={"Authorization": "whsec-errado"})
    missing = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member))

    assert wrong.status_code == 401
    assert wrong.json()["code"] == "error.webhook-signature-invalid"
    assert missing.status_code == 401
    assert await db.scalar(select(WebhookEvent)) is None


async def test_a_secret_carrying_anything_but_ascii_is_refused_and_never_crashes(client, db, tenant, member):
    """A header arrives as bytes and is read back as latin-1, and comparing that as text raises where the answer owed is a plain refusal."""
    integration, _ = await wire(db, tenant, member, revenuecat_webhook_secret_encrypted=SecurityHelper.encrypt("whsec-certo"))

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member), headers={"Authorization": "whsec-çerto".encode("latin-1")})

    assert response.status_code == 401
    assert response.json()["code"] == "error.webhook-signature-invalid"


async def test_the_right_secret_gets_through(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member, revenuecat_webhook_secret_encrypted=SecurityHelper.encrypt("whsec-certo"))

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member), headers={"Authorization": "whsec-certo"})

    assert response.status_code == 200


async def test_a_signed_call_is_verified_against_the_body_that_arrived(client, db, tenant, member):
    """The signature covers `<t>.<raw body>`, so anything that reserializes the body would fail a valid call."""
    integration, _ = await wire(db, tenant, member, revenuecat_webhook_secret_encrypted=SecurityHelper.encrypt("assinatura-secreta"))
    body = json.dumps(event("INITIAL_PURCHASE", member)).encode()
    stamp = int(DateHelper.now().timestamp())
    signature = hmac.new(b"assinatura-secreta", f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()

    right = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json", "X-RevenueCat-Webhook-Signature": f"t={stamp},v1={signature}"})
    wrong = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json", "X-RevenueCat-Webhook-Signature": f"t={stamp},v1=deadbeef"})
    malformed = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json", "X-RevenueCat-Webhook-Signature": "sem-nada"})

    assert right.status_code == 200
    assert wrong.status_code == 401
    assert malformed.status_code == 401


async def test_a_secret_being_rolled_signs_twice_and_either_one_answers(client, db, tenant, member):
    """The header is read by the one parser both gateways share, so a secret in rotation is not refused on one of them and taken on the other."""
    integration, _ = await wire(db, tenant, member, revenuecat_webhook_secret_encrypted=SecurityHelper.encrypt("o-atual"))
    body = json.dumps(event("INITIAL_PURCHASE", member)).encode()
    stamp = int(DateHelper.now().timestamp())
    old = hmac.new(b"o-anterior", f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    current = hmac.new(b"o-atual", f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()

    # Which of the two comes first is the gateway's business, so both orders are the same call.
    for header in (f"t={stamp},v1={old},v1={current}", f"t={stamp},v1={current},v1={old}"):
        assert (await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json", "X-RevenueCat-Webhook-Signature": header})).status_code == 200


async def test_an_address_nobody_owns_answers_not_found(client):
    assert (await client.post("/api/webhooks/chave-que-nao-existe", json={"event": {}})).status_code == 404


async def test_an_integration_that_is_off_answers_nothing(client, db, tenant, member):
    integration, _ = await wire(db, tenant, member, active=False)

    assert (await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member))).status_code == 404


async def test_a_provider_with_no_reading_is_still_written_down(client, db, tenant):
    """Losing what arrived is worse than not reading it, and this row is what a parser is written against."""
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", json={"action": "payment.created", "data": {"id": "123"}})
    record = await db.scalar(select(WebhookEvent))

    assert response.json()["status"] == WebhookEventStatus.IGNORED
    assert record.error_code == "unread"
    assert record.payload["action"] == "payment.created"


async def test_each_tenant_answers_only_for_its_own_address(client, db, tenant, member):
    first, _ = await wire(db, tenant, member)
    second = await make_integration(db, tenant, provider=Provider.STRIPE)

    assert first.webhook_key != second.webhook_key

    response = await client.post(f"/api/webhooks/{second.webhook_key}", json=event("INITIAL_PURCHASE", member))

    # The other address belongs to a gateway whose notices are signed, so a call that is not one of its own is refused before it is read.
    assert response.status_code == 401
    assert await db.scalar(select(Subscription)) is None


async def test_an_event_that_breaks_is_kept_and_the_failure_is_raised(db, tenant, member, monkeypatch):
    """The provider retries what did not stick, so the arrival is durable before anything reads it."""
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)
    integration_id = integration.id
    call = module.InboundCall(method="POST", headers={"content-type": "application/json"}, body=json.dumps(event("INITIAL_PURCHASE", member)).encode())

    async def explode(*args, **kwargs):
        raise RuntimeError("the reconciliation fell over")

    monkeypatch.setattr(module.PROVIDERS[Provider.REVENUECAT], "state_from_query", explode)

    with pytest.raises(RuntimeError):
        await module.webhook_service.ingest(db, integration, call)

    record = await db.scalar(select(WebhookEvent).where(WebhookEvent.integration_id == integration_id))

    assert record.status == WebhookEventStatus.FAILED
    assert record.error_code == "RuntimeError"
    assert record.attempts == 1


async def test_a_notice_whose_gateway_did_not_answer_fails_so_it_is_delivered_again(db, tenant, member, monkeypatch):
    """The notice only says to ask, so a gateway that did not answer the question leaves the notice unhandled and never completed."""
    from services import webhook_service as module
    from services.gateways.silent import Silent

    integration, _ = await wire(db, tenant, member)
    integration_id = integration.id
    call = module.InboundCall(method="POST", headers={"content-type": "application/json"}, body=json.dumps(event("INITIAL_PURCHASE", member)).encode())

    async def silent(self, request):
        return httpx2.Response(503, request=request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", silent)

    with pytest.raises(Silent):
        await module.webhook_service.ingest(db, integration, call)

    record = await db.scalar(select(WebhookEvent).where(WebhookEvent.integration_id == integration_id))

    assert record.status == WebhookEventStatus.FAILED
    assert record.error_code == "Silent"


async def test_a_notice_whose_last_attempt_died_is_closed_as_failed(db, tenant, member):
    """Past its attempts the retry pass never reads it again, and only a closed notice is ever reached by retention."""
    from datetime import timedelta

    from services.delivery_service import ABANDONED_AFTER
    from services.webhook_service import MAX_ATTEMPTS, webhook_service

    integration, _ = await wire(db, tenant, member)
    record = await save(
        db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-spent", payload_hash="h", payload={}, status=WebhookEventStatus.PROCESSING, attempts=MAX_ATTEMPTS, occurred_at=DateHelper.now(), updated_at=DateHelper.now() - ABANDONED_AFTER - timedelta(minutes=1), meta={})
    )

    assert await webhook_service.close_exhausted(db) == 1

    await db.refresh(record)

    assert (record.status, record.error_code) == (WebhookEventStatus.FAILED, "abandoned")


async def test_what_failed_is_picked_up_by_this_side_after_the_gateway_gives_up(db, tenant, member, monkeypatch):
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)
    integration_id = integration.id
    call = module.InboundCall(method="POST", headers={"content-type": "application/json"}, body=json.dumps(event("INITIAL_PURCHASE", member)).encode())

    async def explode(*args, **kwargs):
        raise RuntimeError("fell over")

    monkeypatch.setattr(module.PROVIDERS[Provider.REVENUECAT], "state_from_query", explode)

    with pytest.raises(RuntimeError):
        await module.webhook_service.ingest(db, integration, call)

    monkeypatch.undo()
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", answering())

    done = await module.webhook_service.retry_failed(db)
    record = await db.scalar(select(WebhookEvent).where(WebhookEvent.integration_id == integration_id))

    assert len(done) == 1
    assert record.status == WebhookEventStatus.COMPLETED
    assert record.attempts == 2


async def test_the_retry_stops_taking_rows_once_its_window_is_spent(db, tenant, member, monkeypatch):
    """Each retry may ask the gateway, and a row the cycle job cuts in the middle would sit processing until it is abandoned."""
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)

    await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="late", payload_hash="late", status=WebhookEventStatus.FAILED, payload={"sem": "evento"}, meta={}))
    monkeypatch.setattr(module, "RETRY_WINDOW", timedelta(0))

    done = await module.webhook_service.retry_failed(db)
    record = await db.scalar(select(WebhookEvent).where(WebhookEvent.external_event_id == "late"))

    assert done == []
    assert record.status == WebhookEventStatus.FAILED
    assert record.attempts == 0


async def test_the_retry_gives_up_on_what_it_cannot_read(db, tenant, member):
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)

    await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="y", payload_hash="y", error_code="unread", status=WebhookEventStatus.FAILED, payload={"sem": "evento"}, meta={}))

    done = await module.webhook_service.retry_failed(db)
    record = await db.scalar(select(WebhookEvent).where(WebhookEvent.external_event_id == "y"))

    assert done == []
    assert record.status == WebhookEventStatus.IGNORED


async def test_a_failure_that_repeats_on_the_retry_stays_failed(db, tenant, member, monkeypatch):
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)
    call = module.InboundCall(method="POST", headers={"content-type": "application/json"}, body=json.dumps(event("INITIAL_PURCHASE", member)).encode())

    async def explode(*args, **kwargs):
        raise RuntimeError("keeps falling over")

    monkeypatch.setattr(module.PROVIDERS[Provider.REVENUECAT], "state_from_query", explode)

    with pytest.raises(RuntimeError):
        await module.webhook_service.ingest(db, integration, call)

    done = await module.webhook_service.retry_failed(db)
    record = await db.scalar(select(WebhookEvent))

    assert done == []
    assert record.status == WebhookEventStatus.FAILED
    assert record.attempts == 2


async def test_one_event_failing_again_does_not_stop_the_retry_of_the_next(db, tenant, member, monkeypatch):
    """The pass recovers a queue and not a row, so the second stuck event is reached even after the first falls over again."""
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)

    for external in ("first", "second"):
        await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id=external, payload_hash=external, status=WebhookEventStatus.FAILED, payload=event("INITIAL_PURCHASE", member, id=external), meta={}))

    async def explode_once(*args, **kwargs):
        monkeypatch.undo()
        monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", answering())

        raise RuntimeError("fell over")

    monkeypatch.setattr(module.PROVIDERS[Provider.REVENUECAT], "state_from_query", explode_once)

    done = await module.webhook_service.retry_failed(db)

    assert [record.external_event_id for record in done] == ["second"]


async def test_the_admin_reads_the_address_of_an_integration(client, db, tenant, admin_headers):
    integration = await make_integration(db, tenant, provider=Provider.REVENUECAT)

    response = await client.get(f"/api/integrations/{integration.id}", headers=admin_headers)

    assert response.json()["webhookKey"] == integration.webhook_key


async def test_an_integration_created_by_the_admin_is_born_with_its_own_address(client, db, tenant, admin_headers):
    payload = {"tenantId": tenant.id, "provider": Provider.REVENUECAT}

    first = await client.post("/api/integrations", json=payload, headers=admin_headers)
    second = await client.post("/api/integrations", json=payload | {"provider": Provider.STRIPE}, headers=admin_headers)

    assert first.json()["webhookKey"]
    assert first.json()["webhookKey"] != second.json()["webhookKey"]


async def test_the_address_is_not_something_the_admin_can_write(client, db, tenant, admin_headers):
    response = await client.post("/api/integrations", json={"tenantId": tenant.id, "provider": Provider.REVENUECAT, "webhookKey": "escolhida-a-mao"}, headers=admin_headers)

    assert response.status_code == 422


async def test_the_provider_contract_says_what_a_gateway_has_to_answer(db):
    """A gateway that skips one of them fails where it is written, not deep inside a pass."""
    from services.gateways.inbound_call import InboundCall
    from services.gateways.payment_provider import PaymentProvider

    gateway = PaymentProvider()
    call = InboundCall(method="POST")

    assert gateway.queryable is False
    assert gateway.event_stated is False

    with pytest.raises(NotImplementedError):
        gateway.authenticate(None, call, "")

    with pytest.raises(NotImplementedError):
        await gateway.read(None, call, None)

    with pytest.raises(NotImplementedError):
        await gateway.state_from_query("k", "t", None)


async def test_an_event_a_dead_node_left_mid_flight_is_picked_up(db, tenant, member, monkeypatch):
    """A deploy between the mark and the reading leaves a row nobody would ever look at again."""
    from datetime import timedelta

    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)

    stuck = await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-parado", payload_hash="h", status=WebhookEventStatus.PROCESSING, payload=event("INITIAL_PURCHASE", member), meta={}))
    stuck.updated_at = DateHelper.now() - timedelta(hours=2)
    await db.commit()

    done = await module.webhook_service.retry_failed(db)
    await db.refresh(stuck)

    assert len(done) == 1
    assert stuck.status == WebhookEventStatus.COMPLETED


async def test_an_event_another_node_is_running_right_now_is_left_alone(db, tenant, member):
    """A live node finishes in seconds, so a fresh processing row belongs to somebody else."""
    from services import webhook_service as module

    integration, _ = await wire(db, tenant, member)

    await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-vivo", payload_hash="h", status=WebhookEventStatus.PROCESSING, payload=event("INITIAL_PURCHASE", member), meta={}))

    assert await module.webhook_service.retry_failed(db) == []


@pytest.mark.parametrize("stamp", ["not-a-number", "17.5", 10**25])
async def test_a_stamp_nothing_can_read_never_costs_the_whole_notice(client, db, tenant, member, stamp):
    """The event is read before it is written down, so a raise here loses what arrived and the gateway retries into nothing."""
    integration, _ = await wire(db, tenant, member)

    body = event("INITIAL_PURCHASE", member)
    body["event"]["event_timestamp_ms"] = stamp

    answer = await client.post(f"/api/webhooks/{integration.webhook_key}", json=body)

    assert answer.json()["status"] == WebhookEventStatus.COMPLETED
    assert (await db.scalar(select(WebhookEvent))).occurred_at is None


@pytest.mark.parametrize("stamp", ["not-a-date", "2026-13-45T00:00:00Z", "yesterday"])
async def test_a_date_the_provider_answered_that_nothing_can_read_is_read_as_none(stamp):
    """The subscriber endpoint answers ISO 8601, and one that is not still has to leave the rest of the answer readable."""
    from enums.provider import Provider
    from services.gateways.gateway_providers import PROVIDERS

    assert PROVIDERS[Provider.REVENUECAT].instant(stamp) is None
    assert PROVIDERS[Provider.REVENUECAT].instant("2026-08-19T12:00:00Z") is not None


async def test_a_signature_somebody_kept_is_refused_however_right_it_is(client, db, tenant, member):
    """RevenueCat signs each delivery afresh, retries included, so a stamp older than the window is a call somebody captured and sent again."""
    integration, _ = await wire(db, tenant, member, revenuecat_webhook_secret_encrypted=SecurityHelper.encrypt("assinatura-secreta"))
    body = json.dumps(event("INITIAL_PURCHASE", member)).encode()
    stale = int((DateHelper.now() - TOLERANCE - timedelta(seconds=10)).timestamp())
    signature = hmac.new(b"assinatura-secreta", f"{stale}.".encode() + body, hashlib.sha256).hexdigest()

    kept = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json", "X-RevenueCat-Webhook-Signature": f"t={stale},v1={signature}"})

    assert kept.status_code == 401


async def test_an_event_is_taken_by_one_reader_and_the_other_is_told_it_is_taken(db, tenant, member):
    """The retry pass and a redelivery reach the same row, and reading it twice is what the claim exists to stop."""
    from services.webhook_service import webhook_service

    integration, _ = await wire(db, tenant, member)
    record = await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-disputado", payload_hash="h", status=WebhookEventStatus.FAILED, payload=event("INITIAL_PURCHASE", member), meta={}))

    assert await webhook_service.claim(db, record.id) is True
    assert await webhook_service.claim(db, record.id) is False

    await db.refresh(record)

    assert record.status is WebhookEventStatus.PROCESSING
    assert record.attempts == 1


async def test_a_delivery_of_an_event_another_reader_is_holding_is_not_read_again(client, db, tenant, member):
    """A gateway redelivers what it is unsure about, and the pass may be inside that very row when it arrives."""
    integration, _ = await wire(db, tenant, member)
    body = json.dumps(event("INITIAL_PURCHASE", member)).encode()

    first = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json"})
    held = await db.scalar(select(WebhookEvent).where(WebhookEvent.integration_id == integration.id))

    assert first.status_code == 200

    # The row is put back the way a reader holding it looks, which is what a redelivery lands on.
    await db.execute(update(WebhookEvent).where(WebhookEvent.id == held.id).values(status=WebhookEventStatus.PROCESSING, attempts=1))
    await db.commit()

    again = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"Content-Type": "application/json"})
    await db.refresh(held)

    assert again.status_code == 200
    assert held.attempts == 1, "the delivery read a row somebody else was holding"
    assert held.status is WebhookEventStatus.PROCESSING


async def test_a_row_another_reader_took_between_the_read_and_the_claim_is_left_alone(db, tenant, member, monkeypatch):
    """The pass reads its queue once and claims one row at a time, so a row can already be gone by the time it asks for that one."""
    from services.webhook_service import webhook_service

    integration, _ = await wire(db, tenant, member)
    record = await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-tomado", payload_hash="h", status=WebhookEventStatus.FAILED, payload=event("INITIAL_PURCHASE", member), meta={}))
    taking = webhook_service.claim

    async def by_somebody_else(session, record_id):
        # The other reader really takes it, so the row is left the way a race leaves it.
        await taking(session, record_id)

        return False

    monkeypatch.setattr(webhook_service, "claim", by_somebody_else)

    assert await webhook_service.retry_failed(db) == []

    await db.refresh(record)

    assert record.status is WebhookEventStatus.PROCESSING


def holding_per_account(held: dict[str, dict]):
    """RevenueCat answers each account what it holds, which after a transfer is two different answers."""

    async def responder(self, request):
        token = request.url.path.rsplit("/", 1)[-1]

        return httpx2.Response(200, json={"subscriber": {"non_subscriptions": {}, "subscriptions": held.get(token, {})}})

    return responder


def transfer(leaving: list, receiving: list) -> dict:
    """What a transfer arrives as today: no app user at all, only who the purchases left and who received them."""
    return {"api_version": "1.0", "event": {"id": "evt-transfer", "type": "TRANSFER", "transferred_from": leaving, "transferred_to": receiving, "event_timestamp_ms": int(DateHelper.now().timestamp() * 1000), "store": "APP_STORE", "environment": "PRODUCTION"}}


async def test_a_transfer_takes_access_from_the_account_it_left_and_hands_it_to_the_one_it_reached(client, db, tenant, member, monkeypatch):
    """The notice is sent only for the account receiving the purchases, so the one losing them is asked about here or keeps what it no longer has."""
    from enums.user_role import UserRole
    from enums.user_status import UserStatus
    from services.user_service import user_service

    integration, plan = await wire(db, tenant, member)
    heir = await user_service.create(db, {"username": "heir", "email": "heir@acme.com", "password": "s3cret-password", "role": UserRole.NORMAL, "status": UserStatus.ACTIVE, "tenant_id": tenant.id})

    await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member))

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", holding_per_account({heir.token: {"mensal": holds(store_transaction_id="txn-1")}}))
    answer = await client.post(f"/api/webhooks/{integration.webhook_key}", json=transfer([member.token], [heir.token]))

    receipt = await db.scalar(select(Subscription).execution_options(populate_existing=True))

    assert answer.json()["status"] == "completed"
    assert (receipt.user_id, receipt.status) == (heir.id, SubscriptionStatus.ACTIVE), "the receipt is the same row, passed to the account that holds it now"


async def test_a_transfer_to_an_account_nobody_here_has_still_asks_about_the_one_it_left(client, db, tenant, member, monkeypatch):
    """An anonymous id of the app is an account this side never heard of, and the one that lost the purchases is still ours."""
    integration, plan = await wire(db, tenant, member)

    await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member))

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", holding_per_account({}))
    answer = await client.post(f"/api/webhooks/{integration.webhook_key}", json=transfer([member.token, None], ["$RCAnonymousID:nobody"]))

    left = await db.scalar(select(Subscription).where(Subscription.user_id == member.id).execution_options(populate_existing=True))

    assert answer.json()["status"] == "ignored"
    assert left.status == SubscriptionStatus.EXPIRED


@pytest.mark.parametrize("depth", [40, 100_000])
async def test_a_body_nested_past_what_a_column_holds_is_kept_as_text_and_never_breaks_the_call(client, db, tenant, member, depth):
    """A deep body is not an event anybody sends, and one deep enough stops the parser itself, so both are written down as what arrived."""
    integration, _ = await wire(db, tenant, member)
    body = '{"event":' * depth + "1" + "}" * depth

    response = await client.post(f"/api/webhooks/{integration.webhook_key}", content=body, headers={"content-type": "application/json"})
    record = await db.scalar(select(WebhookEvent))

    assert response.json()["status"] == WebhookEventStatus.IGNORED
    assert record.payload == {"body": body}


async def test_an_event_id_longer_than_the_column_is_named_by_what_arrived(client, db, tenant, member):
    """An unsigned notice may carry any id, and one the column cannot hold would fail the notice on every delivery."""
    integration, _ = await wire(db, tenant, member)

    answer = await client.post(f"/api/webhooks/{integration.webhook_key}", json=event("INITIAL_PURCHASE", member, id="x" * 300))
    record = await db.scalar(select(WebhookEvent))

    assert answer.json()["status"] == WebhookEventStatus.COMPLETED
    assert record.external_event_id == record.payload_hash


async def test_an_event_written_down_and_never_taken_is_picked_up_by_the_retry(db, tenant, member):
    """A process that dies between writing the event and taking it leaves the row received, which nothing retried and nothing ever trimmed."""
    from datetime import timedelta

    from services import webhook_service as module
    from services.delivery_service import ABANDONED_AFTER

    integration, _ = await wire(db, tenant, member)
    await save(db, WebhookEvent(tenant_id=tenant.id, integration_id=integration.id, external_event_id="evt-left", payload_hash="h", payload=event("INITIAL_PURCHASE", member), status=WebhookEventStatus.RECEIVED, updated_at=DateHelper.now() - ABANDONED_AFTER - timedelta(minutes=1), meta={}))

    done = await module.webhook_service.retry_failed(db)
    record = await db.scalar(select(WebhookEvent).where(WebhookEvent.external_event_id == "evt-left").execution_options(populate_existing=True))

    assert len(done) == 1
    assert record.status == WebhookEventStatus.COMPLETED
