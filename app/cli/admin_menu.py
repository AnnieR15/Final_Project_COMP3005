"""Admin menu: billing (Person A) and class management (Person B)."""

from app.cli import billing_menu, scheduling_menu, ui


def admin_menu(admin_id: int, name: str) -> None:
    ui.run_menu(
        f"Admin menu - {name}",
        [
            ("Billing and payments", lambda: billing_menu.billing_menu(admin_id)),
            ("Class management", lambda: scheduling_menu.class_management_menu(admin_id)),
        ],
        exit_label="Log out",
    )
