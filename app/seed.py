"""Load sample data through the ORM. There is no DML file: rows are created as
objects, linked through their relationships, and the session works out the
INSERT statements and their order.

    python -m app.seed                      fill an empty database
    python -m app.init_db --reset --seed    start again from scratch

Dates are relative to today, so "upcoming" classes and sessions really are
upcoming. Re-seed just before recording the demo.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from app.db import session_scope
from app.security import hash_password
from app.services import billing_service
from models import (
    AdminStaff,
    Bill,
    BillItem,
    ClassRegistration,
    FitnessGoal,
    GroupClass,
    HealthMetric,
    Member,
    MembershipPlan,
    MetricType,
    Payment,
    PTSession,
    Room,
    Trainer,
    TrainerAvailability,
    real_tables,
)

# Demo logins (also listed in the README).
MEMBER_PASSWORD = "member123"
TRAINER_PASSWORD = "trainer123"
ADMIN_PASSWORD = "admin123"

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def _next(weekday: int) -> date:
    """The next date that falls on `weekday`, starting from tomorrow."""
    today = date.today()
    return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)


def _last(weekday: int, weeks_back: int = 0) -> date:
    """The most recent date before today that fell on `weekday`."""
    today = date.today()
    return today - timedelta(days=(today.weekday() - weekday - 1) % 7 + 1 + 7 * weeks_back)


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    """Local date and time as a timezone-aware datetime."""
    return datetime.combine(day, time(hour, minute)).astimezone()


def seed() -> None:
    with session_scope() as session:
        if session.execute(select(func.count()).select_from(Member)).scalar_one() > 0:
            print("The database already has data. Run: python -m app.init_db --reset --seed")
            return

        now = datetime.now(timezone.utc)
        today = date.today()

        def ago(days: int, hours: int = 0) -> datetime:
            return now - timedelta(days=days, hours=hours)

        # --- Lookup data ----------------------------------------------------
        basic = MembershipPlan(name="Basic", monthly_fee=Decimal("29.99"), description="Gym floor access")
        standard = MembershipPlan(name="Standard", monthly_fee=Decimal("49.99"), description="Gym floor plus group classes")
        premium = MembershipPlan(name="Premium", monthly_fee=Decimal("79.99"), description="Everything, plus priority PT booking")
        student = MembershipPlan(name="Student", monthly_fee=Decimal("24.99"), description="Basic access with a valid student card")

        weight = MetricType(name="Weight", unit="kg", min_value=20, max_value=400)
        height = MetricType(name="Height", unit="cm", min_value=50, max_value=260)
        heart = MetricType(name="Resting Heart Rate", unit="bpm", min_value=25, max_value=220)
        body_fat = MetricType(name="Body Fat", unit="%", min_value=2, max_value=70)
        vo2 = MetricType(name="VO2 Max", unit="ml/kg/min", min_value=10, max_value=100)

        session.add_all([basic, standard, premium, student, weight, height, heart, body_fat, vo2])

        # --- People -----------------------------------------------------------
        admin_hash = hash_password(ADMIN_PASSWORD)
        alice = AdminStaff(first_name="Alice", last_name="Nguyen", email="alice.admin@example.com", password_hash=admin_hash)
        omar = AdminStaff(first_name="Omar", last_name="Haddad", email="omar.admin@example.com", password_hash=admin_hash)
        priya = AdminStaff(first_name="Priya", last_name="Shah", email="priya.admin@example.com", password_hash=admin_hash)

        trainer_hash = hash_password(TRAINER_PASSWORD)
        sam = Trainer(first_name="Sam", last_name="Carter", email="sam.trainer@example.com", password_hash=trainer_hash, specialization="Strength and conditioning", hourly_rate=Decimal("60.00"))
        lena = Trainer(first_name="Lena", last_name="Fischer", email="lena.trainer@example.com", password_hash=trainer_hash, specialization="Yoga and mobility", hourly_rate=Decimal("55.00"))
        diego = Trainer(first_name="Diego", last_name="Ramos", email="diego.trainer@example.com", password_hash=trainer_hash, specialization="HIIT and cardio", hourly_rate=Decimal("65.00"))
        mei = Trainer(first_name="Mei", last_name="Tanaka", email="mei.trainer@example.com", password_hash=trainer_hash, specialization="Rehabilitation", hourly_rate=Decimal("70.00"))

        member_hash = hash_password(MEMBER_PASSWORD)
        # Assigning plan=... sets member.plan_id through the relationship.
        jordan = Member(first_name="Jordan", last_name="Lee", email="jordan.lee@example.com", password_hash=member_hash, date_of_birth=date(1996, 3, 14), gender="male", phone="613-555-0101", plan=standard, joined_at=ago(200))
        amira = Member(first_name="Amira", last_name="Khan", email="amira.khan@example.com", password_hash=member_hash, date_of_birth=date(1990, 7, 2), gender="female", phone="613-555-0102", plan=premium, joined_at=ago(150))
        chris = Member(first_name="Chris", last_name="Okafor", email="chris.okafor@example.com", password_hash=member_hash, date_of_birth=date(2001, 11, 23), gender="male", phone="613-555-0103", plan=student, joined_at=ago(40))
        taylor = Member(first_name="Taylor", last_name="Brooks", email="taylor.brooks@example.com", password_hash=member_hash, date_of_birth=date(1985, 1, 30), gender="other", plan=basic, joined_at=ago(90))
        # Sofia has no plan and no activity: her dashboard shows the empty states.
        sofia = Member(first_name="Sofia", last_name="Rossi", email="sofia.rossi@example.com", password_hash=member_hash, date_of_birth=date(1999, 9, 9), gender="female", phone="613-555-0105", joined_at=ago(2))

        session.add_all([alice, omar, priya, sam, lena, diego, mei, jordan, amira, chris, taylor, sofia])

        # --- Health history: several time-stamped readings per metric ---------
        readings = [
            (jordan, weight, "84.0", 60), (jordan, weight, "82.5", 45), (jordan, weight, "81.2", 30),
            (jordan, weight, "80.1", 14), (jordan, weight, "79.4", 3),
            (jordan, height, "178", 60),
            (jordan, heart, "72", 60), (jordan, heart, "68", 30), (jordan, heart, "66", 3),
            (jordan, body_fat, "24.5", 60), (jordan, body_fat, "22.8", 30), (jordan, body_fat, "21.9", 3),
            (amira, weight, "63.0", 40), (amira, weight, "62.4", 20), (amira, weight, "61.8", 5),
            (amira, height, "165", 40),
            (amira, heart, "58", 40), (amira, heart, "57", 5),
            (amira, vo2, "41", 40), (amira, vo2, "43", 5),
            (chris, weight, "70.0", 20), (chris, weight, "71.5", 6),
            (chris, height, "182", 20),
            (taylor, weight, "95.0", 30), (taylor, weight, "93.8", 10),
            (taylor, heart, "80", 30), (taylor, heart, "77", 10),
        ]
        for member, metric_type, value, days_ago in readings:
            # Appending to member.health_metrics sets member_id on the new row.
            member.health_metrics.append(
                HealthMetric(metric_type=metric_type, value=Decimal(value), recorded_at=ago(days_ago))
            )

        # --- Fitness goals ------------------------------------------------------
        session.add_all([
            FitnessGoal(member=jordan, metric_type=weight, start_value=Decimal("84.0"), target_value=Decimal("76.0"), target_date=today + timedelta(days=60), created_at=ago(60)),
            FitnessGoal(member=jordan, metric_type=body_fat, start_value=Decimal("24.5"), target_value=Decimal("20.0"), target_date=today + timedelta(days=90), created_at=ago(60)),
            FitnessGoal(member=amira, metric_type=vo2, start_value=Decimal("41"), target_value=Decimal("45"), created_at=ago(40)),
            FitnessGoal(member=amira, metric_type=weight, start_value=Decimal("63.0"), target_value=Decimal("62.0"), status="achieved", created_at=ago(40)),
            FitnessGoal(member=chris, metric_type=weight, start_value=Decimal("70.0"), target_value=Decimal("75.0"), target_date=today + timedelta(days=120), created_at=ago(20)),
            FitnessGoal(member=taylor, metric_type=heart, start_value=Decimal("80"), target_value=Decimal("70"), created_at=ago(30)),
            FitnessGoal(member=taylor, metric_type=weight, start_value=Decimal("95.0"), target_value=Decimal("90.0"), status="abandoned", created_at=ago(30)),
        ])

        # --- Rooms and trainer availability (Person B's tables) -----------------
        studio_a = Room(name="Studio A", capacity=20)
        studio_b = Room(name="Studio B", capacity=12)
        spin_room = Room(name="Spin Room", capacity=15)
        pt_room_1 = Room(name="PT Room 1", capacity=2)
        pt_room_2 = Room(name="PT Room 2", capacity=2)
        session.add_all([studio_a, studio_b, spin_room, pt_room_1, pt_room_2])

        weekly = [
            (sam, MON, 8, 12), (sam, WED, 8, 12), (sam, FRI, 8, 12),
            (lena, TUE, 16, 20), (lena, THU, 16, 20), (lena, SAT, 9, 13),
            (diego, MON, 17, 21), (diego, TUE, 17, 21), (diego, WED, 17, 21), (diego, THU, 17, 21),
            (mei, WED, 9, 15),
        ]
        for trainer, day, start_hour, end_hour in weekly:
            trainer.availabilities.append(
                TrainerAvailability(day_of_week=day, start_time=time(start_hour), end_time=time(end_hour))
            )
        # A one-off interval on a specific date.
        mei.availabilities.append(
            TrainerAvailability(specific_date=today + timedelta(days=10), start_time=time(10), end_time=time(14))
        )

        # --- Group classes and registrations ------------------------------------
        def group_class(name, trainer, room, day, hour, minutes, capacity, fee, status="scheduled"):
            start = _at(day, hour)
            return GroupClass(name=name, trainer=trainer, room=room, start_time=start, end_time=start + timedelta(minutes=minutes), capacity=capacity, fee=Decimal(fee), status=status)

        past_yoga = group_class("Morning Yoga", lena, studio_a, _last(TUE), 17, 60, 20, "15.00")
        past_hiit = group_class("HIIT Blast", diego, studio_b, _last(WED), 18, 45, 12, "18.00")
        past_spin = group_class("Spin 45", diego, spin_room, _last(MON, weeks_back=1), 18, 45, 15, "16.00")
        next_yoga = group_class("Evening Yoga", lena, studio_a, _next(TUE), 17, 60, 20, "15.00")
        next_hiit = group_class("HIIT Blast", diego, studio_b, _next(WED), 18, 45, 12, "18.00")
        # Capacity 2 with 2 registrations below: this class is full.
        next_core = group_class("Core and Mobility", lena, studio_b, _next(THU), 18, 45, 2, "12.00")
        cancelled_spin = group_class("Spin 45", diego, spin_room, _next(MON), 18, 45, 15, "16.00", status="cancelled")
        session.add_all([past_yoga, past_hiit, past_spin, next_yoga, next_hiit, next_core, cancelled_spin])

        registrations = [
            (jordan, past_yoga), (jordan, past_hiit), (jordan, next_yoga),
            (amira, past_yoga), (amira, past_spin), (amira, next_hiit), (amira, next_core),
            (chris, past_hiit), (chris, next_core),
            (taylor, next_yoga),
        ]
        for member, cls in registrations:
            # The association object links the two sides of the many-to-many.
            session.add(ClassRegistration(member=member, group_class=cls))

        # --- Personal training sessions -------------------------------------------
        def pt(member, trainer, room, day, hour, minutes, status):
            start = _at(day, hour)
            return PTSession(member=member, trainer=trainer, room=room, start_time=start, end_time=start + timedelta(minutes=minutes), status=status)

        jordan_done = pt(jordan, sam, pt_room_1, _last(MON), 10, 60, "completed")
        amira_done = pt(amira, mei, pt_room_2, _last(WED), 11, 60, "completed")
        session.add_all([
            jordan_done,
            amira_done,
            pt(jordan, sam, pt_room_1, _next(MON), 10, 60, "scheduled"),
            pt(amira, sam, pt_room_1, _next(FRI), 9, 60, "scheduled"),
            pt(chris, diego, pt_room_2, _next(TUE), 19, 45, "scheduled"),
            pt(taylor, sam, pt_room_1, _next(WED), 8, 60, "cancelled"),
        ])

        # One flush writes everything above. The session orders the INSERTs so
        # that parents (plans, members, trainers, rooms) go in before children.
        session.flush()

        # --- Bills, line items and payments ----------------------------------------
        # 1. Jordan: membership + a PT session, paid in full.
        bill1 = Bill(member=jordan, issuer=alice, issued_at=ago(20), due_date=today - timedelta(days=6))
        # 2. Amira: membership + a class, part paid.
        bill2 = Bill(member=amira, issuer=alice, issued_at=ago(4), due_date=today + timedelta(days=10))
        # 3. Chris: two months of membership, unpaid and past due.
        bill3 = Bill(member=chris, issuer=omar, issued_at=ago(17), due_date=today - timedelta(days=3))
        # 4. Taylor: membership + a locker, unpaid, not yet due.
        bill4 = Bill(
            member=taylor, issuer=omar, issued_at=ago(1), due_date=today + timedelta(days=14),
            items=[BillItem(line_no=1, item_type="other", description="Locker rental (monthly)", quantity=1, unit_price=Decimal("10.00"))],
        )
        # 5. Sofia: a day pass, cancelled.
        bill5 = Bill(
            member=sofia, issuer=priya, issued_at=ago(2), due_date=today + timedelta(days=12),
            items=[BillItem(line_no=1, item_type="other", description="Guest day pass", quantity=1, unit_price=Decimal("12.00"))],
        )
        session.add_all([bill1, bill2, bill3, bill4, bill5])
        session.flush()

        # Lines priced from the database: plan fee, trainer rate, class fee.
        billing_service.add_membership_item(session, bill1.bill_id)
        billing_service.add_pt_session_item(session, bill1.bill_id, jordan_done.session_id)
        billing_service.add_membership_item(session, bill2.bill_id)
        billing_service.add_class_item(session, bill2.bill_id, past_yoga.class_id)
        billing_service.add_membership_item(session, bill3.bill_id, months=2)
        billing_service.add_membership_item(session, bill4.bill_id)

        # Each payment INSERT fires the apply_payment trigger, which sets the
        # bill's status; the seed never writes 'paid' or 'partially_paid' itself.
        session.add_all([
            Payment(bill=bill1, amount=Decimal("60.00"), method="credit_card", paid_at=ago(15)),
            Payment(bill=bill1, amount=Decimal("49.99"), method="e_transfer", paid_at=ago(8)),
            Payment(bill=bill2, amount=Decimal("50.00"), method="debit_card", paid_at=ago(1)),
        ])
        session.flush()
        billing_service.cancel_bill(session, bill5.bill_id)

        counts = {
            table.name: session.execute(select(func.count()).select_from(table)).scalar_one()
            for table in real_tables()
        }

    print("Sample data loaded:")
    for name, count in sorted(counts.items()):
        print(f"  {name:<22}{count:>3} rows")
    print("\nDemo logins (role: email / password):")
    print(f"  member:  jordan.lee@example.com / {MEMBER_PASSWORD}   (also amira.khan, chris.okafor, taylor.brooks, sofia.rossi)")
    print(f"  trainer: sam.trainer@example.com / {TRAINER_PASSWORD}  (also lena, diego, mei)")
    print(f"  admin:   alice.admin@example.com / {ADMIN_PASSWORD}    (also omar, priya)")


if __name__ == "__main__":
    seed()
