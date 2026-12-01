"""Trainer menu (Person B) - screens NOT IMPLEMENTED YET.

The menu is already reachable from the trainer login. Fill in the two
functions below; they should call app.services.trainer_service.

Pattern used by the finished screens (see app/cli/member_menu.py):

    def some_action(trainer_id):
        ui.heading("Title")
        with session_scope() as session:          # one transaction per action
            answer = ui.ask_datetime("Start")     # prompts validate and re-ask
            result = trainer_service.do_it(session, trainer_id, answer)
        ui.success("What happened.")

Raise or let through ValidationError for broken rules: ui.run_menu prints it.
"""

from app.cli import ui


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
    """Operation 6: add weekly or one-off slots, list them, remove them."""
    raise NotImplementedError("Operation 6 (Set Availability) is Person B's task.")


def view_schedule(trainer_id: int) -> None:
    """Operation 7: upcoming PT sessions and group classes for this trainer."""
    raise NotImplementedError("Operation 7 (Schedule View) is Person B's task.")
