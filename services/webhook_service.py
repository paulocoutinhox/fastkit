import hashlib
import json
from datetime import timedelta

import httpx2
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from enums.log_category import LogCategory
from enums.log_level import LogLevel
from enums.webhook_event_status import WebhookEventStatus
from helpers.database.database_helper import DatabaseHelper
from helpers.date_helper import DateHelper
from models.external_product import ExternalProduct
from models.integration import Integration
from models.purchase import Purchase
from models.subscription import Subscription
from models.user import User
from models.webhook_event import WebhookEvent
from services.commerce_service import commerce_service
from services.delivery_service import ABANDONED_AFTER
from services.gateways.gateway_providers import PROVIDERS
from services.gateways.inbound_call import InboundCall
from services.gateways.provider_event import ProviderEvent
from services.gateways.revenue_cat_provider import SUBSCRIBER_TIMEOUT
from services.integration_service import integration_service
from services.purchase_service import purchase_service
from services.reconciliation_service import reconciliation_service
from services.system_log_service import system_log_service

# An event that keeps failing stops being retried, or it would hold a slot of every pass forever.
MAX_ATTEMPTS = 5


# How many rows one pass reads at a time, bounded so a backlog is worked through across passes instead of in one.
RETRY_BATCH = 100

# How long the retries of one pass take, because each one may ask the gateway and the cycle job that runs them is cut at its own deadline.
RETRY_WINDOW = timedelta(seconds=60)


