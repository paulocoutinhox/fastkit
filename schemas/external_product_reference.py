from pydantic import computed_field

from schemas.base_schema import BaseSchema


class ExternalProductReference(BaseSchema):
    id: int
    external_id: str
    display_name: str | None

    @computed_field
    @property
    def label(self) -> str:
        """Names a product of a gateway by the name an operator gave it, next to the identifier the gateway reports."""
        return " - ".join(part for part in (self.display_name, self.external_id) if part)
