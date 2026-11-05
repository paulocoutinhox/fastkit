"""What both gateways read a signed notice by: the stamp, the signatures and the bytes they are compared as."""

import hmac
from datetime import datetime, timedelta, timezone

from helpers.date_helper import DateHelper

# Both gateways sign each delivery afresh, retries included, so a stamp older than this is a replay of a call that was legitimate once.
TOLERANCE = timedelta(minutes=5)


# The key that reads the gateway, and the value that proves a call came from it.
API_KEY, WEBHOOK_SECRET = "api_key", "webhook_secret"


class GatewayHelper:
    @staticmethod
    def matches(given: str, expected: str) -> bool:
        """The bytes are compared and never the text, because `compare_digest` refuses a string a caller filled with anything but ascii."""
        return hmac.compare_digest(given.encode(), expected.encode())

    @staticmethod
    def fresh(moment: str) -> bool:
        """Whether the stamp inside a signature is of now, which is what tells a delivery from a call somebody kept."""
        try:
            stamped = datetime.fromtimestamp(int(moment), tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return False

        return abs(DateHelper.now() - stamped) <= TOLERANCE

    @staticmethod
    def text(value) -> str | None:
        """A field a gateway sent, read as text, where an empty one is the same absence as a missing one."""
        return str(value) if value not in (None, "") else None

    @staticmethod
    def epoch_of(value, per_second: int) -> datetime | None:
        """A stamp nothing can read is a stamp the notice did not carry, and dropping the whole event over it loses what did arrive."""
        if not value:
            return None

        try:
            return datetime.fromtimestamp(int(value) / per_second, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return None

    @staticmethod
    def signature_parts(header: str) -> tuple[str | None, list[str]]:
        """Reads the `t=<unix>,v1=<hex>` header both gateways sign with, where v1 may repeat while a secret is being rolled, so every one of them is a candidate."""
        moment = None
        signatures = []

        for piece in header.split(","):
            if "=" not in piece:
                continue

            scheme, value = piece.split("=", 1)

            if scheme.strip() == "t":
                moment = value.strip()
            elif scheme.strip() == "v1":
                signatures.append(value.strip())

        return moment, signatures
