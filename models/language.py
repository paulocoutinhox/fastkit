from sqlalchemy import Boolean, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from helpers.database.database_base import Base
from helpers.database.search_helper import SearchHelper
from models.identified_mixin import IdentifiedMixin
from models.timestamp_mixin import TimestampMixin


class Language(Base, IdentifiedMixin, TimestampMixin):
    __tablename__ = "language"
    __table_args__ = (UniqueConstraint("code_iso_639_1", name="language_code_iso_639_1"), Index("language_name", "name"), Index("language_code_iso_language", "code_iso_language"), SearchHelper.search_index("language_search", "name", "native_name"))

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    native_name: Mapped[str] = mapped_column(String(255), nullable=False)
    code_iso_639_1: Mapped[str] = mapped_column(String(8), nullable=False)
    code_iso_language: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
