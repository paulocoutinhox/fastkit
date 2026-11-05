from enums.app_event_name import AppEventName
from enums.app_event_status import AppEventStatus
from helpers.date_helper import DateHelper
from jobs.event_job import EventJob
from models.app_event import AppEvent
from tests.factories import save


async def test_the_job_closes_what_the_apps_reported(db, tenant, member):
    event = await save(db, AppEvent(tenant_id=tenant.id, user_id=member.id, uuid="job-uuid", name=AppEventName.PRODUCT_PURCHASED, params={}, occurred_at=DateHelper.now(), status=AppEventStatus.PENDING))

    await EventJob.process_pending_events()
    await db.refresh(event)

    assert event.status == AppEventStatus.PROCESSED


async def test_the_job_closes_what_died_at_its_last_attempt_before_it_reads_the_queue(db, tenant, member):
    """Closing the stranded rows is a write over the whole table, so it belongs to the job a single node runs and never to the pass."""
    from datetime import timedelta

    from services.app_event_service import MAX_ATTEMPTS
    from services.delivery_service import ABANDONED_AFTER

    event = await save(db, AppEvent(tenant_id=tenant.id, user_id=member.id, uuid="spent", name=AppEventName.PRODUCT_PURCHASED, params={}, occurred_at=DateHelper.now(), status=AppEventStatus.PROCESSING, attempts=MAX_ATTEMPTS, updated_at=DateHelper.now() - ABANDONED_AFTER - timedelta(minutes=1)))

    await EventJob.process_pending_events()
    await db.refresh(event)

    assert event.status == AppEventStatus.FAILED
