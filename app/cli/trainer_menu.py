"""Trainer screens for availability and upcoming bookings."""

from datetime import datetime, time

from app.cli import ui
from app.db import session_scope
from app.services import trainer_service
from app.services.errors import ValidationError
from models import TrainerAvailability

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def trainer_menu(trainer_id: int, name: str) -> None:
    ui.run_menu(
        f"Trainer menu - {name}",
        [
            ("Set my availability", lambda: set_availability(trainer_id)),
            ("View my schedule", lambda: view_schedule(trainer_id)),
        ],
        exit_label="Log out",
    )


def set_availability(trainer_id: int) -> None:
    ui.run_menu(
        "My availability",
        [
            ("View availability", lambda: _view_availability(trainer_id)),
            ("Add availability window", lambda: _add_availability(trainer_id)),
            ("Update availability window", lambda: _update_availability(trainer_id)),
            ("Remove availability window", lambda: _remove_availability(trainer_id)),
        ],
    )


def _format_day(slot: TrainerAvailability) -> str:
    if slot.specific_date is not None:
        return slot.specific_date.isoformat()
    return f"Every {WEEKDAYS[slot.day_of_week]}"


def _view_availability(trainer_id: int) -> None:
    with session_scope() as session:
        slots = trainer_service.list_availability(session, trainer_id)
    show_availability(slots)


def show_availability(slots: list[TrainerAvailability]) -> None:
    ui.section("Availability windows (local time)")
    ui.table(
        ["ID", "Day", "Start", "End"],
        [
            (slot.availability_id, _format_day(slot), f"{slot.start_time:%H:%M}", f"{slot.end_time:%H:%M}")
            for slot in slots
        ],
        empty="No availability windows.",
    )


def _pick_availability(trainer_id: int) -> TrainerAvailability:
    with session_scope() as session:
        slots = trainer_service.list_availability(session, trainer_id)
    return ui.ask_choice(
        "Availability window",
        [(slot, f"{_format_day(slot)}, {slot.start_time:%H:%M}-{slot.end_time:%H:%M}") for slot in slots],
    )


def _parse_time(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError:
        raise ValidationError("Enter a local time as HH:MM, for example 09:30.") from None


def _ask_time(label: str, current: time | None = None) -> time:
    if current is None:
        return ui.ask(f"{label} (HH:MM)", validate=_parse_time)
    value = ui.ask(f"{label} (HH:MM, current {current:%H:%M})", optional=True, validate=_parse_time)
    return current if value is None else value


def _ask_window(current: TrainerAvailability | None = None) -> dict:
    options = [("weekly", "Weekly"), ("one-off", "One date")]
    current_kind = None
    if current is not None:
        current_kind = "weekly" if current.day_of_week is not None else "one-off"
    label = f"Window type (current {current_kind})" if current_kind else "Window type"
    kind = ui.ask_choice(label, options, optional=current is not None) or current_kind

    day_of_week = specific_date = None
    if kind == "weekly":
        current_day = current.day_of_week if current is not None else None
        label = "Weekday" if current_day is None else f"Weekday (current {WEEKDAYS[current_day]})"
        day_of_week = ui.ask_choice(label, list(enumerate(WEEKDAYS)), optional=current_day is not None)
        if day_of_week is None:
            day_of_week = current_day
    else:
        current_date = current.specific_date if current is not None else None
        specific_date = ui.ask_date("Date", default=current_date)

    return {
        "day_of_week": day_of_week,
        "specific_date": specific_date,
        "start_time": _ask_time("Start time", current.start_time if current is not None else None),
        "end_time": _ask_time("End time", current.end_time if current is not None else None),
    }


def _add_availability(trainer_id: int) -> None:
    values = _ask_window()
    with session_scope() as session:
        trainer_service.add_availability(session, trainer_id, **values)
    ui.success("Availability window added.")


def _update_availability(trainer_id: int) -> None:
    slot = _pick_availability(trainer_id)
    ui.info("Press Enter at a prompt to keep its current value.")
    values = _ask_window(slot)
    with session_scope() as session:
        trainer_service.update_availability(session, trainer_id, slot.availability_id, **values)
    ui.success("Availability window updated.")


def _remove_availability(trainer_id: int) -> None:
    slot = _pick_availability(trainer_id)
    if not ui.confirm("Remove availability window"):
        raise ui.Cancelled()
    with session_scope() as session:
        trainer_service.remove_availability(session, trainer_id, slot.availability_id)
    ui.success("Availability window removed.")


def view_schedule(trainer_id: int) -> None:
    with session_scope() as session:
        personal, classes = trainer_service.get_schedule(session, trainer_id)
    bookings = [
        (booking.start_time, booking.end_time, "PT session", booking.member.full_name, booking.room.name)
        for booking in personal
    ]
    bookings.extend(
        (booking.start_time, booking.end_time, "Group class", booking.name, booking.room.name)
        for booking in classes
    )
    bookings.sort(key=lambda booking: booking[0])
    ui.section("Upcoming schedule (local time)")
    ui.table(
        ["When", "Type", "Member or class", "Room"],
        [(ui.fmt_range(start, end), kind, name, room) for start, end, kind, name, room in bookings],
        empty="You have no upcoming bookings.",
    )
