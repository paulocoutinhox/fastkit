"""How a written message leaves this process, which is one contract with an implementation per service that carries mail."""

from config.email_settings import EmailSettings
from enums.email_provider import EmailProvider
from helpers.mail.console_mailer import ConsoleMailer
from helpers.mail.letter import Letter
from helpers.mail.mailer_contract import Mailer
from helpers.mail.smtp_mailer import SmtpMailer

PROVIDERS: dict[EmailProvider, Mailer] = {EmailProvider.SMTP: SmtpMailer(), EmailProvider.CONSOLE: ConsoleMailer()}


class MailerHelper:
    @staticmethod
    async def send(config: EmailSettings, letter: Letter) -> None:
        await PROVIDERS[config.provider].send(config, letter)
