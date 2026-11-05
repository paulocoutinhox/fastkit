import logging
from datetime import timedelta
from time import monotonic

from sqlalchemy import and_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from enums.log_category import LogCategory
from enums.log_level import LogLevel
from enums.outbound_email_status import OutboundEmailStatus
from helpers.database.database_helper import DatabaseHelper
from helpers.date_helper import DateHelper
from helpers.i18n_helper import I18nHelper, current_locale
from helpers.mail import smtp_mailer
from helpers.mail.address_refused import AddressRefused
from helpers.mail.letter import Letter
from helpers.mail.mailer_helper import MailerHelper
from helpers.settings import settings
from helpers.template_helper import TemplateHelper
from models.language import Language
from models.outbound_email import OutboundEmail
from models.suppressed_address import SuppressedAddress
from models.user import User
from services.system_log_service import system_log_service
from services.tenant_service import tenant_service

# A message that keeps failing stops being retried, or it would hold a slot of every pass forever.
MAX_ATTEMPTS = 5


# How many rows one pass reads at a time, bounded so a backlog is worked through across passes instead of in one.
BATCH = 50


# A send takes seconds, so a row still claimed after this belonged to a process that is gone.
ABANDONED_AFTER = timedelta(minutes=30)


# How long the job that sends has, and the pass stops taking messages once one more whole send no longer fits inside it: a send the job cuts off is dialled and never written down.
PASS_SECONDS = 110

# What the job spends around the sends, which is the reclaim before the pass and the claim and the write around each message, and the pass keeps it out of its own budget.
AROUND_SECONDS = 5


logger = logging.getLogger(__name__)


