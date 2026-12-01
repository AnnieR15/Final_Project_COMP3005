"""ORM entity classes. Importing this package registers every table, view and
trigger on Base.metadata."""

from models.base import Base
from models.billing import BILL_STATUSES, ITEM_TYPES, PAYMENT_METHODS, Bill, BillItem, Payment
from models.health import GOAL_STATUSES, FitnessGoal, HealthMetric, MetricType
from models.member import GENDERS, Member, MembershipPlan
from models.scheduling import (
    ClassRegistration,
    GroupClass,
    PTSession,
    Room,
    Trainer,
    TrainerAvailability,
)
from models.staff import AdminStaff
from models.views import BillSummary, MemberLatestMetric
from models import db_objects  # noqa: F401  (attaches view and trigger DDL)


def real_tables():
    """Every mapped table that is an actual table, i.e. not a view."""
    return [t for t in Base.metadata.sorted_tables if not t.info.get("is_view")]


__all__ = [
    "Base",
    "real_tables",
    "Member",
    "MembershipPlan",
    "MetricType",
    "HealthMetric",
    "FitnessGoal",
    "Bill",
    "BillItem",
    "Payment",
    "AdminStaff",
    "Trainer",
    "TrainerAvailability",
    "Room",
    "GroupClass",
    "ClassRegistration",
    "PTSession",
    "MemberLatestMetric",
    "BillSummary",
    "GENDERS",
    "GOAL_STATUSES",
    "BILL_STATUSES",
    "ITEM_TYPES",
    "PAYMENT_METHODS",
]
