from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from helpers.date_helper import DateHelper
from models.utc_date_time import UtcDateTime


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=DateHelper.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=DateHelper.now, onupdate=DateHelper.now, nullable=False)
