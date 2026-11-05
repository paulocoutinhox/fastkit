from enums.outbound_email_status import OutboundEmailStatus
from jobs.email_job import EmailJob
from services.email_service import email_service


async def test_the_job_sends_what_the_queue_holds(db, tenant):
    record = await email_service.queue(db, tenant.id, "reader@acme.com", "Olá", "password-reset", token="abc", hours=1, link="https://acme.com/account/password-reset/abc")

    await EmailJob.send_pending_emails()

    await db.refresh(record)

    assert record.status == OutboundEmailStatus.SENT


async def test_the_job_sweeps_what_a_dead_node_left_before_it_sends(db, tenant):
    """One write over the whole table belongs where a single node runs it, and that is the job and not the pass."""
    from datetime import timedelta

    from helpers.date_helper import DateHelper
    from services import email_service as email_module

    record = await email_service.queue(db, tenant.id, "reader@acme.com", "Olá", "password-reset", token="abc", hours=1, link="https://acme.com/account/password-reset/abc")
    await email_service.claim(db, record.id)

    record.updated_at = DateHelper.now() - email_module.ABANDONED_AFTER - timedelta(minutes=1)
    await db.commit()

    await EmailJob.send_pending_emails()
    await db.refresh(record)

    assert record.status == OutboundEmailStatus.SENT
