"""Admin class management and member booking screens."""

from datetime import datetime, timezone
from decimal import Decimal

from app.cli import ui
from app.cli.trainer_menu import show_availability
from app.db import session_scope
from app.services import scheduling_service as scheduling, trainer_service
from app.services.errors import ValidationError


def class_management_menu(admin_id: int) -> None:
    """Manage the class schedule from the administrator menu."""
    ui.run_menu(
        "Class management",
        [
            ("View the class schedule", _show_class_schedule),
            ("Create a class", _create_class),
            ("Update a class", _update_class),
            ("Cancel a class", _cancel_class),
        ],
    )


def pt_sessions_menu(member_id: int) -> None:
    ui.run_menu(
        "Personal training sessions",
        [
            ("View my sessions", lambda: _show_sessions(member_id)),
            ("Book a session", lambda: _book_session(member_id)),
            ("Reschedule a session", lambda: _reschedule_session(member_id)),
            ("Cancel a session", lambda: _cancel_session(member_id)),
        ],
    )


def group_classes_menu(member_id: int) -> None:
    ui.run_menu(
        "Group classes",
        [
            ("Browse upcoming classes", _show_upcoming_classes),
            ("Register for a class", lambda: _register_for_class(member_id)),
            ("View my registrations", lambda: _show_registrations(member_id)),
        ],
    )


def _pick_trainer(session, current=None):
    if current is not None:
        ui.info(f"Current trainer: {current.full_name}. Press Enter to keep them.")
    choice = ui.ask_choice(
        "Trainer",
        [
            (trainer, f"{trainer.full_name} ({ui.fmt_money(trainer.hourly_rate)}/hr)")
            for trainer in scheduling.list_trainers(session)
        ],
        optional=current is not None,
    )
    return choice if choice is not None else current


def _pick_room(session, current=None):
    if current is not None:
        ui.info(f"Current room: {current.name}. Press Enter to keep it.")
    choice = ui.ask_choice(
        "Room",
        [(room, f"{room.name} (capacity {room.capacity})") for room in scheduling.list_rooms(session)],
        optional=current is not None,
    )
    return choice if choice is not None else current


def _ask_times(current=None) -> tuple[datetime, datetime]:
    if current is not None:
        ui.info(f"Current time: {ui.fmt_range(current.start_time, current.end_time)}.")
        ui.info("Press Enter at either prompt to keep that time.")
    start_time = ui.ask_datetime("Start", optional=current is not None)
    end_time = ui.ask_datetime("End", optional=current is not None)
    if current is not None:
        start_time = start_time or current.start_time
        end_time = end_time or current.end_time
    return start_time, end_time


def _class_label(group_class) -> str:
    return (
        f"#{group_class.class_id} {group_class.name} | "
        f"{ui.fmt_range(group_class.start_time, group_class.end_time)} | {group_class.room.name}"
    )


def _class_rows(classes, *, show_status: bool = False) -> None:
    places_heading = "Booked" if show_status else "Places left"
    headers = ["ID", "Class", "When", "Trainer", "Room", places_heading, "Fee"]
    if show_status:
        headers.append("Status")
    rows = []
    for group_class in classes:
        row = [
            group_class.class_id,
            group_class.name,
            ui.fmt_range(group_class.start_time, group_class.end_time),
            group_class.trainer.full_name,
            group_class.room.name,
            f"{len(group_class.registrations)}/{group_class.capacity}" if show_status else group_class.spots_left,
            ui.fmt_money(group_class.fee),
        ]
        if show_status:
            row.append(group_class.status.title())
        rows.append(row)
    ui.table(headers, rows, empty="No classes to show.")


def _show_class_schedule() -> None:
    ui.heading("Class schedule")
    with session_scope() as session:
        _class_rows(scheduling.list_classes(session), show_status=True)


def _pick_scheduled_class(session):
    now = datetime.now(timezone.utc)
    upcoming = [
        group_class for group_class in scheduling.list_classes(session)
        if group_class.status == "scheduled" and group_class.start_time > now
    ]
    if not upcoming:
        raise ValidationError("There are no upcoming classes to manage.")
    return ui.ask_choice("Class", [(row, _class_label(row)) for row in upcoming])


def _create_class() -> None:
    ui.heading("Create a class")
    with session_scope() as session:
        name = ui.ask("Class name")
        trainer = _pick_trainer(session)
        show_availability(trainer_service.list_availability(session, trainer.trainer_id))
        room = _pick_room(session)
        start_time, end_time = _ask_times()
        group_class = scheduling.create_class(
            session,
            name=name,
            trainer_id=trainer.trainer_id,
            room_id=room.room_id,
            start_time=start_time,
            end_time=end_time,
            capacity=ui.ask_int("Capacity", minimum=1, maximum=room.capacity),
            fee=ui.ask_decimal("Fee per member", default=Decimal("0.00")),
        )
    ui.success(f"Created {group_class.name} (class #{group_class.class_id}).")


