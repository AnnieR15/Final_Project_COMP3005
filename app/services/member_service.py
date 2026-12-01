"""Member operations (Person A).

    1. User Registration     register_member
    2. Profile Management    update_profile, set_goal, update_goal, abandon_goal
    3. Health History        log_metric, get_metric_history
    4. Dashboard             get_dashboard

Every query and write goes through the ORM session.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.security import hash_password
from app.services.errors import ValidationError, explain_db_error
from models import (
    GENDERS,
    BillSummary,
    ClassRegistration,
    FitnessGoal,
    GroupClass,
    HealthMetric,
    Member,
    MemberLatestMetric,
    MembershipPlan,
    MetricType,
    PTSession,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9 ()\-]{7,20}$")
MIN_PASSWORD_LENGTH = 6
PROFILE_FIELDS = (
    "first_name",
    "last_name",
    "email",
    "phone",
    "gender",
    "date_of_birth",
    "plan_id",
)


# ---------------------------------------------------------------------------
# Field validation. Public so the menus can check each answer as it is typed;
# the operations below run the same checks again before anything is saved.
# ---------------------------------------------------------------------------


def clean_name(value: Optional[str], label: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValidationError(f"{label} is required.")
    if len(value) > 50:
        raise ValidationError(f"{label} must be 50 characters or fewer.")
    return value


def clean_email(value: Optional[str]) -> str:
    value = (value or "").strip().lower()
    if len(value) > 120 or not EMAIL_RE.match(value):
        raise ValidationError("Enter a valid email address, for example name@example.com.")
    return value


def check_password(value: Optional[str]) -> str:
    if value is None or len(value) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    return value


def clean_date_of_birth(value: date) -> date:
    today = date.today()
    if not isinstance(value, date):
        raise ValidationError("Date of birth must be a date (YYYY-MM-DD).")
    if value >= today:
        raise ValidationError("Date of birth must be in the past.")
    if value.year < today.year - 120:
        raise ValidationError("Date of birth is too far in the past.")
    return value


def clean_gender(value: Optional[str]) -> str:
    value = (value or "undisclosed").strip().lower()
    if value not in GENDERS:
        raise ValidationError(f"Gender must be one of: {', '.join(GENDERS)}.")
    return value


def clean_phone(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    if not value:
        return None
    if not PHONE_RE.match(value):
        raise ValidationError("Phone must be 7 to 20 digits; spaces, dashes and brackets are allowed.")
    return value


def ensure_email_available(
    session: Session, email: Optional[str], *, exclude_member_id: Optional[int] = None
) -> str:
    """Validate the email and make sure no other member is using it."""
    email = clean_email(email)
    stmt = select(Member.member_id).where(Member.email == email)
    if exclude_member_id is not None:
        stmt = stmt.where(Member.member_id != exclude_member_id)
    if session.execute(stmt).first() is not None:
        raise ValidationError(f"An account with the email {email} already exists.")
    return email


def to_decimal(value, label: str) -> Decimal:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} must be a number.") from None
    if not number.is_finite():
        raise ValidationError(f"{label} must be a number.")
    return number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def plain(number: Decimal) -> str:
    """72.50 -> '72.5', 70.00 -> '70'."""
    return format(Decimal(number).normalize(), "f")


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


def get_member(session: Session, member_id: int) -> Member:
    member = session.get(Member, member_id)
    if member is None:
        raise ValidationError(f"Member #{member_id} does not exist.")
    return member


def search_members(session: Session, term: str) -> list[Member]:
    """Case-insensitive search on name or email."""
    term = (term or "").strip()
    if not term:
        return []
    full_name = Member.first_name + " " + Member.last_name
    stmt = (
        select(Member)
        .where(
            or_(
                Member.email.icontains(term, autoescape=True),
                full_name.icontains(term, autoescape=True),
            )
        )
        .order_by(Member.last_name, Member.first_name)
    )
    return list(session.execute(stmt).scalars())


def list_plans(session: Session) -> list[MembershipPlan]:
    return list(
        session.execute(select(MembershipPlan).order_by(MembershipPlan.monthly_fee)).scalars()
    )


def list_metric_types(session: Session) -> list[MetricType]:
    return list(session.execute(select(MetricType).order_by(MetricType.name)).scalars())


def get_metric_type(session: Session, metric_type_id: int) -> MetricType:
    metric_type = session.get(MetricType, metric_type_id)
    if metric_type is None:
        raise ValidationError("That metric does not exist.")
    return metric_type


def _plan_id_or_none(session: Session, plan_id: Optional[int]) -> Optional[int]:
    if plan_id is None:
        return None
    if session.get(MembershipPlan, plan_id) is None:
        raise ValidationError("That membership plan does not exist.")
    return plan_id


# ---------------------------------------------------------------------------
# Operation 1: User Registration
# ---------------------------------------------------------------------------


def register_member(
    session: Session,
    *,
    first_name: str,
    last_name: str,
    email: str,
    password: str,
    date_of_birth: date,
    gender: str = "undisclosed",
    phone: Optional[str] = None,
    plan_id: Optional[int] = None,
) -> Member:
    """Create a member. The email must not belong to an existing member."""
    member = Member(
        first_name=clean_name(first_name, "First name"),
        last_name=clean_name(last_name, "Last name"),
        email=ensure_email_available(session, email),
        password_hash=hash_password(check_password(password)),
        date_of_birth=clean_date_of_birth(date_of_birth),
        gender=clean_gender(gender),
        phone=clean_phone(phone),
        plan_id=_plan_id_or_none(session, plan_id),
    )
    # The check above can be beaten by two simultaneous registrations; the
    # UNIQUE constraint on member.email is the final word. The SAVEPOINT
    # (begin_nested) lets us report that without losing the outer transaction.
    try:
        with session.begin_nested():
            session.add(member)
            session.flush()  # INSERT INTO member ...
    except IntegrityError as exc:
        raise ValidationError(explain_db_error(exc)) from exc
    return member


# ---------------------------------------------------------------------------
# Operation 2: Profile Management (personal details and fitness goals)
# ---------------------------------------------------------------------------


def update_profile(session: Session, member_id: int, **changes) -> Member:
    """Update any of PROFILE_FIELDS. Only the fields passed in are touched."""
    unknown = set(changes) - set(PROFILE_FIELDS)
    if unknown:
        raise ValidationError(f"Cannot update: {', '.join(sorted(unknown))}.")
    member = get_member(session, member_id)

    cleaned = {}
    if "first_name" in changes:
        cleaned["first_name"] = clean_name(changes["first_name"], "First name")
    if "last_name" in changes:
        cleaned["last_name"] = clean_name(changes["last_name"], "Last name")
    if "email" in changes:
        cleaned["email"] = ensure_email_available(
            session, changes["email"], exclude_member_id=member_id
        )
    if "phone" in changes:
        cleaned["phone"] = clean_phone(changes["phone"])
    if "gender" in changes:
        cleaned["gender"] = clean_gender(changes["gender"])
    if "date_of_birth" in changes:
        cleaned["date_of_birth"] = clean_date_of_birth(changes["date_of_birth"])
    if "plan_id" in changes:
        cleaned["plan_id"] = _plan_id_or_none(session, changes["plan_id"])

    if cleaned:
        try:
            with session.begin_nested():
                for field, value in cleaned.items():
                    setattr(member, field, value)
                session.flush()  # UPDATE member SET ... WHERE member_id = ...
        except IntegrityError as exc:
            raise ValidationError(explain_db_error(exc)) from exc
        session.refresh(member)  # reload, so member.plan follows a new plan_id
    return member


@dataclass
class GoalProgress:
    goal: FitnessGoal
    current: Optional[Decimal]  # latest reading of the goal's metric
    percent: Optional[int]  # 0-100, None when there is no reading yet


def _active_goal(session: Session, member_id: int, metric_type_id: int) -> Optional[FitnessGoal]:
    return session.execute(
        select(FitnessGoal).where(
            FitnessGoal.member_id == member_id,
            FitnessGoal.metric_type_id == metric_type_id,
            FitnessGoal.status == "active",
        )
    ).scalar_one_or_none()


def _owned_active_goal(session: Session, member_id: int, goal_id: int) -> FitnessGoal:
    goal = session.get(FitnessGoal, goal_id)
    # A goal that belongs to someone else is reported as missing, not as forbidden.
    if goal is None or goal.member_id != member_id:
        raise ValidationError(f"Goal #{goal_id} was not found.")
    if goal.status != "active":
        raise ValidationError(f"Goal #{goal_id} is already {goal.status}.")
    return goal


def check_metric_value(metric_type: MetricType, value, label: str) -> Decimal:
    number = to_decimal(value, label)
    if not (metric_type.min_value <= number <= metric_type.max_value):
        raise ValidationError(
            f"{label} must be between {plain(metric_type.min_value)} and "
            f"{plain(metric_type.max_value)} {metric_type.unit}."
        )
    return number


def _future_date_or_none(value: Optional[date]) -> Optional[date]:
    if value is not None and value <= date.today():
        raise ValidationError("Target date must be in the future.")
    return value


def set_goal(
    session: Session,
    member_id: int,
    metric_type_id: int,
    target_value,
    *,
    target_date: Optional[date] = None,
    current_value=None,
) -> FitnessGoal:
    """Start a goal for one metric, measured from the member's latest reading.

    Pass current_value to log a reading first when the member has none yet.
    A member can have only one active goal per metric.
    """
    get_member(session, member_id)
    metric_type = get_metric_type(session, metric_type_id)
    target = check_metric_value(metric_type, target_value, f"Target {metric_type.name.lower()}")
    target_date = _future_date_or_none(target_date)

    if _active_goal(session, member_id, metric_type_id) is not None:
        raise ValidationError(
            f"You already have an active {metric_type.name} goal. "
            "Change its target or abandon it before starting another."
        )

    if current_value is not None:
        log_metric(session, member_id, metric_type_id, current_value)
    start = latest_metric_value(session, member_id, metric_type_id)
    if start is None:
        raise ValidationError(
            f"Log your current {metric_type.name.lower()} first so progress can be measured."
        )
    if target == start:
        raise ValidationError(
            f"Your {metric_type.name.lower()} is already {plain(start)} {metric_type.unit}. "
            "Choose a different target."
        )

    goal = FitnessGoal(
        member_id=member_id,
        metric_type_id=metric_type_id,
        start_value=start,
        target_value=target,
        target_date=target_date,
    )
    try:
        with session.begin_nested():
            session.add(goal)
            session.flush()  # INSERT INTO fitness_goal ...
    except IntegrityError as exc:
        raise ValidationError(explain_db_error(exc)) from exc
    return goal


def update_goal(
    session: Session,
    member_id: int,
    goal_id: int,
    *,
    target_value=None,
    target_date: Optional[date] = None,
) -> FitnessGoal:
    """Change the target value and/or target date of one of the member's active goals."""
    goal = _owned_active_goal(session, member_id, goal_id)
    if target_value is not None:
        target = check_metric_value(
            goal.metric_type, target_value, f"Target {goal.metric_type.name.lower()}"
        )
        if target == goal.start_value:
            raise ValidationError("The target must differ from the starting value.")
        goal.target_value = target
    if target_date is not None:
        goal.target_date = _future_date_or_none(target_date)
    session.flush()  # UPDATE fitness_goal SET ...
    _close_goal_if_reached(session, goal)
    return goal


