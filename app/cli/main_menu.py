"""Start screen: log in as one of the three roles, or register as a member."""

from app.cli import admin_menu, member_menu, trainer_menu, ui
from app.db import session_scope
from app.services import auth_service, member_service
from models import GENDERS

# Each role gets its own menu and nothing else, which is how the roles stay separate.
ROLE_MENUS = {
    "member": member_menu.member_menu,
    "trainer": trainer_menu.trainer_menu,
    "admin": admin_menu.admin_menu,
}
ROLE_KEYS = {"member": "member_id", "trainer": "trainer_id", "admin": "admin_id"}


def main_menu() -> None:
    ui.run_menu(
        "Health and Fitness Club",
        [
            ("Member login", lambda: login("member")),
            ("Trainer login", lambda: login("trainer")),
            ("Admin login", lambda: login("admin")),
            ("Register as a new member", register),
        ],
        exit_label="Exit",
    )


def login(role: str) -> None:
    ui.heading(f"{role.title()} login")
    email = ui.ask("Email")
    password = ui.ask_password()
    with session_scope() as session:
        user = auth_service.authenticate(session, role, email, password)
        user_id = getattr(user, ROLE_KEYS[role])
        name = user.full_name
    ui.success(f"Welcome, {name}.")
    ROLE_MENUS[role](user_id, name)


def register() -> None:
    """Member operation 1: User Registration."""
    ui.heading("New member registration")
    ui.info("Press Enter on a required question to cancel.")
    with session_scope() as session:
        first_name = ui.ask(
            "First name", validate=lambda v: member_service.clean_name(v, "First name")
        )
        last_name = ui.ask(
            "Last name", validate=lambda v: member_service.clean_name(v, "Last name")
        )
        # Checked against the database straight away, so a taken email is
        # reported before the rest of the form is filled in.
        email = ui.ask(
            "Email", validate=lambda v: member_service.ensure_email_available(session, v)
        )
        while True:
            password = ui.ask_password(
                "Password (at least 6 characters)", validate=member_service.check_password
            )
            if ui.ask_password("Repeat password") == password:
                break
            ui.error("The two passwords do not match. Try again.")
        date_of_birth = ui.ask_date("Date of birth", validate=member_service.clean_date_of_birth)
        gender = ui.ask_choice("Gender", [(g, g.title()) for g in GENDERS])
        phone = ui.ask("Phone", optional=True, validate=member_service.clean_phone)

        plans = member_service.list_plans(session)
        plan_id = ui.ask_choice(
            "Membership plan",
            [(p.plan_id, f"{p.name} - {ui.fmt_money(p.monthly_fee)}/month") for p in plans]
            + [(0, "No plan for now")],
        )

        member = member_service.register_member(
            session,
            first_name=first_name,
            last_name=last_name,
            email=email,
            password=password,
            date_of_birth=date_of_birth,
            gender=gender,
            phone=phone,
            plan_id=plan_id or None,
        )
        member_id, name = member.member_id, member.full_name

    ui.success(f"Registered {name} as member #{member_id}. You are now logged in.")
    member_menu.member_menu(member_id, name)
