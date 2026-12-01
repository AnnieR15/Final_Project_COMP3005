"""Member and MembershipPlan entities."""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import Base

GENDERS = ("female", "male", "other", "undisclosed")


class MembershipPlan(Base):
    """A subscription tier a member can sign up for. Billing reads the fee from here."""

    __tablename__ = "membership_plan"
    __table_args__ = (
        CheckConstraint("monthly_fee >= 0", name="monthly_fee_non_negative"),
    )

    plan_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    monthly_fee: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    description: Mapped[Optional[str]] = mapped_column(String(200))

    # One plan : many members
    members: Mapped[list["Member"]] = relationship(back_populates="plan")

    def __repr__(self) -> str:
        return f"<MembershipPlan {self.name} ${self.monthly_fee}>"


class Member(Base):
    """A club member. Owns health metrics, fitness goals, bills and bookings."""

    __tablename__ = "member"
    __table_args__ = (
        # Emails are stored lowercase, so the UNIQUE constraint is case-insensitive.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("date_of_birth < CURRENT_DATE", name="dob_in_past"),
        CheckConstraint(
            "gender IN ('female', 'male', 'other', 'undisclosed')", name="gender_valid"
        ),
    )

    member_id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(50))
    last_name: Mapped[str] = mapped_column(String(50))
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    date_of_birth: Mapped[date] = mapped_column(Date)
    gender: Mapped[str] = mapped_column(String(15), default="undisclosed")
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    plan_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("membership_plan.plan_id", ondelete="SET NULL")
    )

    # Many members : one plan. Eager (JOIN) because the plan is shown wherever
    # the member is shown.
    plan: Mapped[Optional["MembershipPlan"]] = relationship(
        back_populates="members", lazy="joined"
    )

    # One member : many of each of these. Lazy by default: loaded only on access.
    health_metrics: Mapped[list["HealthMetric"]] = relationship(
        back_populates="member",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="HealthMetric.recorded_at.desc()",
    )
    goals: Mapped[list["FitnessGoal"]] = relationship(
        back_populates="member",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="FitnessGoal.goal_id.desc()",
    )
    bills: Mapped[list["Bill"]] = relationship(back_populates="member")
    pt_sessions: Mapped[list["PTSession"]] = relationship(back_populates="member")
    class_registrations: Mapped[list["ClassRegistration"]] = relationship(
        back_populates="member", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    def __repr__(self) -> str:
        return f"<Member {self.member_id} {self.email}>"
