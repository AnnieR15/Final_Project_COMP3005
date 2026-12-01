"""Scheduling screens (Person B) - NOT IMPLEMENTED YET.

These three entry points are already wired into the member and admin menus,
so Person B only needs to edit this file and app/services/scheduling_service.py.
See the pattern described at the top of app/cli/trainer_menu.py.
"""


def class_management_menu(admin_id: int) -> None:
    """Operation 8 (admin): create a class with trainer, room, time, capacity and
    fee; reschedule or cancel it. Room and trainer double-booking is rejected."""
    raise NotImplementedError("Operation 8 (Class Management) is Person B's task.")


def pt_sessions_menu(member_id: int) -> None:
    """Operation 9 (member): book, reschedule or cancel a personal training
    session, checking trainer availability and room conflicts."""
    raise NotImplementedError("Operation 9 (PT Session Scheduling) is Person B's task.")


def group_classes_menu(member_id: int) -> None:
    """Operation 10 (member): browse upcoming classes and register if there is
    a free place."""
    raise NotImplementedError("Operation 10 (Group Class Registration) is Person B's task.")
