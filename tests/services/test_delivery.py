from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from enums.benefit_cadence import BenefitCadence
from enums.benefit_grant_status import BenefitGrantStatus
from enums.benefit_policy import BenefitPolicy
from enums.benefit_status import BenefitStatus
from enums.benefit_type import BenefitType
from enums.interval_unit import IntervalUnit
from enums.missed_cycle_policy import MissedCyclePolicy
from enums.subscription_status import SubscriptionStatus
from enums.user_entitlement_status import UserEntitlementStatus
from helpers.database.database_helper import DatabaseHelper
from helpers.date_helper import DateHelper
from models.benefit_grant import BenefitGrant
from models.credit_transaction import CreditTransaction
from models.subscription_benefit import SubscriptionBenefit
from models.user_entitlement import UserEntitlement
from models.user_product import UserProduct
from services.delivery_service import delivery_service
from tests.factories import make_benefit, make_currency, make_entitlement, make_plan, make_plan_entitlement, make_product, make_subscription


@pytest_asyncio.fixture
async def subscribed(db, tenant, member):
    plan = await make_plan(db, tenant)
    entitlement = await make_entitlement(db, tenant)

    await make_plan_entitlement(db, plan, entitlement)

    subscription = await make_subscription(db, tenant, member, plan)

    return {"plan": plan, "entitlement": entitlement, "subscription": subscription}


async def balance_of(db, user, currency) -> int:
    """What the account holds of one currency, read from the balance the ledger of that currency explains."""
    from services.user_balance_service import user_balance_service

    await db.refresh(user)
    held = await user_balance_service.list_for_user(db, user.id)

    return next((row.amount for row in held if row.currency_id == currency.id), 0)


async def test_activation_reconciles_the_entitlements(db, subscribed):
    await delivery_service.activate(db, subscribed["subscription"])

    rows = (await db.execute(select(UserEntitlement))).scalars().all()

    assert len(rows) == 1
    assert rows[0].status == UserEntitlementStatus.ACTIVE


async def test_activation_snapshots_the_benefits(db, subscribed):
    await make_benefit(db, subscribed["entitlement"], quantity=3)

    await delivery_service.activate(db, subscribed["subscription"])

    rows = (await db.execute(select(SubscriptionBenefit))).scalars().all()

    assert len(rows) == 1
    assert rows[0].quantity == 3
    assert rows[0].target == "member"


async def test_the_snapshot_survives_a_later_edit_of_the_benefit_it_was_taken_from(db, subscribed):
    benefit = await make_benefit(db, subscribed["entitlement"], quantity=3)

    await delivery_service.activate(db, subscribed["subscription"])

    benefit.quantity = 99
    await db.commit()

    await delivery_service.activate(db, subscribed["subscription"])

    rows = (await db.execute(select(SubscriptionBenefit))).scalars().all()

    assert rows[0].quantity == 3


async def test_a_benefit_taken_off_the_catalogue_stays_with_the_subscriptions_that_hold_it_and_reaches_no_new_one(db, tenant, member, subscribed):
    """Editing the catalogue never rewrites what a live subscription was promised, and a renewal is an activation like the first."""
    benefit = await make_benefit(db, subscribed["entitlement"], quantity=3)

    await delivery_service.activate(db, subscribed["subscription"])

    benefit.active = False
    await db.commit()

    await delivery_service.activate(db, subscribed["subscription"])

    later = await make_subscription(db, tenant, member, subscribed["plan"])
    await delivery_service.activate(db, later)

    rows = (await db.execute(select(SubscriptionBenefit))).scalars().all()

    assert [(row.subscription_id, row.status) for row in rows] == [(subscribed["subscription"].id, BenefitStatus.ACTIVE)]


async def test_activation_delivers_an_access_benefit(db, subscribed):
    await make_benefit(db, subscribed["entitlement"])

    grants = await delivery_service.activate(db, subscribed["subscription"])

    assert len(grants) == 1
    assert grants[0].status == BenefitGrantStatus.COMPLETED
    assert grants[0].granted_quantity == 1


async def test_activation_delivers_a_credit_benefit(db, subscribed, member, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=50)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    await db.refresh(member)

    assert grants[0].status == BenefitGrantStatus.COMPLETED
    assert await balance_of(db, member, currency) == 50


async def test_activation_delivers_a_product_benefit(db, subscribed, member, tenant):
    product = await make_product(db, tenant)

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.PRODUCT, target="handbook", quantity=1, product_id=product.id)

    grants = await delivery_service.activate(db, subscribed["subscription"])
    owned = (await db.execute(select(UserProduct))).scalars().all()

    assert grants[0].status == BenefitGrantStatus.COMPLETED
    assert [row.product_id for row in owned] == [product.id]