def _update_class() -> None:
    ui.heading("Update a class")
    with session_scope() as session:
        group_class = _pick_scheduled_class(session)
        name = ui.ask("Class name", default=group_class.name)
        trainer = _pick_trainer(session, current=group_class.trainer)
        show_availability(trainer_service.list_availability(session, trainer.trainer_id))
        room = _pick_room(session, current=group_class.room)
        start_time, end_time = _ask_times(current=group_class)
        details = dict(
            name=name,
            trainer_id=trainer.trainer_id,
            room_id=room.room_id,
            start_time=start_time,
            end_time=end_time,
            capacity=ui.ask_int("Capacity", default=group_class.capacity, minimum=1),
            fee=ui.ask_decimal("Fee per member", default=group_class.fee),
        )
        changes = {name: value for name, value in details.items() if value != getattr(group_class, name)}
        if not changes:
            ui.info("No changes entered.")
            return
        scheduling.update_class(session, group_class.class_id, **changes)
    ui.success(f"Updated class #{group_class.class_id}.")


def _cancel_class() -> None:
    ui.heading("Cancel a class")
    with session_scope() as session:
        group_class = _pick_scheduled_class(session)
        if not ui.confirm(f"Cancel {group_class.name} ({len(group_class.registrations)} registered)"):
            return
        scheduling.cancel_class(session, group_class.class_id)
    ui.success(f"Cancelled class #{group_class.class_id}.")


def _session_label(pt) -> str:
    return f"#{pt.session_id} | {ui.fmt_range(pt.start_time, pt.end_time)} | {pt.trainer.full_name} | {pt.room.name}"


def _show_sessions(member_id: int) -> None:
    ui.heading("My personal training sessions")
    with session_scope() as session:
        sessions = scheduling.list_member_sessions(session, member_id)
        now = datetime.now(timezone.utc)
        ui.table(
            ["ID", "When", "Trainer", "Room", "Status"],
            [
                (
                    pt.session_id,
                    ui.fmt_range(pt.start_time, pt.end_time),
                    pt.trainer.full_name,
                    pt.room.name,
                    "Past" if pt.status == "scheduled" and pt.end_time <= now else pt.status.title(),
                )
                for pt in sessions
            ],
            empty="You have no personal training sessions.",
        )


def _pick_session(session, member_id: int):
    now = datetime.now(timezone.utc)
    upcoming = [
        pt for pt in scheduling.list_member_sessions(session, member_id)
        if pt.status == "scheduled" and pt.start_time > now
    ]
    if not upcoming:
        raise ValidationError("You have no upcoming personal training sessions.")
    return ui.ask_choice("Session", [(pt, _session_label(pt)) for pt in upcoming])


def _book_session(member_id: int) -> None:
    ui.heading("Book a personal training session")
    with session_scope() as session:
        trainer = _pick_trainer(session)
        show_availability(trainer_service.list_availability(session, trainer.trainer_id))
        room = _pick_room(session)
        start_time, end_time = _ask_times()
        pt = scheduling.book_session(
            session, member_id, trainer_id=trainer.trainer_id, room_id=room.room_id,
            start_time=start_time, end_time=end_time,
        )
    ui.success(f"Booked session #{pt.session_id} for {ui.fmt_range(pt.start_time, pt.end_time)}.")


def _reschedule_session(member_id: int) -> None:
    ui.heading("Reschedule a personal training session")
    with session_scope() as session:
        pt = _pick_session(session, member_id)
        show_availability(trainer_service.list_availability(session, pt.trainer_id))
        room = _pick_room(session, current=pt.room)
        start_time, end_time = _ask_times(current=pt)
        scheduling.reschedule_session(
            session, member_id, pt.session_id, room_id=None if room is pt.room else room.room_id,
            start_time=start_time, end_time=end_time,
        )
    ui.success(f"Session #{pt.session_id} is now booked for {ui.fmt_range(pt.start_time, pt.end_time)}.")


def _cancel_session(member_id: int) -> None:
    ui.heading("Cancel a personal training session")
    with session_scope() as session:
        pt = _pick_session(session, member_id)
        if not ui.confirm(f"Cancel session #{pt.session_id}"):
            return
        scheduling.cancel_session(session, member_id, pt.session_id)
    ui.success(f"Cancelled session #{pt.session_id}.")


def _show_upcoming_classes() -> None:
    ui.heading("Upcoming group classes")
    with session_scope() as session:
        _class_rows(scheduling.list_open_classes(session))


def _register_for_class(member_id: int) -> None:
    ui.heading("Register for a group class")
    with session_scope() as session:
        classes = scheduling.list_open_classes(session)
        _class_rows(classes)
        if not classes:
            return
        class_id = ui.ask_int("Class ID", minimum=1)
        registration = scheduling.register_for_class(session, member_id, class_id)
    ui.success(f"Registered for class #{registration.class_id}.")


def _show_registrations(member_id: int) -> None:
    ui.heading("My class registrations")
    with session_scope() as session:
        _class_rows(scheduling.list_member_classes(session, member_id), show_status=True)