def abandon_goal(session: Session, member_id: int, goal_id: int) -> FitnessGoal:
    """Stop tracking a goal. It is kept, with status 'abandoned', for the record."""
    goal = _owned_active_goal(session, member_id, goal_id)
    goal.status = "abandoned"
    session.flush()
    return goal


def list_goals(session: Session, member_id: int, status: str = "active") -> list[GoalProgress]:
    """The member's goals with progress measured against the latest readings."""
    goals = session.execute(
        select(FitnessGoal)
        .where(FitnessGoal.member_id == member_id, FitnessGoal.status == status)
        .order_by(FitnessGoal.goal_id)
    ).scalars()
    latest = _latest_values(session, member_id)
    return [
        GoalProgress(
            goal=goal,
            current=latest.get(goal.metric_type_id),
            percent=goal.progress_percent(latest.get(goal.metric_type_id)),
        )
        for goal in goals
    ]


def _close_goal_if_reached(session: Session, goal: FitnessGoal) -> bool:
    latest = latest_metric_value(session, goal.member_id, goal.metric_type_id)
    if goal.status == "active" and latest is not None and goal.is_reached_by(latest):
        goal.status = "achieved"
        session.flush()
        return True
    return False


# ---------------------------------------------------------------------------
# Operation 3: Health History
# ---------------------------------------------------------------------------