async def test_a_product_the_account_already_owns_is_skipped(db, subscribed, member, tenant):
    product = await make_product(db, tenant)

    db.add(UserProduct(user_id=member.id, product_id=product.id))
    await db.commit()

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.PRODUCT, target="handbook", quantity=1, product_id=product.id)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    assert grants[0].status == BenefitGrantStatus.SKIPPED
    assert grants[0].error_code == "already_held_by_user"


async def test_activation_is_idempotent(db, subscribed, member, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=50)

    await delivery_service.activate(db, subscribed["subscription"])
    await delivery_service.activate(db, subscribed["subscription"])

    await db.refresh(member)
    grants = (await db.execute(select(BenefitGrant))).scalars().all()

    assert len(grants) == 1
    assert await balance_of(db, member, currency) == 50


async def test_a_subscription_that_is_not_eligible_delivers_nothing(db, subscribed):
    await make_benefit(db, subscribed["entitlement"])

    subscribed["subscription"].status = SubscriptionStatus.EXPIRED
    await db.commit()

    assert await delivery_service.activate(db, subscribed["subscription"]) == []


async def test_a_benefit_that_does_not_grant_on_activation_only_gets_scheduled(db, subscribed):
    await make_benefit(db, subscribed["entitlement"], cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=False)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    assert grants == []

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()

    assert snapshot.next_grant_at is not None


async def test_a_due_recurring_cycle_is_delivered_and_rescheduled(db, subscribed, member, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=False)

    await delivery_service.activate(db, subscribed["subscription"])

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()
    snapshot.next_grant_at = DateHelper.now() - timedelta(minutes=1)
    await db.commit()

    grants = await delivery_service.process_due(db)

    await db.refresh(snapshot)
    await db.refresh(member)

    assert len(grants) == 1
    assert await balance_of(db, member, currency) == 10
    assert snapshot.next_grant_at > DateHelper.now()


async def test_a_cycle_that_is_not_due_yet_is_left_alone(db, subscribed, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=False)

    await delivery_service.activate(db, subscribed["subscription"])

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()
    snapshot.next_grant_at = DateHelper.now() + timedelta(days=1)
    await db.commit()

    assert await delivery_service.process_due(db) == []


async def test_a_cycle_of_a_subscription_that_stopped_being_eligible_is_left_alone(db, subscribed, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=False)

    await delivery_service.activate(db, subscribed["subscription"])

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()
    snapshot.next_grant_at = DateHelper.now() - timedelta(minutes=1)
    subscribed["subscription"].status = SubscriptionStatus.SUSPENDED
    await db.commit()

    assert await delivery_service.process_due(db) == []


@pytest.mark.parametrize("since", [{"status": BenefitStatus.PAUSED, "next_grant_at": None}, {"next_grant_at": "future"}], ids=["paused", "delivered"])
async def test_a_benefit_that_changed_after_the_pass_listed_it_is_left_alone(db, subscribed, member, currency, monkeypatch, since):
    """The list is read before each row, and a webhook pausing the benefit or another pass delivering its slot lands in between."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=False)

    await delivery_service.activate(db, subscribed["subscription"])

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()
    snapshot.next_grant_at = DateHelper.now() - timedelta(minutes=1)
    await db.commit()

    changes = {name: DateHelper.now() + timedelta(days=30) if value == "future" else value for name, value in since.items()}
    read = db.get

    async def changed_meanwhile(model, identifier, **options):
        if model is SubscriptionBenefit:
            await db.execute(update(SubscriptionBenefit).where(SubscriptionBenefit.id == identifier).values(**changes))
            await db.commit()

        return await read(model, identifier, **options)

    monkeypatch.setattr(db, "get", changed_meanwhile)

    assert await delivery_service.process_due(db) == []
    assert await balance_of(db, member, currency) == 0


async def test_expiring_a_subscription_ends_its_benefits(db, subscribed):
    await make_benefit(db, subscribed["entitlement"])

    await delivery_service.activate(db, subscribed["subscription"])

    subscribed["subscription"].access_until = DateHelper.now() - timedelta(days=1)
    await db.commit()

    expired = await delivery_service.expire_subscriptions(db)

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()
    entitlement = (await db.execute(select(UserEntitlement))).scalars().one()

    assert len(expired) == 1
    assert expired[0].status == SubscriptionStatus.EXPIRED
    assert snapshot.status == BenefitStatus.ENDED
    assert snapshot.next_grant_at is None
    assert entitlement.status == UserEntitlementStatus.EXPIRED


async def test_a_subscription_still_inside_its_window_is_not_expired(db, subscribed):
    subscribed["subscription"].access_until = DateHelper.now() + timedelta(days=1)
    await db.commit()

    assert await delivery_service.expire_subscriptions(db) == []


async def test_a_failed_grant_is_recorded_and_retried(db, subscribed, member, monkeypatch, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10)

    async def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(delivery_service, "deliver_credit", broken)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    assert grants[0].status == BenefitGrantStatus.FAILED
    assert grants[0].error_code == "RuntimeError"
    assert grants[0].error_message == "provider down"

    monkeypatch.undo()

    retried = await delivery_service.retry_failed_grants(db)

    await db.refresh(member)

    assert len(retried) == 1
    assert retried[0].status == BenefitGrantStatus.COMPLETED
    assert retried[0].attempts == 2
    assert await balance_of(db, member, currency) == 10


async def test_a_grant_another_node_took_is_stepped_over(db, subscribed, member, monkeypatch, currency):
    """The grant was failed when the pass read it and taken when it got there, which is what losing the claim looks like — and a test that only drove the select would pass against a pass that never claimed."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10)

    async def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(delivery_service, "deliver_credit", broken)
    await delivery_service.activate(db, subscribed["subscription"])
    monkeypatch.undo()

    async def taken(session, grant_id):
        return False

    monkeypatch.setattr(delivery_service, "claim", taken)

    assert await delivery_service.retry_failed_grants(db) == []
    assert await balance_of(db, member, currency) == 0


