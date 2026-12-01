"""Test setup.

Tests run against a separate PostgreSQL database (fitness_club_test) on the
same server, so they exercise the real constraints, views and triggers. Each
test runs inside a transaction that is rolled back afterwards, so tests never
see each other's data and the development database is never touched.
"""

import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.init_db import create_schema, drop_schema
from app.security import hash_password
from app.services import member_service
from models import (
    AdminStaff,
    ClassRegistration,
    GroupClass,
    MembershipPlan,
    MetricType,
    PTSession,
    Room,
    Trainer,
)

TEST_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://fitness:fitness@localhost:5433/fitness_club_test",
)


def _ensure_database(url: str) -> None:
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}
        ).scalar()
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{target.database}"'))
    admin.dispose()


@pytest.fixture(scope="session")
def engine():
    _ensure_database(TEST_URL)
    engine = create_engine(TEST_URL)
    drop_schema(engine)
    create_schema(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def session(engine):
    connection = engine.connect()
    transaction = connection.begin()
    # Savepoints let the code under test use begin_nested() and even commit
    # without ending the outer transaction that the test rolls back.
    session = Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    yield session
    session.close()
    transaction.rollback()
    connection.close()


# --- Reference data -----------------------------------------------------------


@pytest.fixture()
def plan(session):
    plan = MembershipPlan(name="Standard", monthly_fee=Decimal("49.99"))
    session.add(plan)
    session.flush()
    return plan


@pytest.fixture()
def weight(session):
    metric_type = MetricType(name="Weight", unit="kg", min_value=20, max_value=400)
    session.add(metric_type)
    session.flush()
    return metric_type


@pytest.fixture()
def heart_rate(session):
    metric_type = MetricType(name="Resting Heart Rate", unit="bpm", min_value=25, max_value=220)
    session.add(metric_type)
    session.flush()
    return metric_type


@pytest.fixture()
def admin(session):
    admin = AdminStaff(
        first_name="Alice",
        last_name="Nguyen",
        email="alice.admin@example.com",
        password_hash=hash_password("admin123"),
    )
    session.add(admin)
    session.flush()
    return admin


@pytest.fixture()
def trainer(session):
    trainer = Trainer(
        first_name="Sam",
        last_name="Carter",
        email="sam.trainer@example.com",
        password_hash=hash_password("trainer123"),
        hourly_rate=Decimal("60.00"),
    )
    session.add(trainer)
    session.flush()
    return trainer


@pytest.fixture()
def room(session):
    room = Room(name="Studio A", capacity=20)
    session.add(room)
    session.flush()
    return room


@pytest.fixture()
def make_member(session, plan):
    """Factory: make_member("jo@example.com") registers a member through the service."""

    def _make(email="jordan.lee@example.com", *, with_plan=True, **overrides):
        details = dict(
            first_name="Jordan",
            last_name="Lee",
            email=email,
            password="member123",
            date_of_birth=date(1996, 3, 14),
            gender="male",
            phone="613-555-0101",
            plan_id=plan.plan_id if with_plan else None,
        )
        details.update(overrides)
        return member_service.register_member(session, **details)

    return _make


@pytest.fixture()
def member(make_member):
    return make_member()


# --- Scheduling rows (Person B's tables) used by dashboard and billing tests ----


@pytest.fixture()
def make_class(session, trainer, room):
    def _make(start: datetime, *, name="Yoga", minutes=60, fee="15.00", status="scheduled"):
        group_class = GroupClass(
            name=name,
            trainer=trainer,
            room=room,
            start_time=start,
            end_time=start + timedelta(minutes=minutes),
            capacity=10,
            fee=Decimal(fee),
            status=status,
        )
        session.add(group_class)
        session.flush()
        return group_class

    return _make


@pytest.fixture()
def make_pt_session(session, trainer, room):
    def _make(member, start: datetime, *, minutes=60, status="scheduled"):
        pt = PTSession(
            member=member,
            trainer=trainer,
            room=room,
            start_time=start,
            end_time=start + timedelta(minutes=minutes),
            status=status,
        )
        session.add(pt)
        session.flush()
        return pt

    return _make


@pytest.fixture()
def register(session):
    def _register(member, group_class):
        registration = ClassRegistration(member=member, group_class=group_class)
        session.add(registration)
        session.flush()
        return registration

    return _register


@pytest.fixture()
def now():
    return datetime.now(timezone.utc)