class WebhookService:
    """An event is a trigger and never a truth: it says which account to look at, and what the provider answers is what gets written."""

    async def find_integration(self, db: AsyncSession, key: str) -> Integration | None:
        return await db.scalar(select(Integration).where(Integration.webhook_key == key, Integration.active.is_(True)))

    async def ingest(self, db: AsyncSession, integration: Integration, call: InboundCall) -> WebhookEvent:
        provider = PROVIDERS[integration.provider]

        # The secret is read here and handed over, so a gateway is a class that never reaches back into a service.
        provider.authenticate(integration, call, integration_service.read_webhook_secret(integration))

        async with httpx2.AsyncClient(timeout=SUBSCRIBER_TIMEOUT) as client:
            event = await provider.read(integration, call, client)

        if event is None:
            return await self.unread(db, integration, call)

        record = await self.record_of(db, integration, event, call)

        if record.status in (WebhookEventStatus.COMPLETED, WebhookEventStatus.IGNORED):
            return record

        # A redelivery of an event the retry pass is holding is the same row twice, and only whoever claims it reads it.
        if not await self.claim(db, record.id):
            return record

        return await self.run(db, integration, event, record)

    async def claim(self, db: AsyncSession, record_id: int) -> bool:
        """Takes an event for this reader, and answers whether it was the one that got it: a redelivery and the retry pass reach the same row."""
        # The ceiling on attempts is the pass reading its own queue, so a gateway still delivering is never refused by it.
        takeable = or_(WebhookEvent.status.in_((WebhookEventStatus.RECEIVED, WebhookEventStatus.FAILED)), and_(WebhookEvent.status == WebhookEventStatus.PROCESSING, WebhookEvent.updated_at < DateHelper.now() - ABANDONED_AFTER))
        statement = update(WebhookEvent).where(WebhookEvent.id == record_id, takeable).values(status=WebhookEventStatus.PROCESSING, attempts=WebhookEvent.attempts + 1)
        claimed = (await db.execute(statement)).rowcount == 1

        await db.commit()

        return claimed

    async def run(self, db: AsyncSession, integration: Integration, event: ProviderEvent, record: WebhookEvent) -> WebhookEvent:
        marks = (record.id, integration.tenant_id, integration.provider)

        try:
            await self.apply(db, integration, event, record)
            await db.commit()
        except Exception as error:
            await db.rollback()
            await self.fail(db, marks, error)

            raise

        return record

    async def apply(self, db: AsyncSession, integration: Integration, event: ProviderEvent, record: WebhookEvent) -> None:
        # A payment is settled before an account is asked for, because a charge names no account of ours and the purchase it moves says whose it is.
        settled = await self.settle_payment(db, integration, event)
        user = await self.user_of(db, integration, event)

        # The account a transfer took purchases from gets no notice of its own, so it is asked about here even where the receiving one is nobody of ours.
        for token in event.also_about:
            await self.reconcile_named(db, integration, token)

        await DatabaseHelper.refresh_expired(db, integration, user, settled, record)

        if user is None and settled is None:
            record.status = WebhookEventStatus.IGNORED
            record.error_code = "unresolved"
            record.error_message = f"no account of this tenant answers for {event.account_token}"

            return

        if user is not None:
            provider = PROVIDERS[integration.provider]

            if not provider.event_stated:
                await reconciliation_service.reconcile_account(db, integration, user)
            elif event.state is not None:
                # A notice is about one purchase, so what else the account holds is not closed by the silence of this one.
                await reconciliation_service.apply(db, integration, user, list(event.state), complete=False, stated_at=event.occurred_at)
                await db.commit()

            await DatabaseHelper.refresh_expired(db, record)

            record.subscription_id = await self.subscription_of(db, integration, user, event)

        record.user_id = user.id if user is not None else settled.user_id
        record.status = WebhookEventStatus.COMPLETED
        record.processed_at = DateHelper.now()

    async def settle_payment(self, db: AsyncSession, integration: Integration, event: ProviderEvent) -> Purchase | None:
        """The reference is a row of this database, so resolving it is the work of a service and never of a gateway."""
        if event.purchase_status is None:
            return None

        purchase = await self.purchase_of(db, integration, event)

        if purchase is None:
            return None

        return await commerce_service.settle_purchase(db, purchase, event.purchase_status, event.payment_id)

    async def purchase_of(self, db: AsyncSession, integration: Integration, event: ProviderEvent) -> Purchase | None:
        """A session names the reference this side minted, and a charge names only the payment stored when that session settled."""
        if event.reference:
            found = await purchase_service.find_by_reference(db, event.reference)

            # The key that named it belongs to the gateway that called, and a purchase opened through another one is not this notice to move.
            return found if found is not None and found.integration_id == integration.id else None

        if event.payment_id:
            return await purchase_service.find_by_payment(db, integration.id, event.payment_id)

        return None

    async def subscription_of(self, db: AsyncSession, integration: Integration, user: User, event: ProviderEvent) -> int | None:
        """What the money moved is read from the product the event names, so the statement of a subscription is only its own."""
        if not event.product_reference:
            return None

        statement = select(Subscription.id).join(ExternalProduct, ExternalProduct.id == Subscription.external_product_id).where(Subscription.integration_id == integration.id, Subscription.user_id == user.id, ExternalProduct.external_id == event.product_reference)

        return await db.scalar(statement)

    async def user_of(self, db: AsyncSession, integration: Integration, event: ProviderEvent) -> User | None:
        if not event.account_token:
            return None

        return await self.account_named(db, integration, event.account_token)

    async def account_named(self, db: AsyncSession, integration: Integration, token: str) -> User | None:
        return await db.scalar(select(User).where(User.token == token, User.tenant_id == integration.tenant_id))

    async def reconcile_named(self, db: AsyncSession, integration: Integration, token: str) -> None:
        user = await self.account_named(db, integration, token)

        if user is not None:
            await reconciliation_service.reconcile_account(db, integration, user)

    async def close_exhausted(self, db: AsyncSession) -> int:
        """A notice whose last attempt died with the node reading it is closed as failed, so the window of retention reaches it — one write over the table, so only the job runs it."""
        statement = update(WebhookEvent).where(WebhookEvent.status == WebhookEventStatus.PROCESSING, WebhookEvent.updated_at < DateHelper.now() - ABANDONED_AFTER, WebhookEvent.attempts >= MAX_ATTEMPTS).values(status=WebhookEventStatus.FAILED, error_code="abandoned", error_message="the last attempt never finished")
        closed = (await db.execute(statement)).rowcount

        await db.commit()

        return closed

    async def retry_failed(self, db: AsyncSession) -> list[WebhookEvent]:
        """A gateway gives up after a handful of tries, and a node that died mid-flight leaves a row nobody would ever look at again."""
        # A process that died between writing an event down and taking it leaves the row received, and one that died reading it leaves it processing.
        abandoned = and_(WebhookEvent.status.in_((WebhookEventStatus.RECEIVED, WebhookEventStatus.PROCESSING)), WebhookEvent.updated_at < DateHelper.now() - ABANDONED_AFTER)
        statement = select(WebhookEvent.id).where(or_(WebhookEvent.status == WebhookEventStatus.FAILED, abandoned), WebhookEvent.attempts < MAX_ATTEMPTS).order_by(WebhookEvent.created_at.asc()).limit(RETRY_BATCH)
        stuck = list((await db.execute(statement)).scalars())
        done = []
        deadline = DateHelper.now() + RETRY_WINDOW

        async with httpx2.AsyncClient(timeout=SUBSCRIBER_TIMEOUT) as client:
            # One row falling over again rolls the session back, so the next is read here instead of held across it.
            for record_id in stuck:
                # A row left untaken stays failed for the next pass, while one the job cuts in the middle sits processing until it is abandoned.
                if DateHelper.now() >= deadline:
                    break

                if not await self.claim(db, record_id):
                    continue

                record = await db.get(WebhookEvent, record_id)
                integration = await db.get(Integration, record.integration_id)
                call = InboundCall(method="POST", headers={"content-type": "application/json"}, body=json.dumps(record.payload).encode())
                event = await PROVIDERS[integration.provider].read(integration, call, client)

                # The mark is written now, because a row falling over further down rolls the session back and would take it with it.
                if event is None:
                    record.status = WebhookEventStatus.IGNORED
                    await db.commit()

                    continue

                try:
                    await self.run(db, integration, event, record)
                    done.append(record)
                except Exception:
                    # Run already wrote the failure on the record, and one that keeps failing must not hold the sweep behind it.
                    continue

        return done

    async def fail(self, db: AsyncSession, marks: tuple, error: Exception) -> None:
        record_id, tenant_id, provider = marks
        record = await db.get(WebhookEvent, record_id)

        record.status = WebhookEventStatus.FAILED
        record.error_code = type(error).__name__
        record.error_message = str(error)

        await system_log_service.record(db, tenant_id, record.user_id, LogLevel.ERROR, LogCategory.PURCHASE, f"webhook event {record.external_event_id} of {provider} failed", {"webhook_event_id": record.id, "error": str(error)})
        await db.commit()

    async def unread(self, db: AsyncSession, integration: Integration, call: InboundCall) -> WebhookEvent:
        """A call nobody here knows how to read is still written down, because losing what arrived is worse than not reading it."""
        digest = self.digest(call)
        record = WebhookEvent(tenant_id=integration.tenant_id, integration_id=integration.id, external_event_id=digest, payload_hash=digest, error_code="unread", status=WebhookEventStatus.IGNORED, payload=call.data() or {"body": call.text()}, meta=call.recorded())

        return await self.store(db, record)

    async def record_of(self, db: AsyncSession, integration: Integration, event: ProviderEvent, call: InboundCall) -> WebhookEvent:
        """The provider resends what it is unsure about, so the same event id is the same row and never a second reading."""
        digest = self.digest(call)
        # An id the column cannot hold is as useless for settling a redelivery as a missing one, and what arrived is the next best name.
        external_event_id = event.external_event_id if 0 < len(event.external_event_id) <= WebhookEvent.external_event_id.type.length else digest
        existing = await db.scalar(select(WebhookEvent).where(WebhookEvent.integration_id == integration.id, WebhookEvent.external_event_id == external_event_id))

        if existing is not None:
            return existing

        record = WebhookEvent(
            tenant_id=integration.tenant_id, integration_id=integration.id, external_event_id=external_event_id, payload_hash=digest, action=event.action, payload=call.data(), amount=event.amount, currency=event.currency, occurred_at=event.occurred_at, status=WebhookEventStatus.RECEIVED, meta=call.recorded()
        )

        return await self.store(db, record)

    async def store(self, db: AsyncSession, record: WebhookEvent) -> WebhookEvent:
        """Two deliveries of one event can race past the read, and the event id is what settles it."""
        settled = await DatabaseHelper.insert_or_read(db, record, select(WebhookEvent).where(WebhookEvent.integration_id == record.integration_id, WebhookEvent.external_event_id == record.external_event_id))
        await db.commit()

        return settled

    def digest(self, call: InboundCall) -> str:
        return hashlib.sha256(call.method.encode() + b"|" + json.dumps(call.query, sort_keys=True).encode() + b"|" + call.body).hexdigest()


webhook_service = WebhookService()
