"""Class management, personal training bookings and group class registration."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import and_, func, or_, select, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.services import trainer_service
from app.services.billing_service import to_money
from app.services.errors import ValidationError, explain_db_error
from models import ClassRegistration, GroupClass, Member, PTSession, Room, Trainer

CLASS_FIELDS = {"name", "trainer_id", "room_id", "start_time", "end_time", "capacity", "fee"}
CLASS_DETAILS = (
    joinedload(GroupClass.trainer),
    joinedload(GroupClass.room),
    selectinload(GroupClass.registrations),
)


def list_trainers(session: Session) -> list[Trainer]:
    return list(session.scalars(select(Trainer).order_by(Trainer.last_name, Trainer.first_name)))


def list_rooms(session: Session) -> list[Room]:
    return list(session.scalars(select(Room).order_by(Room.name)))


def _class_list(session: Session, statement) -> list[GroupClass]:
    return list(
        session.scalars(
            statement.options(*CLASS_DETAILS)
            .order_by(GroupClass.start_time, GroupClass.class_id)
            .execution_options(populate_existing=True)
        )
    )


def list_classes(session: Session) -> list[GroupClass]:
    """Classes across all dates and statuses for the admin schedule."""
    return _class_list(session, select(GroupClass))


def list_member_sessions(session: Session, member_id: int) -> list[PTSession]:
    """Return the member's bookings, including their history."""
    return list(
        session.scalars(
            select(PTSession)
            .options(joinedload(PTSession.trainer), joinedload(PTSession.room))
            .where(PTSession.member_id == member_id)
            .order_by(PTSession.start_time, PTSession.session_id)
        )
    )


def list_member_classes(session: Session, member_id: int) -> list[GroupClass]:
    return _class_list(
        session,
        select(GroupClass)
        .join(ClassRegistration)
        .where(ClassRegistration.member_id == member_id),
    )


def _validate_time_range(start_time: datetime, end_time: datetime) -> None:
    for value in (start_time, end_time):
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValidationError("Start and end times must include a time zone.")
    start_utc = start_time.astimezone(timezone.utc)
    if end_time.astimezone(timezone.utc) <= start_utc:
        raise ValidationError("End time must be after start time.")
    if start_utc <= datetime.now(timezone.utc):
        raise ValidationError("Start time must be in the future.")


