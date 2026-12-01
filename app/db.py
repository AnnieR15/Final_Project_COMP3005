"""Database connection: the engine, the session factory and a transaction helper.

Set DATABASE_URL to point at a different PostgreSQL server.
Set SQL_ECHO=1 to print every SQL statement the ORM generates.
"""

import os
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_URL = "postgresql+psycopg://fitness:fitness@localhost:5433/fitness_club"
DATABASE_URL = os.environ.get("DATABASE_URL", DEFAULT_URL)

engine = create_engine(
    DATABASE_URL,
    echo=os.environ.get("SQL_ECHO") == "1",
    # Give up after 5 seconds if the server is not there, instead of hanging.
    connect_args={"connect_timeout": 5},
)

# expire_on_commit=False keeps loaded objects readable after the transaction
# ends, so a menu can still print what it just saved.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    """One unit of work: commit if the block succeeds, roll back if it raises.

    Every menu action runs inside one of these, so a failed operation never
    leaves half of its changes behind.
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
