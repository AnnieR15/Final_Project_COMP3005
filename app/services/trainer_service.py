"""Trainer operations (Person B) - NOT IMPLEMENTED YET.

    6. Set Availability    add_availability, remove_availability, list_availability
    7. Schedule View       get_schedule

Conventions used by the rest of the app (see member_service.py for examples):
  * Each function takes the ORM Session first and never commits.
  * Broken business rules raise app.services.errors.ValidationError with a
    message written for the end user.
  * session.flush() after a write, inside `with session.begin_nested():` when a
    database constraint might reject it.
"""

from datetime import date, datetime, time
from typing import Optional

from sqlalchemy.orm import Session

from models import GroupClass, PTSession, TrainerAvailability


def add_availability(
    session: Session,
    trainer_id: int,
    *,
    start_time: time,
    end_time: time,
    day_of_week: Optional[int] = None,
    specific_date: Optional[date] = None,
) -> TrainerAvailability:
    """Operation 6. Add a weekly slot (day_of_week 0-6) or a one-off slot
    (specific_date). Must reject: end before start, neither or both of
    day_of_week/specific_date, and any overlap with the trainer's existing slots.
    """
    raise NotImplementedError("Operation 6 (Set Availability) is Person B's task.")


def list_availability(session: Session, trainer_id: int) -> list[TrainerAvailability]:
    raise NotImplementedError("Operation 6 (Set Availability) is Person B's task.")


def remove_availability(session: Session, trainer_id: int, availability_id: int) -> None:
    raise NotImplementedError("Operation 6 (Set Availability) is Person B's task.")


def get_schedule(
    session: Session, trainer_id: int, now: Optional[datetime] = None
) -> tuple[list[PTSession], list[GroupClass]]:
    """Operation 7. The trainer's upcoming PT sessions and group classes, soonest
    first. Only this trainer's own bookings."""
    raise NotImplementedError("Operation 7 (Schedule View) is Person B's task.")
