"""Read-only ORM classes mapped onto database views.

The views themselves are created by models/db_objects.py. Mapping them as
classes lets the application query them through the ORM like any entity.
They are marked with info={"is_view": True} so table creation skips them.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from models.base import Base


class MemberLatestMetric(Base):
    """VIEW member_latest_metric: the most recent reading of each metric for
    each member. Used by the member dashboard."""

    __tablename__ = "member_latest_metric"
    __table_args__ = {"info": {"is_view": True}}

    member_id: Mapped[int] = mapped_column(primary_key=True)
    metric_type_id: Mapped[int] = mapped_column(primary_key=True)
    metric_name: Mapped[str] = mapped_column(String(50))
    unit: Mapped[str] = mapped_column(String(20))
    value: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BillSummary(Base):
    """VIEW bill_summary: each bill with its total, amount paid and balance,
    computed from line items and payments so no total is ever stored twice."""

    __tablename__ = "bill_summary"
    __table_args__ = {"info": {"is_view": True}}

    bill_id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(String(15))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    due_date: Mapped[date] = mapped_column(Date)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    balance_due: Mapped[Decimal] = mapped_column(Numeric(12, 2))