def latest_metric_value(session: Session, member_id: int, metric_type_id: int) -> Optional[Decimal]:
    """The newest reading of one metric, read from the member_latest_metric view."""
    return session.execute(
        select(MemberLatestMetric.value).where(
            MemberLatestMetric.member_id == member_id,
            MemberLatestMetric.metric_type_id == metric_type_id,
        )
    ).scalar_one_or_none()


def _latest_values(session: Session, member_id: int) -> dict[int, Decimal]:
    rows = session.execute(
        select(MemberLatestMetric.metric_type_id, MemberLatestMetric.value).where(
            MemberLatestMetric.member_id == member_id
        )
    )
    return {metric_type_id: value for metric_type_id, value in rows}


def log_metric(
    session: Session,
    member_id: int,
    metric_type_id: int,
    value,
    recorded_at: Optional[datetime] = None,
) -> tuple[HealthMetric, list[FitnessGoal]]:
    """Add one time-stamped reading. Always an INSERT: earlier readings are never
    changed. Returns the new reading and any goals it completed."""
    get_member(session, member_id)
    metric_type = get_metric_type(session, metric_type_id)
    number = check_metric_value(metric_type, value, metric_type.name)

    now = datetime.now(timezone.utc)
    if recorded_at is None:
        recorded_at = now
    elif recorded_at.tzinfo is None:
        raise ValidationError("recorded_at must include a time zone.")
    elif recorded_at > now:
        raise ValidationError("A reading cannot be dated in the future.")

    metric = HealthMetric(
        member_id=member_id,
        metric_type_id=metric_type_id,
        value=number,
        recorded_at=recorded_at,
    )
    try:
        with session.begin_nested():
            session.add(metric)
            session.flush()  # INSERT INTO health_metric ...
    except IntegrityError as exc:
        raise ValidationError(explain_db_error(exc)) from exc

    achieved = []
    goal = _active_goal(session, member_id, metric_type_id)
    if goal is not None and _close_goal_if_reached(session, goal):
        achieved.append(goal)
    return metric, achieved


