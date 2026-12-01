"""Health tracking entities: MetricType, HealthMetric and FitnessGoal."""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import Base

GOAL_STATUSES = ("active", "achieved", "abandoned")


class MetricType(Base):
    """A kind of measurement (Weight in kg, Resting Heart Rate in bpm, ...).

    Stored as data rather than as columns so new metrics need no schema change,
    and so the valid range for each metric is not hard-coded in the application.
    """

    __tablename__ = "metric_type"
    __table_args__ = (
        CheckConstraint("min_value < max_value", name="range_valid"),
    )

    metric_type_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    unit: Mapped[str] = mapped_column(String(20))
    min_value: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    max_value: Mapped[Decimal] = mapped_column(Numeric(7, 2))

    def __repr__(self) -> str:
        return f"<MetricType {self.name} ({self.unit})>"


class HealthMetric(Base):
    """One time-stamped measurement. Rows are only ever inserted, never updated,
    so the full history is kept."""

    __tablename__ = "health_metric"
    __table_args__ = (
        CheckConstraint("value > 0", name="value_positive"),
        # One reading per member, metric and instant. The index behind this
        # constraint also serves the "latest metric" view.
        UniqueConstraint(
            "member_id", "metric_type_id", "recorded_at", name="uq_health_metric_reading"
        ),
    )

    metric_id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(
        ForeignKey("member.member_id", ondelete="CASCADE")
    )
    metric_type_id: Mapped[int] = mapped_column(
        ForeignKey("metric_type.metric_type_id", ondelete="RESTRICT")
    )
    value: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    member: Mapped["Member"] = relationship(back_populates="health_metrics")
    metric_type: Mapped["MetricType"] = relationship()

    def __repr__(self) -> str:
        return f"<HealthMetric member={self.member_id} type={self.metric_type_id} value={self.value}>"


class FitnessGoal(Base):
    """A target value for one metric, e.g. Weight from 80 kg down to 72 kg."""

    __tablename__ = "fitness_goal"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'achieved', 'abandoned')", name="status_valid"
        ),
        CheckConstraint("target_value > 0", name="target_positive"),
        CheckConstraint("target_value <> start_value", name="target_differs_from_start"),
        # Partial unique index: a member may have many past goals for a metric,
        # but only one active goal per metric at a time.
        Index(
            "uq_fitness_goal_one_active_per_metric",
            "member_id",
            "metric_type_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    goal_id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(
        ForeignKey("member.member_id", ondelete="CASCADE")
    )
    metric_type_id: Mapped[int] = mapped_column(
        ForeignKey("metric_type.metric_type_id", ondelete="RESTRICT")
    )
    start_value: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    target_value: Mapped[Decimal] = mapped_column(Numeric(7, 2))
    target_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        String(10), default="active", server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    member: Mapped["Member"] = relationship(back_populates="goals")
    # Eager: a goal is always displayed with its metric name and unit.
    metric_type: Mapped["MetricType"] = relationship(lazy="joined")

    def is_reached_by(self, value: Decimal) -> bool:
        """True when `value` meets the target, whichever direction the goal goes."""
        if self.target_value < self.start_value:
            return value <= self.target_value
        return value >= self.target_value

    def progress_percent(self, current: Optional[Decimal]) -> Optional[int]:
        """How far `current` is from start to target, clamped to 0-100."""
        if current is None:
            return None
        span = self.target_value - self.start_value
        done = (current - self.start_value) / span * 100
        return int(max(Decimal(0), min(Decimal(100), done)))

    def __repr__(self) -> str:
        return f"<FitnessGoal {self.goal_id} member={self.member_id} {self.status}>"
