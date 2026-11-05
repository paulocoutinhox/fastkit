from enum import StrEnum


class SubscriptionStatus(StrEnum):
    PENDING = "pending"
    TRIALING = "trialing"
    ACTIVE = "active"
    GRACE_PERIOD = "grace-period"
    SUSPENDED = "suspended"
    EXPIRED = "expired"
    REVOKED = "revoked"


# What a subscription delivers in, so a paused or pending one reaches nothing it promised.
ELIGIBLE_SUBSCRIPTION_STATUSES = frozenset({SubscriptionStatus.TRIALING, SubscriptionStatus.ACTIVE, SubscriptionStatus.GRACE_PERIOD})

# What a gateway naming its own state calls a subscription that is finished, so nothing here has to read it off the dates.
CLOSED_SUBSCRIPTION_STATUSES = frozenset({SubscriptionStatus.EXPIRED, SubscriptionStatus.REVOKED})
