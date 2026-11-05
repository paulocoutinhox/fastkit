"""The name a reader is counted by, handed out signed and kept only where somebody allowed it to be kept."""

import secrets

from starlette.requests import Request
from starlette.responses import Response

from enums.consent_category import ConsentCategory
from helpers.auth.signing_helper import SigningHelper
from helpers.settings import settings
from helpers.site.consent import Consent
from helpers.site.cookie_helper import CookieHelper


class VisitorHelper:
    @staticmethod
    def minted() -> str:
        """A name this side signs and never stores, so counting a reader needs no row and no session shared between copies."""
        return SigningHelper.sign("visitor", {"visitor": secrets.token_urlsafe(16)}, settings.site.visitor_max_age)

    @staticmethod
    def named(value: str | None) -> str | None:
        """The name inside a signed value, and nothing at all where the signature does not hold."""
        payload = SigningHelper.unsign("visitor", value)

        return payload.get("visitor") if payload else None

    @staticmethod
    def remember(response: Response, value: str) -> None:
        """The cookie lives as long as the answer that allowed it, and never the year the name itself is signed for."""
        CookieHelper.remember(response, settings.site.visitor_cookie, value, settings.site.consent.max_age)

    @staticmethod
    def carried(request: Request) -> str:
        """The signed name this browser already carries, or a fresh one where it carries none that this server wrote."""
        value = request.cookies.get(settings.site.visitor_cookie)

        return value if VisitorHelper.named(value) is not None else VisitorHelper.minted()

    @staticmethod
    def forget(response: Response) -> None:
        CookieHelper.forget(response, settings.site.visitor_cookie)

    @staticmethod
    def counted(request: Request) -> str | None:
        """Who this request counts as, which is nobody at all until somebody allowed analytics to be kept."""
        if ConsentCategory.ANALYTICS not in Consent.given(request).allowed:
            return None

        return VisitorHelper.named(request.cookies.get(settings.site.visitor_cookie))