class EmailService:
    """A message is written down first and dialled out later, so a mailer that is down delays it and never loses it."""

    async def queue(self, db: AsyncSession, tenant_id: int | None, to: str, subject: str, template: str, reply_to: str | None = None, locale: str | None = None, **context) -> OutboundEmail:
        record = OutboundEmail(tenant_id=tenant_id, to_address=to, subject=subject, template=template, locale=locale or current_locale.get(), reply_to=reply_to, context=context)

        # An address a server already refused is written down as refused rather than dialled, because nobody is there to read it.
        if await self.suppressed(db, to):
            record.status = OutboundEmailStatus.REFUSED
            record.error_code = "SuppressedAddress"

        db.add(record)
        await db.commit()

        return record

    async def suppressed(self, db: AsyncSession, address: str) -> bool:
        return await db.scalar(select(SuppressedAddress.id).where(SuppressedAddress.address == address)) is not None

    async def suppress(self, db: AsyncSession, address: str, reason: str) -> None:
        await DatabaseHelper.insert_or_read(db, SuppressedAddress(address=address, reason=reason[:255]), select(SuppressedAddress).where(SuppressedAddress.address == address))

    async def to_user(self, db: AsyncSession, tenant_id: int | None, user: User, subject_key: str, template: str, address: str | None = None, **context) -> OutboundEmail:
        """A message to an account is written in the language of that account, which is not the language of whoever set it off, and it goes to the address the account holds unless it is the one being proved."""
        locale = await self.language_of(db, user)

        return await self.queue(db, tenant_id, address or user.email, I18nHelper.translate(subject_key, locale), template, locale=locale, **context)

    async def language_of(self, db: AsyncSession, user: User) -> str:
        """What the account chose, falling back to the language of the request for an account that never chose one."""
        code = await db.scalar(select(Language.code_iso_639_1).where(Language.id == user.language_id)) if user.language_id else None

        return code if code in settings.languages else current_locale.get()

    async def process_pending(self, db: AsyncSession) -> list[OutboundEmail]:
        statement = select(OutboundEmail.id).where(OutboundEmail.status == OutboundEmailStatus.PENDING, OutboundEmail.attempts < MAX_ATTEMPTS).order_by(OutboundEmail.created_at.asc()).limit(BATCH)
        sent = []
        deadline = monotonic() + PASS_SECONDS - AROUND_SECONDS - smtp_mailer.SEND_DEADLINE

        for record_id in (await db.execute(statement)).scalars():
            if monotonic() >= deadline:
                break

            if not await self.claim(db, record_id):
                continue

            settled = await self.settle(db, record_id)

            if settled is not None:
                sent.append(settled)

        return sent

    async def settle(self, db: AsyncSession, record_id: int) -> OutboundEmail | None:
        """One message, dialled once and written down after, where nothing that happens to it takes the rest of the pass with it."""
        record = await db.get(OutboundEmail, record_id)

        # A message queued before its address was refused by another is still dialled to nobody, so the address is asked again right before it goes.
        if await self.suppressed(db, record.to_address):
            record.status = OutboundEmailStatus.REFUSED
            record.error_code = "SuppressedAddress"
            await db.commit()

            return None

        try:
            await self.deliver_record(db, record)
        except Exception as error:
            await self.write_down(db, record_id, error)

            return None

        return await self.write_down(db, record_id, None)

    async def write_down(self, db: AsyncSession, record_id: int, error: Exception | None) -> OutboundEmail | None:
        """How the message ended, written on the row that was claimed for it."""
        record = await db.get(OutboundEmail, record_id)

        try:
            if error is not None:
                await self.fail(db, record, error)
                await db.commit()

                return None

            record.status = OutboundEmailStatus.SENT
            record.sent_at = DateHelper.now()
            record.error_code = None
            record.error_message = None
            await db.commit()

            return record
        except SQLAlchemyError:
            # It was dialled and the row never said so, and what brings it back is the reclaim its claim runs out into.
            logger.exception("[email] %s was dialled and could not be written down, and the reclaim is what brings it back", record_id)
            await db.rollback()

            return None

    async def claim(self, db: AsyncSession, record_id: int) -> bool:
        """Takes a message for this caller to send, and answers whether it was the one that got it: two nodes with the same tag would otherwise dial it twice."""
        statement = update(OutboundEmail).where(OutboundEmail.id == record_id, OutboundEmail.status == OutboundEmailStatus.PENDING).values(status=OutboundEmailStatus.SENDING, attempts=OutboundEmail.attempts + 1)
        claimed = (await db.execute(statement)).rowcount == 1

        await db.commit()

        return claimed

    async def reclaim_abandoned(self, db: AsyncSession) -> int:
        """What a node that died mid-send left claimed, handed back to the queue — one write over the whole table, so only the job runs it."""
        stranded = and_(OutboundEmail.status == OutboundEmailStatus.SENDING, OutboundEmail.updated_at < DateHelper.now() - ABANDONED_AFTER)

        # A message whose attempts ran out is never read by the queue again, so handing it back would leave it waiting for good.
        await db.execute(update(OutboundEmail).where(stranded, OutboundEmail.attempts >= MAX_ATTEMPTS).values(status=OutboundEmailStatus.FAILED, error_code="abandoned", error_message="the last attempt never finished"))
        reclaimed = (await db.execute(update(OutboundEmail).where(stranded, OutboundEmail.attempts < MAX_ATTEMPTS).values(status=OutboundEmailStatus.PENDING))).rowcount

        await db.commit()

        return reclaimed

    async def fail(self, db: AsyncSession, record: OutboundEmail, error: Exception) -> None:
        """A template nobody wrote is a configuration to fix, and the server answers the request either way."""
        if isinstance(error, AddressRefused):
            record.status = OutboundEmailStatus.REFUSED
            record.error_code = type(error).__name__
            record.error_message = str(error)

            await self.suppress(db, record.to_address, str(error))
            await system_log_service.record(db, record.tenant_id, None, LogLevel.WARNING, LogCategory.ACCOUNT, f"{record.to_address} was refused for good and stops receiving", {"outbound_email_id": record.id, "error": str(error)})

            return

        record.status = OutboundEmailStatus.FAILED if record.attempts >= MAX_ATTEMPTS else OutboundEmailStatus.PENDING
        record.error_code = type(error).__name__
        record.error_message = str(error)

        await system_log_service.record(db, record.tenant_id, None, LogLevel.ERROR, LogCategory.ACCOUNT, f"email {record.template} to {record.to_address} failed: {type(error).__name__}", {"outbound_email_id": record.id, "error": str(error)})

    async def deliver_record(self, db: AsyncSession, record: OutboundEmail) -> None:
        brand = await tenant_service.brand_of(db, record.tenant_id)
        config = settings.email_for(brand.code)

        token = current_locale.set(record.locale)

        try:
            body = TemplateHelper.render(f"email/{record.template}.html", brand.code, {"brand": brand.name, "subject": record.subject, **record.context})
        finally:
            current_locale.reset(token)

        await MailerHelper.send(config, Letter(sender=brand.name, to=record.to_address, subject=record.subject, html=body, reply_to=record.reply_to))


email_service = EmailService()
