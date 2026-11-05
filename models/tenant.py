from sqlalchemy import JSON, Boolean, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from helpers.database.database_base import Base
from helpers.database.search_helper import SearchHelper
from models.identified_mixin import IdentifiedMixin
from models.timestamp_mixin import TimestampMixin


class Tenant(Base, IdentifiedMixin, TimestampMixin):
    __tablename__ = "tenant"
    __table_args__ = (UniqueConstraint("code", name="tenant_code"), UniqueConstraint("domain", name="tenant_domain"), Index("tenant_order", "name"), SearchHelper.search_index("tenant_search", "name"))

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False)
    # Where the contact form of the brand writes, which a brand always has so no message of a reader is sent anywhere it did not choose.
    email_contact: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    meta: Mapped[dict] = mapped_column("metadata", JSON, default=dict, nullable=False)