async def test_a_grant_is_taken_before_it_is_worked_so_two_passes_never_work_one_twice(db, subscribed, member, monkeypatch, currency):
    """Both passes read the same grant, and only the one that took it delivers: without the claim both would, and each would burn one of the attempts the retry budget promises."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10)

    async def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(delivery_service, "deliver_credit", broken)
    await delivery_service.activate(db, subscribed["subscription"])
    monkeypatch.undo()

    grant = (await db.execute(select(BenefitGrant))).scalars().one()

    assert await delivery_service.claim(db, grant.id) is True
    assert await delivery_service.claim(db, grant.id) is False

    await db.refresh(grant)

    assert grant.attempts == 2


async def build_recurring(currency, db, subscribed, **overrides):
    """A monthly credit benefit whose schedule the test then moves into the past."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=1, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=False, **overrides)

    await delivery_service.activate(db, subscribed["subscription"])

    return (await db.execute(select(SubscriptionBenefit))).scalars().one()


async def run_from(db, snapshot, scheduled: str):
    snapshot.next_grant_at = datetime.fromisoformat(scheduled).replace(tzinfo=timezone.utc)
    await db.commit()

    grants = await delivery_service.process_due(db)
    await db.refresh(snapshot)

    return grants


@pytest.mark.parametrize("scheduled,expected", [("2026-01-31T00:00:00", "2026-02-28T00:00:00"), ("2026-03-15T00:00:00", "2026-04-15T00:00:00")])
async def test_catching_up_walks_one_interval_a_pass(db, subscribed, scheduled, expected, currency):
    """The month arithmetic is what decides the next slot, and a short month never overshoots."""
    snapshot = await build_recurring(currency, db, subscribed, missed_cycle_policy=MissedCyclePolicy.CATCH_UP)

    await run_from(db, snapshot, scheduled)

    assert snapshot.next_grant_at == datetime.fromisoformat(expected).replace(tzinfo=timezone.utc)


async def test_catching_up_delivers_the_oldest_missed_cycle_first(db, subscribed, member, currency):
    snapshot = await build_recurring(currency, db, subscribed, missed_cycle_policy=MissedCyclePolicy.CATCH_UP)

    grants = await run_from(db, snapshot, "2026-01-15T00:00:00")

    assert grants[0].scheduled_at == datetime(2026, 1, 15, tzinfo=timezone.utc)

    await db.refresh(member)

    assert await balance_of(db, member, currency) == 1


async def test_only_the_latest_missed_cycle_is_delivered(db, subscribed, member, currency):
    snapshot = await build_recurring(currency, db, subscribed, missed_cycle_policy=MissedCyclePolicy.LATEST_ONLY)

    grants = await run_from(db, snapshot, "2026-01-15T00:00:00")

    assert grants[0].scheduled_at > datetime(2026, 5, 15, tzinfo=timezone.utc)
    assert snapshot.next_grant_at > DateHelper.now()

    await db.refresh(member)

    assert await balance_of(db, member, currency) == 1, "the months it was down are not paid out one by one"


async def test_skipping_pays_nothing_for_the_months_it_was_down(db, subscribed, member, currency):
    snapshot = await build_recurring(currency, db, subscribed, missed_cycle_policy=MissedCyclePolicy.SKIP)

    grants = await run_from(db, snapshot, "2026-01-15T00:00:00")

    assert grants == []
    assert snapshot.next_grant_at > DateHelper.now()

    await db.refresh(member)

    assert await balance_of(db, member, currency) == 0


