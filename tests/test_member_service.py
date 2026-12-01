"""Operations 1-4: registration, profile and goals, health history, dashboard."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.security import verify_password
from app.services import billing_service, member_service
from app.services.errors import ValidationError
from models import FitnessGoal, HealthMetric, Member, MembershipPlan

# --- Operation 1: User Registration -------------------------------------------


def test_register_creates_member(session, plan):
    member = member_service.register_member(
        session,
        first_name="  Jordan ",
        last_name="Lee",
        email="Jordan.Lee@Example.com",
        password="member123",
        date_of_birth=date(1996, 3, 14),
        gender="male",
        phone="613-555-0101",
        plan_id=plan.plan_id,
    )
    assert member.member_id is not None
    assert member.first_name == "Jordan"  # trimmed
    assert member.email == "jordan.lee@example.com"  # stored lowercase
    assert member.plan.name == "Standard"
    assert member.joined_at is not None
    # The password is stored hashed, never as typed.
    assert member.password_hash != "member123"
    assert verify_password("member123", member.password_hash)


def test_register_rejects_duplicate_email_in_any_case(session, member):
    with pytest.raises(ValidationError, match="already exists"):
        member_service.register_member(
            session,
            first_name="Other",
            last_name="Person",
            email="JORDAN.LEE@example.com",
            password="member123",
            date_of_birth=date(1990, 1, 1),
        )
    assert session.execute(select(func.count()).select_from(Member)).scalar_one() == 1


def test_unique_email_is_also_enforced_by_the_database(session, member):
    duplicate = Member(
        first_name="Other",
        last_name="Person",
        email=member.email,
        password_hash="x",
        date_of_birth=date(1990, 1, 1),
    )
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.add(duplicate)
            session.flush()


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("first_name", "   ", "First name is required"),
        ("email", "not-an-email", "valid email"),
        ("password", "abc", "at least 6"),
        ("date_of_birth", date.today() + timedelta(days=1), "in the past"),
        ("gender", "robot", "Gender must be one of"),
        ("phone", "call me", "Phone must be"),
        ("plan_id", 999_999, "plan does not exist"),
    ],
)
def test_register_rejects_invalid_input(session, make_member, field, value, message):
    with pytest.raises(ValidationError, match=message):
        make_member(**{field: value})
    assert session.execute(select(func.count()).select_from(Member)).scalar_one() == 0


# --- Operation 2: Profile Management ---------------------------------------------


def test_update_profile_changes_only_the_given_fields(session, member):
    member_service.update_profile(session, member.member_id, phone="613-555-0199", last_name="Leeson")
    session.expire_all()
    reloaded = session.get(Member, member.member_id)
    assert (reloaded.last_name, reloaded.phone) == ("Leeson", "613-555-0199")
    assert reloaded.first_name == "Jordan"
    assert reloaded.email == "jordan.lee@example.com"


def test_update_profile_can_switch_plan(session, member):
    premium = MembershipPlan(name="Premium", monthly_fee=Decimal("79.99"))
    session.add(premium)
    session.flush()
    updated = member_service.update_profile(session, member.member_id, plan_id=premium.plan_id)
    assert updated.plan.name == "Premium"
    updated = member_service.update_profile(session, member.member_id, plan_id=None)
    assert updated.plan is None


def test_update_profile_rejects_an_email_someone_else_uses(session, make_member):
    first = make_member("first@example.com")
    second = make_member("second@example.com")
    with pytest.raises(ValidationError, match="already exists"):
        member_service.update_profile(session, second.member_id, email="FIRST@example.com")
    # Keeping your own email is fine.
    member_service.update_profile(session, first.member_id, email="first@example.com")


def test_update_profile_rejects_unknown_fields(session, member):
    with pytest.raises(ValidationError, match="Cannot update"):
        member_service.update_profile(session, member.member_id, password_hash="hacked")


def test_set_goal_starts_from_latest_reading(session, member, weight):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "82")
    goal = member_service.set_goal(session, member.member_id, weight.metric_type_id, "76")
    assert (goal.start_value, goal.target_value, goal.status) == (82, 76, "active")


def test_set_goal_needs_a_starting_reading(session, member, weight):
    with pytest.raises(ValidationError, match="Log your current weight first"):
        member_service.set_goal(session, member.member_id, weight.metric_type_id, "76")
    # Supplying the current value logs it and uses it as the start.
    goal = member_service.set_goal(
        session, member.member_id, weight.metric_type_id, "76", current_value="80"
    )
    assert goal.start_value == 80
    assert len(member_service.get_metric_history(session, member.member_id)) == 1


def test_only_one_active_goal_per_metric(session, member, weight, heart_rate):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    member_service.set_goal(session, member.member_id, weight.metric_type_id, "76")
    with pytest.raises(ValidationError, match="already have an active Weight goal"):
        member_service.set_goal(session, member.member_id, weight.metric_type_id, "70")
    # A goal for a different metric is fine.
    member_service.set_goal(
        session, member.member_id, heart_rate.metric_type_id, "60", current_value="72"
    )
    assert len(member_service.list_goals(session, member.member_id)) == 2


def test_one_active_goal_per_metric_is_enforced_by_the_partial_unique_index(session, member, weight):
    def goal(status):
        return FitnessGoal(
            member_id=member.member_id,
            metric_type_id=weight.metric_type_id,
            start_value=80,
            target_value=70,
            status=status,
        )

    session.add_all([goal("active"), goal("achieved"), goal("abandoned")])
    session.flush()  # many past goals are allowed alongside one active goal
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.add(goal("active"))
            session.flush()


@pytest.mark.parametrize(
    "target, target_date, message",
    [
        ("5", None, "between 20 and 400"),
        ("abc", None, "must be a number"),
        ("84", None, "Choose a different target"),
        ("76", date.today(), "must be in the future"),
    ],
)
def test_set_goal_rejects_bad_targets(session, member, weight, target, target_date, message):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    with pytest.raises(ValidationError, match=message):
        member_service.set_goal(
            session, member.member_id, weight.metric_type_id, target, target_date=target_date
        )


def test_goal_progress_and_completion_for_a_decreasing_goal(session, member, weight):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    member_service.set_goal(session, member.member_id, weight.metric_type_id, "76")

    _, achieved = member_service.log_metric(session, member.member_id, weight.metric_type_id, "80")
    assert achieved == []
    (progress,) = member_service.list_goals(session, member.member_id)
    assert (progress.current, progress.percent) == (80, 50)

    _, achieved = member_service.log_metric(session, member.member_id, weight.metric_type_id, "75.5")
    assert [g.status for g in achieved] == ["achieved"]
    assert member_service.list_goals(session, member.member_id) == []
    assert len(member_service.list_goals(session, member.member_id, "achieved")) == 1


def test_goal_completion_for_an_increasing_goal(session, member, weight):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "60")
    member_service.set_goal(session, member.member_id, weight.metric_type_id, "65")
    _, achieved = member_service.log_metric(session, member.member_id, weight.metric_type_id, "62")
    assert achieved == []
    _, achieved = member_service.log_metric(session, member.member_id, weight.metric_type_id, "65")
    assert len(achieved) == 1


def test_update_and_abandon_goal(session, member, weight):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    goal = member_service.set_goal(session, member.member_id, weight.metric_type_id, "76")

    new_date = date.today() + timedelta(days=30)
    member_service.update_goal(
        session, member.member_id, goal.goal_id, target_value="78", target_date=new_date
    )
    assert (goal.target_value, goal.target_date) == (78, new_date)

    member_service.abandon_goal(session, member.member_id, goal.goal_id)
    assert goal.status == "abandoned"
    with pytest.raises(ValidationError, match="already abandoned"):
        member_service.abandon_goal(session, member.member_id, goal.goal_id)
    # With the old goal closed, a new one for the same metric is allowed.
    member_service.set_goal(session, member.member_id, weight.metric_type_id, "80")


def test_a_member_cannot_touch_another_members_goal(session, make_member, weight):
    owner = make_member("owner@example.com")
    other = make_member("other@example.com")
    member_service.log_metric(session, owner.member_id, weight.metric_type_id, "84")
    goal = member_service.set_goal(session, owner.member_id, weight.metric_type_id, "76")
    with pytest.raises(ValidationError, match="was not found"):
        member_service.abandon_goal(session, other.member_id, goal.goal_id)
    with pytest.raises(ValidationError, match="was not found"):
        member_service.update_goal(session, other.member_id, goal.goal_id, target_value="70")
    assert goal.status == "active"


# --- Operation 3: Health History -----------------------------------------------------


def test_logging_never_overwrites_earlier_readings(session, member, weight):
    for value in ("84", "82.5", "81.25"):
        member_service.log_metric(session, member.member_id, weight.metric_type_id, value)

    history = member_service.get_metric_history(session, member.member_id)
    assert [m.value for m in history] == [Decimal("81.25"), Decimal("82.5"), Decimal("84")]
    stamps = [m.recorded_at for m in history]
    assert stamps == sorted(stamps, reverse=True) and len(set(stamps)) == 3
    # The view reports only the newest one.
    assert member_service.latest_metric_value(
        session, member.member_id, weight.metric_type_id
    ) == Decimal("81.25")


def test_history_can_be_filtered_by_metric(session, member, weight, heart_rate):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    member_service.log_metric(session, member.member_id, heart_rate.metric_type_id, "70")
    only_heart = member_service.get_metric_history(
        session, member.member_id, heart_rate.metric_type_id
    )
    assert [m.metric_type.name for m in only_heart] == ["Resting Heart Rate"]
    assert len(member_service.get_metric_history(session, member.member_id)) == 2


def test_history_is_private_to_each_member(session, make_member, weight):
    first = make_member("first@example.com")
    second = make_member("second@example.com")
    member_service.log_metric(session, first.member_id, weight.metric_type_id, "84")
    assert member_service.get_metric_history(session, second.member_id) == []
    assert member_service.latest_metric_value(session, second.member_id, weight.metric_type_id) is None


@pytest.mark.parametrize(
    "value, message",
    [("-3", "between 20 and 400"), ("0", "between"), ("401", "between"), ("heavy", "must be a number")],
)
def test_log_metric_rejects_invalid_values(session, member, weight, value, message):
    with pytest.raises(ValidationError, match=message):
        member_service.log_metric(session, member.member_id, weight.metric_type_id, value)
    assert session.execute(select(func.count()).select_from(HealthMetric)).scalar_one() == 0


def test_log_metric_rejects_future_timestamps_and_unknown_metrics(session, member, weight, now):
    with pytest.raises(ValidationError, match="future"):
        member_service.log_metric(
            session, member.member_id, weight.metric_type_id, "80", now + timedelta(hours=1)
        )
    with pytest.raises(ValidationError, match="metric does not exist"):
        member_service.log_metric(session, member.member_id, 999_999, "80")


# --- Operation 4: Dashboard -------------------------------------------------------------


def test_dashboard_for_a_brand_new_member_is_empty_not_an_error(session, member):
    dash = member_service.get_dashboard(session, member.member_id)
    assert dash.member.member_id == member.member_id
    assert dash.latest_metrics == []
    assert dash.goals == []
    assert dash.past_class_count == 0
    assert dash.upcoming_classes == []
    assert dash.upcoming_sessions == []
    assert dash.balance_due == 0


def test_dashboard_shows_latest_metrics_and_goal_progress(session, member, weight, heart_rate):
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "84")
    member_service.set_goal(session, member.member_id, weight.metric_type_id, "80")
    member_service.log_metric(session, member.member_id, weight.metric_type_id, "83")
    member_service.log_metric(session, member.member_id, heart_rate.metric_type_id, "66")

    dash = member_service.get_dashboard(session, member.member_id)
    assert [(m.metric_name, m.value) for m in dash.latest_metrics] == [
        ("Resting Heart Rate", 66),
        ("Weight", 83),
    ]
    (progress,) = dash.goals
    assert (progress.current, progress.percent) == (83, 25)


def test_dashboard_counts_past_classes_and_lists_what_is_upcoming(
    session, make_member, make_class, make_pt_session, register, now
):
    member = make_member("me@example.com")
    someone_else = make_member("else@example.com")
    day = timedelta(days=1)

    attended_1 = make_class(now - 7 * day)
    attended_2 = make_class(now - 2 * day, name="HIIT")
    upcoming = make_class(now + 2 * day, name="Evening Yoga")
    cancelled_past = make_class(now - 3 * day, status="cancelled")
    cancelled_upcoming = make_class(now + 3 * day, status="cancelled")
    not_mine = make_class(now - day, name="Spin")
    for group_class in (attended_1, attended_2, upcoming, cancelled_past, cancelled_upcoming):
        register(member, group_class)
    register(someone_else, not_mine)

    make_pt_session(member, now - day, status="completed")
    make_pt_session(member, now + 3 * day, status="cancelled")
    later = make_pt_session(member, now + 5 * day)
    sooner = make_pt_session(member, now + day)
    make_pt_session(someone_else, now + day)

    dash = member_service.get_dashboard(session, member.member_id, now=now)
    assert dash.past_class_count == 2  # cancelled and other members' classes excluded
    assert [c.name for c in dash.upcoming_classes] == ["Evening Yoga"]
    assert [s.session_id for s in dash.upcoming_sessions] == [sooner.session_id, later.session_id]
    assert dash.upcoming_sessions[0].trainer.full_name == "Sam Carter"
    assert dash.upcoming_sessions[0].room.name == "Studio A"


def test_dashboard_balance_due_adds_up_open_bills_only(session, member, admin):
    due = date.today() + timedelta(days=14)

    def bill_for(amount):
        bill = billing_service.create_bill(
            session, admin_id=admin.admin_id, member_id=member.member_id, due_date=due
        )
        billing_service.add_line_item(
            session, bill.bill_id, item_type="other", description="Charge", unit_price=amount
        )
        return bill

    part_paid = bill_for("100.00")
    billing_service.record_payment(session, part_paid.bill_id, amount="30", method="cash")
    bill_for("20.00")  # unpaid
    fully_paid = bill_for("50.00")
    billing_service.record_payment(session, fully_paid.bill_id, amount="50", method="cash")
    billing_service.cancel_bill(session, bill_for("999.00").bill_id)

    dash = member_service.get_dashboard(session, member.member_id)
    assert dash.balance_due == Decimal("90.00")  # 70 + 20


def test_member_search_is_case_insensitive(session, make_member):
    make_member("jordan.lee@example.com")
    make_member("amira.khan@example.com", first_name="Amira", last_name="Khan")
    assert [m.first_name for m in member_service.search_members(session, "KHAN")] == ["Amira"]
    assert [m.first_name for m in member_service.search_members(session, "jordan l")] == ["Jordan"]
    assert len(member_service.search_members(session, "@EXAMPLE.com")) == 2
    assert member_service.search_members(session, "%") == []  # wildcard is taken literally
    assert member_service.search_members(session, "   ") == []
