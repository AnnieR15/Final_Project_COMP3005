"""Create (or reset) the database schema from the ORM entity classes.

    python -m app.init_db                 create anything that is missing
    python -m app.init_db --reset         drop everything, then create
    python -m app.init_db --reset --seed  ...and load the sample data

No DDL file is involved: the tables come from the classes in models/, and the
views and triggers from models/db_objects.py.
"""

import argparse

from sqlalchemy import Engine

from models import Base, real_tables


def create_schema(engine: Engine) -> None:
    """CREATE TABLE for every entity class, then the views and triggers."""
    Base.metadata.create_all(engine, tables=real_tables())


def drop_schema(engine: Engine) -> None:
    """Drop the views, tables and trigger functions."""
    Base.metadata.drop_all(engine, tables=real_tables())


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the fitness club database schema.")
    parser.add_argument("--reset", action="store_true", help="drop all tables first")
    parser.add_argument("--seed", action="store_true", help="load sample data afterwards")
    args = parser.parse_args()

    from app.db import engine

    if args.reset:
        drop_schema(engine)
        print("Dropped existing tables, views and triggers.")
    create_schema(engine)
    print(f"Schema ready: {len(real_tables())} tables, plus the views and triggers.")

    if args.seed:
        from app.seed import seed

        seed()


if __name__ == "__main__":
    main()