async def test_a_cycle_that_is_merely_due_is_delivered_whatever_the_policy(db, subscribed, member, currency):
    """The cron runs every five minutes, so a slot a few minutes old is the normal case and never a missed one."""
    snapshot = await build_recurring(currency, db, subscribed, missed_cycle_policy=MissedCyclePolicy.SKIP)

    grants = await run_from(db, snapshot, (DateHelper.now() - timedelta(minutes=5)).replace(tzinfo=None).isoformat())

    assert len(grants) == 1

    await db.refresh(member)

    assert await balance_of(db, member, currency) == 1


async def test_a_plan_without_entitlements_snapshots_nothing(db, tenant, member):
    plan = await make_plan(db, tenant)
    subscription = await make_subscription(db, tenant, member, plan)

    assert await delivery_service.activate(db, subscription) == []


async def test_a_benefit_granted_once_per_user_is_not_granted_again_by_a_new_subscription(db, subscribed, tenant, member, currency):
    """The person is the same one, and a subscription that comes and goes does not make them new."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, cadence=BenefitCadence.ONCE_PER_USER, grant_on_activation=True)

    await delivery_service.activate(db, subscribed["subscription"])
    await db.refresh(member)

    assert await balance_of(db, member, currency) == 5

    again = await make_subscription(db, tenant, member, subscribed["plan"])
    grants = await delivery_service.activate(db, again)

    await db.refresh(member)

    assert [grant.status for grant in grants] == [BenefitGrantStatus.SKIPPED]
    assert grants[0].error_code == "already_held_by_user"
    assert await balance_of(db, member, currency) == 5, "the second subscription pays nothing a second time"


async def test_simultaneous_subscriptions_cannot_deliver_a_once_per_user_benefit_twice(db, subscribed, tenant, member, currency, monkeypatch):
    from helpers.database.database_helper import AsyncSessionLocal
    from models.subscription import Subscription

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, cadence=BenefitCadence.ONCE_PER_USER, grant_on_activation=True)
    second = await make_subscription(db, tenant, member, subscribed["plan"])
    second_id = second.id
    check = delivery_service.already_held_by_user
    crossed = False

    async def delivered_after_the_check(session, benefit, user_benefit_key):
        nonlocal crossed

        held = await check(session, benefit, user_benefit_key)

        if not crossed:
            crossed = True

            async with AsyncSessionLocal() as concurrent:
                subscription = await concurrent.get(Subscription, second_id)
                await delivery_service.activate(concurrent, subscription)

        return held

    monkeypatch.setattr(delivery_service, "already_held_by_user", delivered_after_the_check)

    await delivery_service.activate(db, subscribed["subscription"])

    assert await balance_of(db, member, currency) == 5


async def test_a_transferred_subscription_keeps_once_per_user_grants_with_their_original_recipient(db, subscribed, tenant, member, currency):
    from services.gateways.provider_purchase import ProviderPurchase
    from services.reconciliation_service import reconciliation_service
    from services.user_service import user_service

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, cadence=BenefitCadence.ONCE_PER_USER, grant_on_activation=True)
    await delivery_service.activate(db, subscribed["subscription"])
    receiver = await user_service.create(db, {"tenant_id": tenant.id, "email": "receiver@acme.com", "password": "receiver-password"})
    purchase = ProviderPurchase(external_id="transferred-purchase", product_reference="monthly", period_ends_at=DateHelper.now() + timedelta(days=30))

    await reconciliation_service.hand_over(db, subscribed["subscription"], receiver, purchase)

    assert await balance_of(db, receiver, currency) == 5
    assert await balance_of(db, member, currency) == 5

    await delivery_service.activate(db, await make_subscription(db, tenant, member, subscribed["plan"]))

    assert await balance_of(db, member, currency) == 5


@pytest.mark.parametrize("new_cycle", [False, True])
async def test_a_once_per_user_credit_is_not_repeated_after_its_completed_write_lost_the_grant_result(db, subscribed, tenant, member, currency, monkeypatch, new_cycle):
    from services.delivery_service import MAX_ATTEMPTS

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, cadence=BenefitCadence.ONCE_PER_USER, grant_on_activation=True)
    deliver = delivery_service.deliver_credit

    async def interrupted_after_credit(session, benefit, grant):
        await deliver(session, benefit, grant)

        raise ConnectionError("The grant result was interrupted after the ledger committed.")

    with monkeypatch.context() as patched:
        patched.setattr(delivery_service, "deliver_credit", interrupted_after_credit)
        grants = await delivery_service.activate(db, subscribed["subscription"])

    await DatabaseHelper.refresh_expired(db, tenant, member, currency, subscribed["plan"])

    grant = grants[0]
    grant.attempts = MAX_ATTEMPTS
    await delivery_service.give_up(db, grant)
    await db.commit()

    if new_cycle:
        await delivery_service.release_cycle(db, subscribed["subscription"])
        await delivery_service.activate(db, subscribed["subscription"])
    else:
        await delivery_service.activate(db, await make_subscription(db, tenant, member, subscribed["plan"]))

    assert await balance_of(db, member, currency) == 5


async def test_a_recurring_benefit_is_granted_again_by_a_new_subscription(db, subscribed, tenant, member, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=True)

    await delivery_service.activate(db, subscribed["subscription"])
    await delivery_service.activate(db, await make_subscription(db, tenant, member, subscribed["plan"]))

    await db.refresh(member)

    assert await balance_of(db, member, currency) == 10


async def expired_holding(db, subscribed, tenant, member, **benefit):
    product = await make_product(db, tenant)

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.PRODUCT, target="handbook", quantity=1, grant_on_activation=True, product_id=product.id, **benefit)

    await delivery_service.activate(db, subscribed["subscription"])

    subscribed["subscription"].access_until = DateHelper.now() - timedelta(days=1)
    await db.commit()

    await delivery_service.expire_subscriptions(db)

    return (await db.execute(select(UserProduct).where(UserProduct.user_id == member.id))).scalars().one()


async def test_a_product_the_account_holds_stays_its_own_when_the_subscription_ends(db, subscribed, tenant, member):
    """What entered is the account's for good, so nothing a subscription stops paying for takes it back."""
    owned = await expired_holding(db, subscribed, tenant, member, cadence=BenefitCadence.ON_ACTIVATION)
    grant = await db.get(BenefitGrant, owned.benefit_grant_id)

    assert owned.product_id
    assert grant.status == BenefitGrantStatus.COMPLETED


