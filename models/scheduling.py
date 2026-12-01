"""Scheduling entities: Trainer, TrainerAvailability, Room, GroupClass,
ClassRegistration and PTSession.

OWNER: Person B (Scheduling).

This is a first draft written with the shared foundation, because the member
dashboard, the billing screens and the seed data already read these tables.
Person B reviews it before the schema freeze and owns it afterwards.

Contract with the rest of the app (tell Person A before changing these):
  * group_class, class_registration and pt_session keep the columns
    member_id, start_time, end_time and status under those names.
  * trainer.hourly_rate and group_class.fee are read by billing.
  * trainer.email and trainer.password_hash are read by the login screen.

TODO(Person B):
  * Add the project's explicit Index for the time-range lookups your conflict
    checks run (for example on pt_session(trainer_id, start_time)).
  * Decide how overlaps are prevented: checks in scheduling_service, and/or
    PostgreSQL exclusion constraints on (trainer_id, time range) and
    (room_id, time range).
"""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    Time,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import Base

CLASS_STATUSES = ("scheduled", "cancelled")
SESSION_STATUSES = ("scheduled", "completed", "cancelled")


class Trainer(Base):
    """A certified trainer who runs personal training sessions and group classes."""

    __tablename__ = "trainer"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("hourly_rate >= 0", name="hourly_rate_non_negative"),
    )

    trainer_id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(50))
    last_name: Mapped[str] = mapped_column(String(50))
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    specialization: Mapped[Optional[str]] = mapped_column(String(80))
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2))

    availabilities: Mapped[list["TrainerAvailability"]] = relationship(
        back_populates="trainer", cascade="all, delete-orphan", passive_deletes=True
    )
    classes: Mapped[list["GroupClass"]] = relationship(back_populates="trainer")
    pt_sessions: Mapped[list["PTSession"]] = relationship(back_populates="trainer")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    def __repr__(self) -> str:
        return f"<Trainer {self.trainer_id} {self.email}>"


class TrainerAvailability(Base):
    """A window when a trainer can be booked.

    Either recurring weekly (day_of_week set, 0 = Monday ... 6 = Sunday) or a
    one-off interval (specific_date set). Exactly one of the two is filled in.
    """

    __tablename__ = "trainer_availability"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="day_of_week_valid"),
        CheckConstraint(
            "(day_of_week IS NOT NULL) <> (specific_date IS NOT NULL)",
            name="weekly_or_one_off",
        ),
    )

    availability_id: Mapped[int] = mapped_column(primary_key=True)
    trainer_id: Mapped[int] = mapped_column(
        ForeignKey("trainer.trainer_id", ondelete="CASCADE")
    )
    day_of_week: Mapped[Optional[int]] = mapped_column(SmallInteger)
    specific_date: Mapped[Optional[date]] = mapped_column(Date)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)

    trainer: Mapped["Trainer"] = relationship(back_populates="availabilities")

    def __repr__(self) -> str:
        when = self.specific_date if self.specific_date else f"dow={self.day_of_week}"
        return f"<TrainerAvailability trainer={self.trainer_id} {when} {self.start_time}-{self.end_time}>"


class Room(Base):
    """A bookable space: studio, spin room, personal training room."""

    __tablename__ = "room"
    __table_args__ = (CheckConstraint("capacity > 0", name="capacity_positive"),)

    room_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    capacity: Mapped[int] = mapped_column()

    classes: Mapped[list["GroupClass"]] = relationship(back_populates="room")
    pt_sessions: Mapped[list["PTSession"]] = relationship(back_populates="room")

    def __repr__(self) -> str:
        return f"<Room {self.name} cap={self.capacity}>"


class GroupClass(Base):
    """One scheduled occurrence of a group fitness class."""

    __tablename__ = "group_class"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint("fee >= 0", name="fee_non_negative"),
        CheckConstraint("status IN ('scheduled', 'cancelled')", name="status_valid"),
    )

    class_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    trainer_id: Mapped[int] = mapped_column(
        ForeignKey("trainer.trainer_id", ondelete="RESTRICT")
    )
    room_id: Mapped[int] = mapped_column(ForeignKey("room.room_id", ondelete="RESTRICT"))
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capacity: Mapped[int] = mapped_column()
    fee: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    status: Mapped[str] = mapped_column(
        String(10), default="scheduled", server_default="scheduled"
    )

    trainer: Mapped["Trainer"] = relationship(back_populates="classes")
    room: Mapped["Room"] = relationship(back_populates="classes")
    registrations: Mapped[list["ClassRegistration"]] = relationship(
        back_populates="group_class", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<GroupClass {self.class_id} {self.name!r} {self.start_time}>"


class ClassRegistration(Base):
    """Member registers for GroupClass: the many-to-many association, with the
    time of registration as its own attribute."""

    __tablename__ = "class_registration"

    member_id: Mapped[int] = mapped_column(
        ForeignKey("member.member_id", ondelete="CASCADE"), primary_key=True
    )
    class_id: Mapped[int] = mapped_column(
        ForeignKey("group_class.class_id", ondelete="CASCADE"), primary_key=True
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    member: Mapped["Member"] = relationship(back_populates="class_registrations")
    group_class: Mapped["GroupClass"] = relationship(back_populates="registrations")

    def __repr__(self) -> str:
        return f"<ClassRegistration member={self.member_id} class={self.class_id}>"


class PTSession(Base):
    """A one-on-one personal training session in a room."""

    __tablename__ = "pt_session"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="time_order"),
        CheckConstraint(
            "status IN ('scheduled', 'completed', 'cancelled')", name="status_valid"
        ),
    )

    session_id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(
        ForeignKey("member.member_id", ondelete="CASCADE")
    )
    trainer_id: Mapped[int] = mapped_column(
        ForeignKey("trainer.trainer_id", ondelete="RESTRICT")
    )
    room_id: Mapped[int] = mapped_column(ForeignKey("room.room_id", ondelete="RESTRICT"))
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(10), default="scheduled", server_default="scheduled"
    )

    member: Mapped["Member"] = relationship(back_populates="pt_sessions")
    trainer: Mapped["Trainer"] = relationship(back_populates="pt_sessions")
    room: Mapped["Room"] = relationship(back_populates="pt_sessions")

    def __repr__(self) -> str:
        return f"<PTSession {self.session_id} member={self.member_id} trainer={self.trainer_id} {self.start_time}>"
