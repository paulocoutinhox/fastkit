from decimal import Decimal
from typing import Self

from helpers.storage.storage_helper import storage
from schemas.base_schema import BaseSchema


class CatalogEntrySchema(BaseSchema):
    """What every reader of a tenant is answered the same, with the image resolved into an address instead of a storage key."""

    id: int
    uuid: str
    name: str
    slug: str
    description: str | None
    image_url: str | None
    currency: str
    price: Decimal
    credits: int
    credits_currency: str | None
    featured: bool

    @classmethod
    def of(cls, product) -> Self:
        """A product card is what the site and an application are answered the same, so it is assembled once instead of once per surface."""
        return cls(
            id=product.id,
            uuid=product.uuid,
            name=product.name,
            slug=product.slug,
            description=product.description,
            image_url=storage.url(product.image) if product.image else None,
            currency=product.currency,
            price=product.price,
            credits=product.credits,
            credits_currency=product.credits_currency.name if product.credits_currency else None,
            featured=product.featured,
        )