async def test_a_product_a_recurring_benefit_delivered_stays_its_own_too(db, subscribed, tenant, member):
    owned = await expired_holding(db, subscribed, tenant, member, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1)

    assert owned.product_id


async def test_a_credit_the_subscription_granted_stays_in_the_wallet(db, subscribed, tenant, member, currency):
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=7, cadence=BenefitCadence.ON_ACTIVATION, grant_on_activation=True)

    await delivery_service.activate(db, subscribed["subscription"])

    subscribed["subscription"].access_until = DateHelper.now() - timedelta(days=1)
    await db.commit()

    await delivery_service.expire_subscriptions(db)
    await db.refresh(member)

    assert await balance_of(db, member, currency) == 7


async def test_what_ends_with_the_subscription_is_the_entitlement_and_not_what_it_gave(db, subscribed, tenant, member):
    """Access is what stops: the door closes, and what the account already took through it stays."""
    owned = await expired_holding(db, subscribed, tenant, member, cadence=BenefitCadence.ON_ACTIVATION)

    entitlement = (await db.execute(select(UserEntitlement).where(UserEntitlement.subscription_id == subscribed["subscription"].id))).scalars().one()

    assert entitlement.status == UserEntitlementStatus.EXPIRED
    assert owned.product_id


async def test_a_plan_carrying_every_kind_of_benefit_delivers_all_of_them_in_one_activation(db, subscribed, member, tenant, currency):
    """A plan is a bundle, so what proves it works is the bundle arriving whole and not each piece on its own."""
    product = await make_product(db, tenant)

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.ACCESS, target="premium")
    gems = await make_currency(db, code="gem", name="Gems")

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="coins", quantity=50)
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=gems.id, target="gems", quantity=10)
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.PRODUCT, target="handbook", quantity=1, product_id=product.id)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    await db.refresh(member)

    entitlement = await db.scalar(select(UserEntitlement).where(UserEntitlement.subscription_id == subscribed["subscription"].id))
    owned = (await db.execute(select(UserProduct))).scalars().all()

    assert len(grants) == 4
    assert {grant.status for grant in grants} == {BenefitGrantStatus.COMPLETED}
    assert entitlement.status == UserEntitlementStatus.ACTIVE
    assert await balance_of(db, member, currency) == 50
    assert await balance_of(db, member, gems) == 10
    assert [row.product_id for row in owned] == [product.id]


async def test_an_access_benefit_is_what_turns_the_entitlement_on(db, subscribed):
    """The grant says it was delivered, and the entitlement is what an app actually gates by."""
    entitlement = await db.scalar(select(UserEntitlement).where(UserEntitlement.subscription_id == subscribed["subscription"].id))

    assert entitlement is None

    await make_benefit(db, subscribed["entitlement"], type=BenefitType.ACCESS, target="premium")
    await delivery_service.activate(db, subscribed["subscription"])

    entitlement = await db.scalar(select(UserEntitlement).where(UserEntitlement.subscription_id == subscribed["subscription"].id))

    assert entitlement.status == UserEntitlementStatus.ACTIVE
    assert entitlement.revoked_at is None


