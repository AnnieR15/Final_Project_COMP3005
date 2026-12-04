"""Trainer availability and upcoming bookings."""

from datetime import date, datetime, time, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.services.errors import ValidationError
from models import GroupClass, PTSession, Trainer, TrainerAvailability


def lock_trainer(session: Session, trainer_id: int) -> Trainer:
    """Serialize bookings and availability edits for this trainer."""
    trainer = session.get(Trainer, trainer_id, with_for_update={"key_share": True})
    if trainer is None:
        raise ValidationError("Trainer not found.")
    return trainer


def _covers(slot: TrainerAvailability, start: datetime, end: datetime) -> bool:
    if start.date() != end.date():
        return False
    if slot.specific_date is not None:
        same_day = start.date() == slot.specific_date
    else:
        same_day = start.weekday() == slot.day_of_week
    return same_day and slot.start_time <= start.time() < end.time() <= slot.end_time


def is_available(session: Session, trainer_id: int, start_time: datetime, end_time: datetime) -> bool:
    """Check that one availability window contains the booking in local time."""
    start = start_time.astimezone()
    end = end_time.astimezone()
    return any(_covers(slot, start, end) for slot in list_availability(session, trainer_id))


def _validate_window(
    start_time: time,
    end_time: time,
    day_of_week: Optional[int],
    specific_date: Optional[date],
) -> None:
    if (day_of_week is None) == (specific_date is None):
        raise ValidationError("Choose either a weekday or a specific date.")
    if day_of_week is not None and (type(day_of_week) is not int or not 0 <= day_of_week <= 6):
        raise ValidationError("Choose a weekday from Monday to Sunday.")
    if specific_date is not None:
        if not isinstance(specific_date, date) or isinstance(specific_date, datetime):
            raise ValidationError("Enter a valid date for the availability window.")
        if specific_date < date.today():
            raise ValidationError("The availability date cannot be in the past.")
    if any(
        not isinstance(value, time) or value.tzinfo is not None for value in (start_time, end_time)
    ):
        raise ValidationError("Enter start and end times in local time.")
    if end_time <= start_time:
        raise ValidationError("End time must be after start time.")

def _check_overlaps(candidate: TrainerAvailability, slots: list[TrainerAvailability]) -> None:
    date_once = candidate.specific_date
    weekday = date_once.weekday() if date_once is not None else candidate.day_of_week
    today = date.today()
    for slot in slots:
        if slot.end_time <= candidate.start_time or candidate.end_time <= slot.start_time:
            continue
        if slot.specific_date is None:
            same_day = slot.day_of_week == weekday
        elif date_once is not None:
            same_day = slot.specific_date == date_once
        else:
            same_day = slot.specific_date >= today and slot.specific_date.weekday() == weekday
        if same_day:
            raise ValidationError("This window overlaps your existing availability.")


def add_availability(
    session: Session,
    trainer_id: int,
    *,
    start_time: time,
    end_time: time,
    day_of_week: Optional[int] = None,
    specific_date: Optional[date] = None,
) -> TrainerAvailability:
    """Add a weekly or one-off availability window without overlapping another."""
    _validate_window(start_time, end_time, day_of_week, specific_date)
    candidate = TrainerAvailability(
        trainer_id=trainer_id,
        day_of_week=day_of_week,
        specific_date=specific_date,
        start_time=start_time,
        end_time=end_time,
    )
    lock_trainer(session, trainer_id)
    _check_overlaps(candidate, list_availability(session, trainer_id))
    session.add(candidate)
    session.flush()
    return candidate


def list_availability(session: Session, trainer_id: int) -> list[TrainerAvailability]:
    stmt = (
        select(TrainerAvailability)
        .where(TrainerAvailability.trainer_id == trainer_id)
        .order_by(
            TrainerAvailability.specific_date.asc().nulls_first(),
            TrainerAvailability.day_of_week,
            TrainerAvailability.start_time,
            TrainerAvailability.availability_id,
        )
        .execution_options(populate_existing=True)
    )
    return list(session.scalars(stmt))


def _lock_availability(
    session: Session, trainer_id: int, availability_id: int
) -> tuple[TrainerAvailability, list[TrainerAvailability]]:
    lock_trainer(session, trainer_id)
    slots = list_availability(session, trainer_id)
    slot = next((slot for slot in slots if slot.availability_id == availability_id), None)
    if slot is None:
        raise ValidationError("Availability window not found.")
    return slot, [other for other in slots if other is not slot]


def _protect_bookings(
    session: Session, slot: TrainerAvailability, remaining_slots: list[TrainerAvailability]
) -> None:
    now = datetime.now(timezone.utc)
    pt_bookings = select(PTSession.start_time, PTSession.end_time).where(
        PTSession.trainer_id == slot.trainer_id,
        PTSession.status == "scheduled",
        PTSession.end_time > now,
    )
    class_bookings = select(GroupClass.start_time, GroupClass.end_time).where(
        GroupClass.trainer_id == slot.trainer_id,
        GroupClass.status == "scheduled",
        GroupClass.end_time > now,
    )
    for booking_start, booking_end in session.execute(pt_bookings.union_all(class_bookings)):
        start, end = booking_start.astimezone(), booking_end.astimezone()
        if not _covers(slot, start, end):
            continue
        if not any(_covers(other, start, end) for other in remaining_slots):
            raise ValidationError("A scheduled booking still needs this availability window.")


def update_availability(
    session: Session,
    trainer_id: int,
    availability_id: int,
    *,
    start_time: time,
    end_time: time,
    day_of_week: Optional[int] = None,
    specific_date: Optional[date] = None,
) -> TrainerAvailability:
    """Change an owned window while preserving the trainer's scheduled bookings."""
    _validate_window(start_time, end_time, day_of_week, specific_date)
    slot, other_slots = _lock_availability(session, trainer_id, availability_id)
    candidate = TrainerAvailability(
        trainer_id=trainer_id,
        day_of_week=day_of_week,
        specific_date=specific_date,
        start_time=start_time,
        end_time=end_time,
    )
    _check_overlaps(candidate, other_slots)
    _protect_bookings(session, slot, [*other_slots, candidate])
    slot.day_of_week = day_of_week
    slot.specific_date = specific_date
    slot.start_time = start_time
    slot.end_time = end_time
    session.flush()
    return slot


def remove_availability(session: Session, trainer_id: int, availability_id: int) -> None:
    slot, other_slots = _lock_availability(session, trainer_id, availability_id)
    _protect_bookings(session, slot, other_slots)
    session.delete(slot)
    session.flush()


def get_schedule(
    session: Session, trainer_id: int, now: Optional[datetime] = None
) -> tuple[list[PTSession], list[GroupClass]]:
    """Return the trainer's upcoming personal sessions and classes in time order."""
    now = now or datetime.now(timezone.utc)
    sessions = session.scalars(
        select(PTSession)
        .options(joinedload(PTSession.member), joinedload(PTSession.room))
        .where(
            PTSession.trainer_id == trainer_id,
            PTSession.status == "scheduled",
            PTSession.start_time >= now,
        )
        .order_by(PTSession.start_time, PTSession.session_id)
    )
    classes = session.scalars(
        select(GroupClass)
        .options(joinedload(GroupClass.room))
        .where(
            GroupClass.trainer_id == trainer_id,
            GroupClass.status == "scheduled",
            GroupClass.start_time >= now,
        )
        .order_by(GroupClass.start_time, GroupClass.class_id)
    )
    return list(sessions), list(classes)
