"""Scheduling operations (Person B) - NOT IMPLEMENTED YET.

    8.  Class Management          create_class, update_class, cancel_class   (admin)
    9.  PT Session Scheduling     book_session, reschedule_session, cancel_session  (member)
    10. Group Class Registration  register_for_class, list_open_classes      (member)

Same conventions as trainer_service.py. Times are timezone-aware datetimes
(app.cli.ui.ask_datetime returns them that way).

Contract with billing: every GroupClass needs a `fee`, and PT sessions are
priced from trainer.hourly_rate.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from models import ClassRegistration, GroupClass, PTSession


# --- Operation 8: Class Management (admin) ---------------------------------


def create_class(
    session: Session,
    *,
    name: str,
    trainer_id: int,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
    capacity: int,
    fee: Decimal,
) -> GroupClass:
    """Must reject: room already booked in that time range (by a class or a PT
    session), trainer already booked, capacity above the room's capacity."""
    raise NotImplementedError("Operation 8 (Class Management) is Person B's task.")


def update_class(session: Session, class_id: int, **changes) -> GroupClass:
    """Change trainer, room, time or capacity, re-running the same conflict checks."""
    raise NotImplementedError("Operation 8 (Class Management) is Person B's task.")


def cancel_class(session: Session, class_id: int) -> GroupClass:
    raise NotImplementedError("Operation 8 (Class Management) is Person B's task.")


# --- Operation 9: PT Session Scheduling (member) ---------------------------


def book_session(
    session: Session,
    member_id: int,
    *,
    trainer_id: int,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
) -> PTSession:
    """Must reject: time outside the trainer's availability, trainer already
    booked, room already booked, member already booked at that time."""
    raise NotImplementedError("Operation 9 (PT Session Scheduling) is Person B's task.")


def reschedule_session(
    session: Session,
    member_id: int,
    session_id: int,
    *,
    start_time: datetime,
    end_time: datetime,
    room_id: Optional[int] = None,
) -> PTSession:
    raise NotImplementedError("Operation 9 (PT Session Scheduling) is Person B's task.")


def cancel_session(session: Session, member_id: int, session_id: int) -> PTSession:
    raise NotImplementedError("Operation 9 (PT Session Scheduling) is Person B's task.")


# --- Operation 10: Group Class Registration (member) -----------------------


def list_open_classes(session: Session, now: Optional[datetime] = None) -> list[GroupClass]:
    """Upcoming scheduled classes, with how many places are left."""
    raise NotImplementedError("Operation 10 (Group Class Registration) is Person B's task.")


def register_for_class(session: Session, member_id: int, class_id: int) -> ClassRegistration:
    """Must reject: class full, class cancelled or already started, member
    already registered, member booked elsewhere at that time."""
    raise NotImplementedError("Operation 10 (Group Class Registration) is Person B's task.")