async def test_a_credit_benefit_leaves_the_ledger_entry_that_explains_the_wallet(db, subscribed, member, currency):
    """The wallet is the running total of the ledger, so a delivery that moved one without the other would be a balance nobody can account for."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=50)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    await db.refresh(member)

    entries = (await db.execute(select(CreditTransaction).where(CreditTransaction.user_id == member.id))).scalars().all()

    assert len(entries) == 1
    assert entries[0].amount == 50
    assert entries[0].balance_after == await balance_of(db, member, currency)
    assert entries[0].currency_id == currency.id
    assert grants[0].result["balance_after"] == entries[0].balance_after


async def test_the_same_cycle_never_pays_the_wallet_twice(db, subscribed, member, currency):
    """The grant key is the idempotency of the ledger too, so a reprocessed pass leaves the balance where it was."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=50)

    await delivery_service.activate(db, subscribed["subscription"])
    await delivery_service.activate(db, subscribed["subscription"])

    await db.refresh(member)

    entries = (await db.execute(select(CreditTransaction).where(CreditTransaction.user_id == member.id))).scalars().all()

    assert await balance_of(db, member, currency) == 50
    assert len(entries) == 1


async def test_a_cycle_another_node_already_claimed_is_read_instead_of_erroring(db, subscribed, currency):
    """Two instances carrying the same cron tag fire the same job, and the grant key is what keeps one cycle to one delivery."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5)
    await delivery_service.activate(db, subscribed["subscription"])

    grant = (await db.execute(select(BenefitGrant))).scalars().one()
    twin = BenefitGrant(subscription_benefit_id=grant.subscription_benefit_id, grant_key=grant.grant_key, cycle_key=grant.cycle_key, scheduled_at=grant.scheduled_at, status=BenefitGrantStatus.PROCESSING, requested_quantity=1, attempts=1)

    settled = await delivery_service.settled(db, twin, grant.grant_key)

    assert settled.id == grant.id
    assert len((await db.execute(select(BenefitGrant))).scalars().all()) == 1


async def test_a_cycle_the_node_lost_is_not_delivered_twice(db, subscribed, monkeypatch, currency):
    """The loser of the race hands back the winner's grant and delivers nothing, or the cycle would pay out twice."""
    benefit = await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5)
    winner = BenefitGrant(status=BenefitGrantStatus.COMPLETED, requested_quantity=1, attempts=1)

    async def lost(self, db, grant, grant_key):
        winner.subscription_benefit_id = grant.subscription_benefit_id
        winner.grant_key = grant_key
        winner.cycle_key = grant.cycle_key
        winner.scheduled_at = grant.scheduled_at

        db.add(winner)
        await db.commit()

        return winner

    monkeypatch.setattr(type(delivery_service), "settled", lost)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    assert benefit.id
    assert grants == [winner]
    assert await db.scalar(select(CreditTransaction).where(CreditTransaction.user_id == subscribed["subscription"].user_id)) is None


async def test_a_subscription_that_comes_back_delivers_again(db, subscribed, currency):
    """A refund reversed, or a provider reporting active again, would otherwise return the entitlement and never the benefit."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1)

    subscription = subscribed["subscription"]
    await delivery_service.activate(db, subscription)
    await delivery_service.end_benefits(db, subscription)
    await db.commit()

    ended = (await db.execute(select(SubscriptionBenefit))).scalars().one()

    assert ended.status == BenefitStatus.ENDED

    await delivery_service.activate(db, subscription)
    await db.refresh(ended)

    assert ended.status == BenefitStatus.ACTIVE
    assert ended.next_grant_at is not None


async def test_an_entitlement_another_activation_already_wrote_is_read_instead_of_erroring(db, subscribed, monkeypatch):
    """A purchase reaches here by the webhook and by the app's refresh at the same second, and both activate the same subscription."""
    subscription = subscribed["subscription"]

    original = type(delivery_service).entitlements_of
    missed = []

    async def blind_once(self, session, target):
        if missed:
            return await original(self, session, target)

        missed.append(True)

        session.add(UserEntitlement(subscription_id=target.id, entitlement_id=subscribed["entitlement"].id, status=UserEntitlementStatus.ACTIVE, started_at=DateHelper.now()))
        await session.commit()

        return {}

    monkeypatch.setattr(type(delivery_service), "entitlements_of", blind_once)

    await delivery_service.activate(db, subscription)

    rows = (await db.execute(select(UserEntitlement).where(UserEntitlement.subscription_id == subscription.id))).scalars().all()

    assert len(rows) == 1
    assert rows[0].status == UserEntitlementStatus.ACTIVE


