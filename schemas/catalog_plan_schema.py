from decimal import Decimal
from typing import Self

from enums.interval_unit import IntervalUnit
from helpers.storage.storage_helper import storage
from schemas.base_schema import BaseSchema


class CatalogPlanSchema(BaseSchema):
    """What a client is offered, where the image is an address and never the key the admin edits."""

    id: int
    uuid: str
    code: str
    name: str
    description: str | None
    image_url: str | None
    currency: str
    price: Decimal
    billing_interval_unit: IntervalUnit | None
    billing_interval_value: int | None
    featured: bool

    @classmethod
    def of(cls, plan) -> Self:
        """A plan is the one thing the site and an application are answered the same, so it is assembled once instead of once per surface."""
        return cls(
            id=plan.id,
            uuid=plan.uuid,
            code=plan.code,
            name=plan.name,
            description=plan.description,
            image_url=storage.url(plan.image) if plan.image else None,
            currency=plan.currency,
            price=plan.price,
            billing_interval_unit=plan.billing_interval_unit,
            billing_interval_value=plan.billing_interval_value,
            featured=plan.featured,
        )
