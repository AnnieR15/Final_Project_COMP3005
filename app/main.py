"""Entry point.

    python -m app.main
"""

import sys

from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError

from app.cli import ui
from app.cli.main_menu import main_menu
from app.db import engine


def database_ready() -> bool:
    """Check the connection and the schema before showing any menu."""
    try:
        with engine.connect() as connection:
            if inspect(connection).has_table("member"):
                return True
    except OperationalError:
        ui.error("Cannot connect to PostgreSQL.")
        ui.info("Start it with:  docker compose up -d")
        return False
    ui.error("The database has no tables yet.")
    ui.info("Create them with:  python -m app.init_db --seed")
    return False


def main() -> int:
    if not database_ready():
        return 1
    try:
        main_menu()
    except (ui.EndOfInput, KeyboardInterrupt):
        print()
    print("\nGoodbye.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