async def test_a_benefit_another_activation_already_snapshot_is_read_instead_of_erroring(db, subscribed, monkeypatch, currency):
    """The same two callers reach the snapshot, and one row per benefit is what a subscription keeps."""
    benefit = await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5)

    original = type(delivery_service).benefits_of
    missed = []

    async def blind_once(self, session, target):
        if missed:
            return await original(self, session, target)

        missed.append(True)

        entitlement = (await session.execute(select(UserEntitlement).where(UserEntitlement.subscription_id == target.id))).scalars().one()

        # The row the other activation writes is the one the snapshot writes, currency and all, or this drives a state the product refuses to create.
        session.add(
            SubscriptionBenefit(
                subscription_id=target.id,
                benefit_id=benefit.id,
                user_entitlement_id=entitlement.id,
                currency_id=benefit.currency_id,
                status=BenefitStatus.ACTIVE,
                benefit_type=benefit.type,
                target=benefit.target,
                quantity=benefit.quantity,
                cadence=benefit.cadence,
                anchor_at=DateHelper.now(),
                next_grant_at=DateHelper.now(),
            )
        )
        await session.commit()

        return {}

    monkeypatch.setattr(type(delivery_service), "benefits_of", blind_once)

    await delivery_service.activate(db, subscribed["subscription"])

    rows = (await db.execute(select(SubscriptionBenefit).where(SubscriptionBenefit.subscription_id == subscribed["subscription"].id))).scalars().all()

    assert len(rows) == 1


async def test_a_trial_hands_out_access_and_holds_back_what_outlives_it(db, tenant, member, currency):
    """The plan says access-only during a trial, so the door opens and nothing is given away for good."""
    plan = await make_plan(db, tenant, trial_benefit_policy=BenefitPolicy.ACCESS_ONLY)
    entitlement = await make_entitlement(db, tenant)

    await make_plan_entitlement(db, plan, entitlement)
    await make_benefit(db, entitlement, type=BenefitType.ACCESS, target="access", quantity=1)
    await make_benefit(db, entitlement, type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5)

    subscription = await make_subscription(db, tenant, member, plan, status=SubscriptionStatus.TRIALING)
    grants = await delivery_service.activate(db, subscription)

    by_reason = {grant.status: grant.error_code for grant in grants}

    assert BenefitGrantStatus.COMPLETED in by_reason
    assert by_reason[BenefitGrantStatus.SKIPPED] == "withheld_by_plan_policy"
    assert (await db.execute(select(CreditTransaction))).scalars().all() == []


async def test_a_trial_a_plan_opened_to_everything_delivers_everything(db, tenant, member, currency):
    plan = await make_plan(db, tenant, trial_benefit_policy=BenefitPolicy.ALL)
    entitlement = await make_entitlement(db, tenant)

    await make_plan_entitlement(db, plan, entitlement)
    await make_benefit(db, entitlement, type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5)

    subscription = await make_subscription(db, tenant, member, plan, status=SubscriptionStatus.TRIALING)
    grants = await delivery_service.activate(db, subscription)

    assert grants[0].status == BenefitGrantStatus.COMPLETED
    assert len((await db.execute(select(CreditTransaction))).scalars().all()) == 1


async def test_a_plan_that_promises_nothing_in_grace_delivers_nothing(db, tenant, member):
    plan = await make_plan(db, tenant, grace_benefit_policy=BenefitPolicy.NONE)
    entitlement = await make_entitlement(db, tenant)

    await make_plan_entitlement(db, plan, entitlement)
    await make_benefit(db, entitlement, type=BenefitType.ACCESS, target="access", quantity=1)

    subscription = await make_subscription(db, tenant, member, plan, status=SubscriptionStatus.GRACE_PERIOD)
    grants = await delivery_service.activate(db, subscription)

    assert grants[0].status == BenefitGrantStatus.SKIPPED
    assert grants[0].error_code == "withheld_by_plan_policy"


async def test_a_paying_subscription_is_never_narrowed_by_a_policy(db, subscribed, currency):
    """The two policies speak about a trial and a grace period, and an active subscription is neither."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5)

    grants = await delivery_service.activate(db, subscribed["subscription"])

    assert grants[0].status == BenefitGrantStatus.COMPLETED


async def test_a_benefit_taken_out_of_the_catalog_is_not_promised_to_a_new_subscription(db, subscribed, currency):
    """Turning a benefit off is how an operator stops promising it, and a snapshot that ignored that would keep paying it out."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=5, active=False)
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.ACCESS, target="access", quantity=1)

    await delivery_service.activate(db, subscribed["subscription"])

    snapshots = (await db.execute(select(SubscriptionBenefit))).scalars().all()

    assert [snapshot.benefit_type for snapshot in snapshots] == [BenefitType.ACCESS]