def _lock_trainer_and_room(
    session: Session,
    trainer_id: int,
    room_id: int,
    *,
    previous: Optional[GroupClass | PTSession] = None,
) -> Room:
    # Lock existing bookings first, then trainers, rooms and members. Keep
    # resource locks sorted so moving a booking between resources is safe.
    trainer_ids = {trainer_id}
    room_ids = {room_id}
    if previous is not None:
        trainer_ids.add(previous.trainer_id)
        room_ids.add(previous.room_id)
    locked_trainers = session.scalars(
        select(Trainer.trainer_id)
        .where(Trainer.trainer_id.in_(trainer_ids))
        .order_by(Trainer.trainer_id)
        .with_for_update(key_share=True)
    ).all()
    if trainer_id not in locked_trainers:
        raise ValidationError("That trainer does not exist.")

    rooms = session.scalars(
        select(Room)
        .where(Room.room_id.in_(room_ids))
        .order_by(Room.room_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).all()
    for room in rooms:
        if room.room_id == room_id:
            return room
    raise ValidationError("That room does not exist.")


def _lock_members(session: Session, member_ids: list[int]) -> None:
    if not member_ids:
        return
    locked = session.scalars(
        select(Member.member_id)
        .where(Member.member_id.in_(member_ids))
        .order_by(Member.member_id)
        .with_for_update(key_share=True)
    ).all()
    if len(locked) != len(member_ids):
        raise ValidationError("That member does not exist.")


def _overlaps(booking, start_time: datetime, end_time: datetime):
    # Half-open intervals allow one activity to begin at another one's end.
    return and_(
        booking.status != "cancelled",
        booking.start_time < end_time,
        booking.end_time > start_time,
    )


def _check_trainer_room_conflicts(
    session: Session,
    trainer_id: int,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
    *,
    class_id: Optional[int] = None,
    session_id: Optional[int] = None,
) -> None:
    classes = select(GroupClass.trainer_id, GroupClass.room_id).where(
        _overlaps(GroupClass, start_time, end_time),
        or_(GroupClass.trainer_id == trainer_id, GroupClass.room_id == room_id),
    )
    if class_id is not None:
        classes = classes.where(GroupClass.class_id != class_id)

    pt_sessions = select(PTSession.trainer_id, PTSession.room_id).where(
        _overlaps(PTSession, start_time, end_time),
        or_(PTSession.trainer_id == trainer_id, PTSession.room_id == room_id),
    )
    if session_id is not None:
        pt_sessions = pt_sessions.where(PTSession.session_id != session_id)

    for busy_trainer, busy_room in session.execute(union_all(classes, pt_sessions)):
        if busy_room == room_id:
            raise ValidationError("That room is already booked at that time.")
        if busy_trainer == trainer_id:
            raise ValidationError("That trainer is already booked at that time.")


def _check_member_conflicts(
    session: Session,
    member_ids: list[int],
    start_time: datetime,
    end_time: datetime,
    *,
    class_id: Optional[int] = None,
    session_id: Optional[int] = None,
) -> None:
    if not member_ids:
        return
    pt_sessions = select(PTSession.session_id).where(
        PTSession.member_id.in_(member_ids), _overlaps(PTSession, start_time, end_time)
    )
    if session_id is not None:
        pt_sessions = pt_sessions.where(PTSession.session_id != session_id)
    classes = (
        select(GroupClass.class_id)
        .join(ClassRegistration)
        .where(
            ClassRegistration.member_id.in_(member_ids),
            _overlaps(GroupClass, start_time, end_time),
        )
    )
    if class_id is not None:
        classes = classes.where(GroupClass.class_id != class_id)

    if session.scalar(pt_sessions.limit(1)) is not None:
        raise ValidationError("A member already has a PT session at that time.")
    if session.scalar(classes.limit(1)) is not None:
        raise ValidationError("A member is already registered for another class at that time.")


def _upcoming(booking, label: str) -> None:
    if booking.status != "scheduled":
        raise ValidationError(f"{label} is {booking.status}.")
    if booking.start_time <= datetime.now(timezone.utc):
        raise ValidationError(f"{label} has already started.")


def _check_trainer_availability(
    session: Session, trainer_id: int, start_time: datetime, end_time: datetime
) -> None:
    if not trainer_service.is_available(session, trainer_id, start_time, end_time):
        raise ValidationError("That time is outside the trainer's availability.")


def _get_class_for_update(session: Session, class_id: int) -> GroupClass:
    group_class = session.get(
        GroupClass, class_id, with_for_update={"key_share": True}, populate_existing=True
    )
    if group_class is None:
        raise ValidationError(f"Class #{class_id} does not exist.")
    _upcoming(group_class, f"Class #{class_id}")
    return group_class


def _get_owned_session_for_update(session: Session, member_id: int, session_id: int) -> PTSession:
    pt = session.scalar(
        select(PTSession)
        .where(PTSession.session_id == session_id, PTSession.member_id == member_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if pt is None:
        raise ValidationError(f"PT session #{session_id} was not found.")
    _upcoming(pt, f"PT session #{session_id}")
    return pt


def _class_values(
    session: Session,
    *,
    name: str,
    trainer_id: int,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
    capacity: int,
    fee: Decimal,
    previous: Optional[GroupClass] = None,
) -> dict:
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 80:
        raise ValidationError("Class name must be between 1 and 80 characters.")
    if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
        raise ValidationError("Capacity must be a whole number of at least 1.")
    try:
        fee = to_money(fee, "Class fee")
    except InvalidOperation:
        raise ValidationError("Class fee must be between $0 and $9,999.99.") from None
    if not 0 <= fee <= Decimal("9999.99"):
        raise ValidationError("Class fee must be between $0 and $9,999.99.")

    room = _lock_trainer_and_room(session, trainer_id, room_id, previous=previous)
    _validate_time_range(start_time, end_time)
    if capacity > room.capacity:
        raise ValidationError(f"{room.name} holds at most {room.capacity} people.")

    time_changed = previous is not None and (
        start_time.astimezone(timezone.utc), end_time.astimezone(timezone.utc)
    ) != (previous.start_time, previous.end_time)
    if previous is None or time_changed or trainer_id != previous.trainer_id:
        _check_trainer_availability(session, trainer_id, start_time, end_time)

    class_id = previous.class_id if previous is not None else None
    _check_trainer_room_conflicts(
        session, trainer_id, room_id, start_time, end_time, class_id=class_id
    )
    if previous is not None:
        member_ids = list(
            session.scalars(
                select(ClassRegistration.member_id).where(ClassRegistration.class_id == class_id)
            )
        )
        if capacity < len(member_ids):
            raise ValidationError(f"The class already has {len(member_ids)} registrations.")
        if time_changed:
            _lock_members(session, member_ids)
            _check_member_conflicts(session, member_ids, start_time, end_time, class_id=class_id)
        _upcoming(previous, f"Class #{class_id}")

    return {
        "name": name,
        "trainer_id": trainer_id,
        "room_id": room_id,
        "start_time": start_time,
        "end_time": end_time,
        "capacity": capacity,
        "fee": fee,
    }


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
    """Schedule a class in a room with an available trainer."""
    values = _class_values(
        session,
        name=name,
        trainer_id=trainer_id,
        room_id=room_id,
        start_time=start_time,
        end_time=end_time,
        capacity=capacity,
        fee=fee,
    )
    group_class = GroupClass(**values)
    session.add(group_class)
    session.flush()
    return group_class


def update_class(session: Session, class_id: int, **changes) -> GroupClass:
    """Edit a future class while keeping its existing registrations."""
    unknown = changes.keys() - CLASS_FIELDS
    if unknown:
        raise ValidationError(f"Cannot update: {', '.join(sorted(unknown))}.")
    group_class = _get_class_for_update(session, class_id)
    values = {field: getattr(group_class, field) for field in CLASS_FIELDS}
    values.update(changes)
    for field, value in _class_values(session, previous=group_class, **values).items():
        setattr(group_class, field, value)
    session.flush()
    return group_class


def cancel_class(session: Session, class_id: int) -> GroupClass:
    """Cancel a future class and release its room, trainer and members."""
    group_class = _get_class_for_update(session, class_id)
    group_class.status = "cancelled"
    session.flush()
    return group_class


def _check_pt_booking(
    session: Session,
    member_id: int,
    trainer_id: int,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
    *,
    previous: Optional[PTSession] = None,
) -> None:
    room = _lock_trainer_and_room(session, trainer_id, room_id, previous=previous)
    _lock_members(session, [member_id])
    _validate_time_range(start_time, end_time)
    if room.capacity < 2:
        raise ValidationError(f"{room.name} cannot hold both the member and the trainer.")
    _check_trainer_availability(session, trainer_id, start_time, end_time)

    session_id = previous.session_id if previous is not None else None
    _check_trainer_room_conflicts(
        session, trainer_id, room_id, start_time, end_time, session_id=session_id
    )
    _check_member_conflicts(session, [member_id], start_time, end_time, session_id=session_id)
    if previous is not None:
        _upcoming(previous, f"PT session #{session_id}")


def book_session(
    session: Session,
    member_id: int,
    *,
    trainer_id: int,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
) -> PTSession:
    """Book a personal training session within a trainer's availability."""
    _check_pt_booking(session, member_id, trainer_id, room_id, start_time, end_time)
    pt = PTSession(
        member_id=member_id,
        trainer_id=trainer_id,
        room_id=room_id,
        start_time=start_time,
        end_time=end_time,
    )
    session.add(pt)
    session.flush()
    return pt


def reschedule_session(
    session: Session,
    member_id: int,
    session_id: int,
    *,
    start_time: datetime,
    end_time: datetime,
    room_id: Optional[int] = None,
) -> PTSession:
    pt = _get_owned_session_for_update(session, member_id, session_id)
    new_room_id = pt.room_id if room_id is None else room_id
    _check_pt_booking(
        session, member_id, pt.trainer_id, new_room_id, start_time, end_time, previous=pt
    )
    pt.start_time = start_time
    pt.end_time = end_time
    pt.room_id = new_room_id
    session.flush()
    return pt


def cancel_session(session: Session, member_id: int, session_id: int) -> PTSession:
    pt = _get_owned_session_for_update(session, member_id, session_id)
    pt.status = "cancelled"
    session.flush()
    return pt


def list_open_classes(session: Session, now: Optional[datetime] = None) -> list[GroupClass]:
    """List upcoming scheduled classes with their remaining spots."""
    now = now or datetime.now(timezone.utc)
    return _class_list(
        session,
        select(GroupClass).where(GroupClass.status == "scheduled", GroupClass.start_time > now),
    )


def register_for_class(session: Session, member_id: int, class_id: int) -> ClassRegistration:
    """Reserve a place in the class under the class and member row locks."""
    group_class = _get_class_for_update(session, class_id)
    _lock_members(session, [member_id])
    if session.get(ClassRegistration, (member_id, class_id)) is not None:
        raise ValidationError("You are already registered for that class.")
    count = session.scalar(
        select(func.count()).select_from(ClassRegistration).where(
            ClassRegistration.class_id == class_id
        )
    )
    if count >= group_class.capacity:
        raise ValidationError("That class is full.")
    _check_member_conflicts(
        session, [member_id], group_class.start_time, group_class.end_time, class_id=class_id
    )
    _upcoming(group_class, f"Class #{class_id}")

    try:
        with session.begin_nested():
            registration = ClassRegistration(member_id=member_id, group_class=group_class)
            session.add(registration)
            session.flush()
    except IntegrityError as exc:
        raise ValidationError(explain_db_error(exc)) from exc
    return registration
