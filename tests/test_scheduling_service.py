"""Availability, schedules, and booking conflicts through the public services."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest

from app.services import scheduling_service as scheduling
from app.services import trainer_service as trainers
from app.services.errors import ValidationError
from models import Room, Trainer


@pytest.fixture()
def upcoming_day():
    return date.today() + timedelta(days=7)


def at(day, hour):
    return datetime.combine(day, time(hour)).astimezone()


def allow_day(session, trainer, day, *, start=8, end=18):
    return trainers.add_availability(
        session, trainer.trainer_id, specific_date=day,
        start_time=time(start), end_time=time(end),
    )


@pytest.fixture()
def other_trainer(session):
    trainer = Trainer(
        first_name="Lena", last_name="Fischer", email="lena.trainer@example.com",
        password_hash="unused", hourly_rate=Decimal("55.00"),
    )
    session.add(trainer)
    session.flush()
    return trainer


@pytest.fixture()
def other_room(session):
    room = Room(name="Studio B", capacity=8)
    session.add(room)
    session.flush()
    return room


def create_class(session, trainer, room, day, hour, *, capacity=4):
    return scheduling.create_class(
        session, name="Yoga", trainer_id=trainer.trainer_id, room_id=room.room_id,
        start_time=at(day, hour), end_time=at(day, hour + 1),
        capacity=capacity, fee=Decimal("15.00"),
    )


def book_pt(session, member, trainer, room, day, hour):
    return scheduling.book_session(
        session, member.member_id, trainer_id=trainer.trainer_id, room_id=room.room_id,
        start_time=at(day, hour), end_time=at(day, hour + 1),
    )


def test_availability_rejects_overlapping_weekly_and_dated_slots(
    session, trainer, other_trainer, upcoming_day,
):
    recurring = trainers.add_availability(
        session, trainer.trainer_id, day_of_week=upcoming_day.weekday(),
        start_time=time(9), end_time=time(11),
    )
    with pytest.raises(ValidationError):
        allow_day(session, trainer, upcoming_day, start=10, end=12)

    adjacent = allow_day(session, trainer, upcoming_day, start=11, end=12)
    separate = allow_day(session, other_trainer, upcoming_day, start=9, end=11)
    with pytest.raises(ValidationError):
        trainers.remove_availability(session, other_trainer.trainer_id, adjacent.availability_id)

    assert set(trainers.list_availability(session, trainer.trainer_id)) == {recurring, adjacent}
    assert trainers.list_availability(session, other_trainer.trainer_id) == [separate]
    trainers.remove_availability(session, trainer.trainer_id, recurring.availability_id)
    assert trainers.list_availability(session, trainer.trainer_id) == [adjacent]


@pytest.mark.parametrize("booking", ["class", "personal training"])
def test_trainer_cannot_remove_availability_covering_an_upcoming_booking(
    session, member, trainer, room, upcoming_day, booking,
):
    available = allow_day(session, trainer, upcoming_day)
    if booking == "class":
        create_class(session, trainer, room, upcoming_day, 9)
    else:
        book_pt(session, member, trainer, room, upcoming_day, 9)

    with pytest.raises(ValidationError):
        trainers.remove_availability(session, trainer.trainer_id, available.availability_id)
    with pytest.raises(ValidationError):
        trainers.update_availability(
            session, trainer.trainer_id, available.availability_id, specific_date=upcoming_day,
            start_time=time(10), end_time=time(18),
        )
    assert trainers.list_availability(session, trainer.trainer_id) == [available]
    assert available.start_time == time(8)

    widened = trainers.update_availability(
        session, trainer.trainer_id, available.availability_id, specific_date=upcoming_day,
        start_time=time(7), end_time=time(18),
    )
    assert widened.start_time == time(7)


def test_trainer_schedule_only_shows_own_upcoming_bookings(
    session, member, trainer, other_trainer, room, other_room, upcoming_day,
    make_class, make_pt_session,
):
    allow_day(session, trainer, upcoming_day)
    allow_day(session, other_trainer, upcoming_day)
    later_class = create_class(session, trainer, room, upcoming_day, 16)
    earlier_class = create_class(session, trainer, room, upcoming_day, 9)
    personal_training = book_pt(session, member, trainer, room, upcoming_day, 10)
    create_class(session, other_trainer, other_room, upcoming_day, 9)
    cancelled_class = create_class(session, trainer, room, upcoming_day, 12)
    scheduling.cancel_class(session, cancelled_class.class_id)
    cancelled_pt = book_pt(session, member, trainer, room, upcoming_day, 13)
    scheduling.cancel_session(session, member.member_id, cancelled_pt.session_id)
    make_class(at(upcoming_day - timedelta(days=1), 9))
    make_pt_session(member, at(upcoming_day - timedelta(days=1), 10))

    assert trainers.get_schedule(session, trainer.trainer_id, at(upcoming_day, 8)) == (
        [personal_training], [earlier_class, later_class],
    )


def test_class_requires_trainer_availability_and_room_capacity(
    session, trainer, other_trainer, room, upcoming_day,
):
    with pytest.raises(ValidationError, match="availability"):
        create_class(session, trainer, room, upcoming_day, 9)
    allow_day(session, trainer, upcoming_day)
    with pytest.raises(ValidationError):
        create_class(session, trainer, room, upcoming_day, 9, capacity=room.capacity + 1)

    group_class = create_class(session, trainer, room, upcoming_day, 9)
    with pytest.raises(ValidationError):
        scheduling.update_class(session, group_class.class_id, trainer_id=other_trainer.trainer_id)
    assert group_class.trainer_id == trainer.trainer_id

    moved = scheduling.update_class(
        session, group_class.class_id, start_time=at(upcoming_day, 10),
        end_time=at(upcoming_day, 11),
    )
    assert (moved.start_time, moved.end_time) == (at(upcoming_day, 10), at(upcoming_day, 11))


def test_class_conflicts_with_an_existing_pt_room_or_trainer(
    session, member, trainer, room, other_room, other_trainer, upcoming_day,
):
    allow_day(session, trainer, upcoming_day)
    allow_day(session, other_trainer, upcoming_day)
    book_pt(session, member, trainer, room, upcoming_day, 9)
    with pytest.raises(ValidationError, match="room"):
        create_class(session, other_trainer, room, upcoming_day, 9)
    with pytest.raises(ValidationError, match="trainer"):
        create_class(session, trainer, other_room, upcoming_day, 9)

    assert create_class(session, trainer, room, upcoming_day, 10).status == "scheduled"


def test_pt_booking_conflicts_with_class_room_trainer_and_registered_member(
    session, member, make_member, trainer, room, other_room, other_trainer, upcoming_day,
):
    allow_day(session, trainer, upcoming_day)
    allow_day(session, other_trainer, upcoming_day)
    second_member = make_member("second@example.com")
    group_class = create_class(session, trainer, room, upcoming_day, 9)
    scheduling.register_for_class(session, member.member_id, group_class.class_id)

    with pytest.raises(ValidationError, match="room"):
        book_pt(session, second_member, other_trainer, room, upcoming_day, 9)
    with pytest.raises(ValidationError, match="trainer"):
        book_pt(session, second_member, trainer, other_room, upcoming_day, 9)
    with pytest.raises(ValidationError, match="already registered"):
        book_pt(session, member, other_trainer, other_room, upcoming_day, 9)

    scheduling.cancel_class(session, group_class.class_id)
    assert book_pt(session, member, trainer, room, upcoming_day, 9).status == "scheduled"


def test_member_can_only_reschedule_and_cancel_their_own_pt_session(
    session, member, make_member, trainer, room, other_room, upcoming_day,
):
    allow_day(session, trainer, upcoming_day)
    second_member = make_member("second@example.com")
    booked = book_pt(session, member, trainer, room, upcoming_day, 9)
    with pytest.raises(ValidationError):
        scheduling.reschedule_session(
            session, second_member.member_id, booked.session_id,
            start_time=at(upcoming_day, 10), end_time=at(upcoming_day, 11),
        )
    with pytest.raises(ValidationError):
        scheduling.cancel_session(session, second_member.member_id, booked.session_id)

    with pytest.raises(ValidationError):
        scheduling.reschedule_session(
            session, member.member_id, booked.session_id,
            start_time=at(upcoming_day, 18), end_time=at(upcoming_day, 19),
        )
    assert booked.start_time == at(upcoming_day, 9)

    moved = scheduling.reschedule_session(
        session, member.member_id, booked.session_id, room_id=other_room.room_id,
        start_time=at(upcoming_day, 10), end_time=at(upcoming_day, 11),
    )
    assert (moved.room_id, moved.start_time) == (other_room.room_id, at(upcoming_day, 10))
    assert scheduling.cancel_session(session, member.member_id, booked.session_id).status == "cancelled"
    assert book_pt(session, second_member, trainer, other_room, upcoming_day, 10).status == "scheduled"


def test_registration_enforces_capacity_and_duplicate_and_lists_available_places(
    session, member, make_member, trainer, room, upcoming_day,
):
    allow_day(session, trainer, upcoming_day)
    second_member = make_member("second@example.com")
    group_class = create_class(session, trainer, room, upcoming_day, 9, capacity=1)
    assert scheduling.list_open_classes(session) == [group_class]
    assert group_class.spots_left == 1

    registered = scheduling.register_for_class(session, member.member_id, group_class.class_id)
    assert (registered.member_id, registered.class_id) == (member.member_id, group_class.class_id)
    with pytest.raises(ValidationError, match="already registered"):
        scheduling.register_for_class(session, member.member_id, group_class.class_id)
    with pytest.raises(ValidationError, match="full"):
        scheduling.register_for_class(session, second_member.member_id, group_class.class_id)
    assert scheduling.list_open_classes(session)[0].spots_left == 0


def test_class_reschedule_preserves_registered_members_existing_bookings(
    session, member, make_member, trainer, room, other_trainer, other_room, upcoming_day,
):
    allow_day(session, trainer, upcoming_day)
    allow_day(session, other_trainer, upcoming_day)
    second_member = make_member("second@example.com")
    group_class = create_class(session, trainer, room, upcoming_day, 9)
    other_class = create_class(session, trainer, room, upcoming_day, 10)
    book_pt(session, member, other_trainer, other_room, upcoming_day, 10)
    with pytest.raises(ValidationError):
        scheduling.register_for_class(session, member.member_id, other_class.class_id)
    scheduling.register_for_class(session, member.member_id, group_class.class_id)
    scheduling.register_for_class(session, second_member.member_id, group_class.class_id)
    scheduling.cancel_class(session, other_class.class_id)

    with pytest.raises(ValidationError):
        scheduling.update_class(session, group_class.class_id, capacity=1)
    with pytest.raises(ValidationError):
        scheduling.update_class(
            session, group_class.class_id, start_time=at(upcoming_day, 10),
            end_time=at(upcoming_day, 11),
        )
    assert (group_class.capacity, group_class.start_time) == (4, at(upcoming_day, 9))