async def test_the_first_recurring_slot_is_paid_once_whichever_door_reaches_it(db, subscribed, member, currency):
    """The activation and the due pass both read the first slot as owed when they run together, and the grant key is what makes it one payment."""
    await make_benefit(db, subscribed["entitlement"], type=BenefitType.CREDIT, currency_id=currency.id, target="gold", quantity=10, cadence=BenefitCadence.RECURRING, interval_unit=IntervalUnit.MONTH, interval_value=1, grant_on_activation=True)

    await delivery_service.activate(db, subscribed["subscription"])

    snapshot = (await db.execute(select(SubscriptionBenefit))).scalars().one()

    # The due pass read the slot before the activation moved the schedule past it.
    await delivery_service.run_cycle(db, snapshot, delivery_service.cycle_key(snapshot.anchor_at), snapshot.anchor_at)

    assert await balance_of(db, member, currency) == 10


async def monthly_credit(db, subscribed, currency, **overrides):
    return await make_benefit(
        db, subscribed["entitlement"], **({"type": BenefitType.CREDIT, "currency_id": currency.id, "target": "gold", "quantity": 10, "cadence": BenefitCadence.RECURRING, "interval_unit": IntervalUnit.MONTH, "interval_value": 1, "grant_on_activation": True, "missed_cycle_policy": MissedCyclePolicy.CATCH_UP} | overrides)
    )


async def passes(db, count: int = 10) -> None:
    for _ in range(count):
        await delivery_service.process_due(db)


async def test_a_subscription_first_seen_long_after_it_started_is_paid_the_cycle_it_is_in_and_none_before(db, subscribed, member, currency):
    """RevenueCat answers the date of the first purchase, which may be months old, and none of those months were paid here."""
    subscribed["subscription"].started_at = DateHelper.now() - timedelta(days=200)
    await db.commit()
    await monthly_credit(db, subscribed, currency)

    await delivery_service.activate(db, subscribed["subscription"])
    await passes(db)

    assert await balance_of(db, member, currency) == 10


async def test_opening_a_new_cycle_pays_that_cycle_and_never_the_months_before_it(db, subscribed, member, currency):
    subscribed["subscription"].started_at = DateHelper.now() - timedelta(days=200)
    await db.commit()
    await monthly_credit(db, subscribed, currency)
    await delivery_service.activate(db, subscribed["subscription"])

    await delivery_service.release_cycle(db, subscribed["subscription"])
    await delivery_service.activate(db, subscribed["subscription"])
    await passes(db)

    assert await balance_of(db, member, currency) == 20


async def test_a_pause_is_not_paid_back_when_the_subscription_resumes(db, subscribed, member, currency):
    """The months a subscription spent paused were paid by nobody, so coming back owes the cycle it lands in."""
    await monthly_credit(db, subscribed, currency)
    await delivery_service.activate(db, subscribed["subscription"])

    subscribed["subscription"].status = SubscriptionStatus.SUSPENDED
    await db.commit()
    await delivery_service.activate(db, subscribed["subscription"])

    # Four months pass while it is paused.
    months = timedelta(days=4 * 31)

    for snapshot in (await db.execute(select(SubscriptionBenefit))).scalars():
        snapshot.last_grant_at -= months
        snapshot.next_grant_at = snapshot.next_grant_at and snapshot.next_grant_at - months

    await db.commit()

    subscribed["subscription"].status = SubscriptionStatus.ACTIVE
    await db.commit()
    await delivery_service.activate(db, subscribed["subscription"])
    await passes(db)

    assert await balance_of(db, member, currency) == 20


async def test_a_date_a_pass_wrote_onto_a_paused_benefit_is_not_what_it_resumes_from(db, subscribed, member, currency):
    """A due pass that loaded the benefit before the pause writes its next date after it, and a paused benefit never has a date worth keeping."""
    await monthly_credit(db, subscribed, currency)
    await delivery_service.activate(db, subscribed["subscription"])

    subscribed["subscription"].status = SubscriptionStatus.SUSPENDED
    await db.commit()
    await delivery_service.activate(db, subscribed["subscription"])

    months = timedelta(days=4 * 31)

    for snapshot in (await db.execute(select(SubscriptionBenefit))).scalars():
        snapshot.last_grant_at -= months
        snapshot.next_grant_at = snapshot.last_grant_at + timedelta(days=31)

    await db.commit()

    subscribed["subscription"].status = SubscriptionStatus.ACTIVE
    await db.commit()
    await delivery_service.activate(db, subscribed["subscription"])
    await passes(db)

    assert await balance_of(db, member, currency) == 20