def get_metric_history(
    session: Session,
    member_id: int,
    metric_type_id: Optional[int] = None,
    limit: int = 50,
) -> list[HealthMetric]:
    """Readings newest first, optionally for one metric only."""
    stmt = (
        select(HealthMetric)
        # Eager-load the metric name and unit in the same query (JOIN) instead
        # of one extra query per row.
        .options(joinedload(HealthMetric.metric_type))
        .where(HealthMetric.member_id == member_id)
        .order_by(HealthMetric.recorded_at.desc(), HealthMetric.metric_id.desc())
        .limit(limit)
    )
    if metric_type_id is not None:
        stmt = stmt.where(HealthMetric.metric_type_id == metric_type_id)
    return list(session.execute(stmt).scalars())


# ---------------------------------------------------------------------------
# Operation 4: Dashboard
# ---------------------------------------------------------------------------


@dataclass
class Dashboard:
    member: Member
    latest_metrics: list[MemberLatestMetric]
    goals: list[GoalProgress]
    past_class_count: int
    upcoming_classes: list[GroupClass]
    upcoming_sessions: list[PTSession]
    balance_due: Decimal


def get_dashboard(session: Session, member_id: int, now: Optional[datetime] = None) -> Dashboard:
    """Everything the member dashboard shows, for this member only."""
    member = get_member(session, member_id)
    now = now or datetime.now(timezone.utc)

    # Latest health stats: one row per metric, straight from the view.
    latest_metrics = list(
        session.execute(
            select(MemberLatestMetric)
            .where(MemberLatestMetric.member_id == member_id)
            .order_by(MemberLatestMetric.metric_name)
            .execution_options(populate_existing=True)
        ).scalars()
    )

    # Past class count: classes this member registered for that have ended.
    past_class_count = session.execute(
        select(func.count())
        .select_from(ClassRegistration)
        .join(GroupClass, GroupClass.class_id == ClassRegistration.class_id)
        .where(
            ClassRegistration.member_id == member_id,
            GroupClass.end_time < now,
            GroupClass.status != "cancelled",
        )
    ).scalar_one()

    upcoming_classes = list(
        session.execute(
            select(GroupClass)
            .join(ClassRegistration, ClassRegistration.class_id == GroupClass.class_id)
            .options(joinedload(GroupClass.trainer), joinedload(GroupClass.room))
            .where(
                ClassRegistration.member_id == member_id,
                GroupClass.start_time >= now,
                GroupClass.status == "scheduled",
            )
            .order_by(GroupClass.start_time)
        ).scalars()
    )

    upcoming_sessions = list(
        session.execute(
            select(PTSession)
            .options(joinedload(PTSession.trainer), joinedload(PTSession.room))
            .where(
                PTSession.member_id == member_id,
                PTSession.start_time >= now,
                PTSession.status == "scheduled",
            )
            .order_by(PTSession.start_time)
        ).scalars()
    )

    balance_due = session.execute(
        select(func.coalesce(func.sum(BillSummary.balance_due), 0)).where(
            BillSummary.member_id == member_id,
            BillSummary.status.in_(("pending", "partially_paid")),
        )
    ).scalar_one()

    return Dashboard(
        member=member,
        latest_metrics=latest_metrics,
        goals=list_goals(session, member_id),
        past_class_count=past_class_count,
        upcoming_classes=upcoming_classes,
        upcoming_sessions=upcoming_sessions,
        balance_due=Decimal(balance_due),
    )
