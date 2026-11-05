"""The payment providers selected by an integration, built from their shared contract."""

from enums.provider import Provider
from services.gateways.payment_provider import PaymentProvider
from services.gateways.revenue_cat_provider import RevenueCatProvider
from services.gateways.stripe_provider import StripeProvider

PROVIDERS: dict[Provider, PaymentProvider] = {Provider.REVENUECAT: RevenueCatProvider(), Provider.STRIPE: StripeProvider()}
