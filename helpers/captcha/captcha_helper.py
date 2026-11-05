"""The challenge a public form carries, and the providers an environment picks one of."""

from enums.captcha_provider import CaptchaProvider as Kind
from helpers.captcha.captcha_contract import Captcha
from helpers.captcha.challenge import Challenge
from helpers.captcha.disabled_captcha import DisabledCaptcha
from helpers.captcha.image_captcha import ImageCaptcha
from helpers.captcha.recaptcha_v3 import RecaptchaV3
from helpers.settings import settings

PROVIDERS: dict[Kind, Captcha] = {Kind.DISABLED: DisabledCaptcha(), Kind.IMAGE: ImageCaptcha(), Kind.RECAPTCHA_V3: RecaptchaV3()}


class CaptchaHelper:
    @staticmethod
    def current() -> Captcha:
        return PROVIDERS[settings.captcha.provider]

    @staticmethod
    def issue() -> Challenge:
        return CaptchaHelper.current().issue()

    @staticmethod
    async def verify(answer: str | None, token: str | None, remote_ip: str | None) -> bool:
        return await CaptchaHelper.current().verify(answer, token, remote_ip)
