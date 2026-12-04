"""Admin operation 5: Billing & Payment (Person A).

    create_bill            generate a bill for a member
    add_line_item ...      add line items (priced from the database where possible)
    record_payment         simulate a payment; a trigger updates the bill status
    cancel_bill, list_bills, get_bill, financial_report

Totals are never stored. They come from the bill_summary view, which adds up
the line items and payments.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.services.errors import ValidationError, explain_db_error
from app.services.member_service import get_member
from models import (
    BILL_STATUSES,
    ITEM_TYPES,
    PAYMENT_METHODS,
    AdminStaff,
    Bill,
    BillItem,
    BillSummary,
    ClassRegistration,
    GroupClass,
    Member,
    Payment,
    PTSession,
)

CENT = Decimal("0.01")
OPEN_STATUSES = ("pending", "partially_paid")


def to_money(value, label: str = "Amount") -> Decimal:
    """Parse a dollar amount with at most two decimal places."""
    try:
        amount = Decimal(str(value).strip().replace("$", "").replace(",", ""))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} must be a number, for example 49.99.") from None
    if not amount.is_finite():
        raise ValidationError(f"{label} must be a number, for example 49.99.")
    if amount != amount.quantize(CENT):
        raise ValidationError(f"{label} can have at most two decimal places.")
    return amount.quantize(CENT)


def money(amount: Decimal) -> str:
    return f"${amount:,.2f}"


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


def get_bill(session: Session, bill_id: int, *, lock: bool = False) -> Bill:
    """A bill with its member, line items and payments loaded up front."""
    bill = session.get(
        Bill,
        bill_id,
        options=[
            joinedload(Bill.member),  # many-to-one: one JOIN
            selectinload(Bill.items),  # one-to-many: one extra SELECT ... IN
            selectinload(Bill.payments),
        ],
        with_for_update={"key_share": True, "of": Bill} if lock else None,
        populate_existing=lock,
    )
    if bill is None:
        raise ValidationError(f"Bill #{bill_id} does not exist.")
    return bill


def get_summary(session: Session, bill_id: int) -> BillSummary:
    """Total, amount paid and balance for one bill, from the bill_summary view."""
    summary = session.execute(
        select(BillSummary)
        .where(BillSummary.bill_id == bill_id)
        # Always re-read: totals change whenever an item or payment is added.
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if summary is None:
        raise ValidationError(f"Bill #{bill_id} does not exist.")
    return summary


def list_bills(
    session: Session, *, status: Optional[str] = None, member_id: Optional[int] = None
) -> list[tuple[BillSummary, Member]]:
    """Bills with their totals and member, optionally filtered."""
    if status is not None and status not in BILL_STATUSES:
        raise ValidationError(f"Status must be one of: {', '.join(BILL_STATUSES)}.")
    stmt = (
        select(BillSummary, Member)
        .join(Member, Member.member_id == BillSummary.member_id)
        .order_by(BillSummary.bill_id)
        .execution_options(populate_existing=True)
    )
    if status is not None:
        stmt = stmt.where(BillSummary.status == status)
    if member_id is not None:
        stmt = stmt.where(BillSummary.member_id == member_id)
    return [(summary, member) for summary, member in session.execute(stmt)]


# ---------------------------------------------------------------------------
# Generate bills and add line items
# ---------------------------------------------------------------------------


def create_bill(session: Session, *, admin_id: int, member_id: int, due_date: date) -> Bill:
    """Open a new, empty bill for a member."""
    if session.get(AdminStaff, admin_id) is None:
        raise ValidationError("Only an administrator can create a bill.")
    get_member(session, member_id)
    if not isinstance(due_date, date):
        raise ValidationError("Due date must be a date (YYYY-MM-DD).")
    if due_date < date.today():
        raise ValidationError("Due date cannot be in the past.")

    bill = Bill(member_id=member_id, issued_by=admin_id, due_date=due_date)
    session.add(bill)
    session.flush()  # INSERT INTO bill ... RETURNING bill_id
    return bill


def check_editable(session: Session, bill_id: int) -> Bill:
    """Line items may only change while the bill is pending (no payments yet)."""
    bill = get_bill(session, bill_id)
    if bill.status != "pending":
        raise ValidationError(
            f"Bill #{bill_id} is {bill.status.replace('_', ' ')}; "
            "its line items can no longer be changed."
        )
    return bill


def add_line_item(
    session: Session,
    bill_id: int,
    *,
    item_type: str,
    description: str,
    unit_price,
    quantity: int = 1,
) -> BillItem:
    """Add one line to a pending bill."""
    bill = check_editable(session, bill_id)
    if item_type not in ITEM_TYPES:
        raise ValidationError(f"Item type must be one of: {', '.join(ITEM_TYPES)}.")
    description = (description or "").strip()
    if not description:
        raise ValidationError("Description is required.")
    if len(description) > 200:
        raise ValidationError("Description must be 200 characters or fewer.")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise ValidationError("Quantity must be a whole number of at least 1.")
    price = to_money(unit_price, "Unit price")
    if price < 0:
        raise ValidationError("Unit price cannot be negative.")

    # Weak entity: the line number is unique only within its bill.
    last_line = session.execute(
        select(func.coalesce(func.max(BillItem.line_no), 0)).where(BillItem.bill_id == bill_id)
    ).scalar_one()
    item = BillItem(
        line_no=last_line + 1,
        item_type=item_type,
        description=description,
        quantity=quantity,
        unit_price=price,
    )
    try:
        with session.begin_nested():
            bill.items.append(item)  # sets item.bill_id through the relationship
            session.flush()  # INSERT INTO bill_item ...
    except IntegrityError as exc:
        raise ValidationError(explain_db_error(exc)) from exc
    return item


def add_membership_item(session: Session, bill_id: int, months: int = 1) -> BillItem:
    """Bill the member's subscription, priced from their membership plan."""
    bill = check_editable(session, bill_id)
    plan = bill.member.plan
    if plan is None:
        raise ValidationError(f"{bill.member.full_name} has no membership plan to bill.")
    return add_line_item(
        session,
        bill_id,
        item_type="membership",
        description=f"{plan.name} membership (monthly fee)",
        quantity=months,
        unit_price=plan.monthly_fee,
    )


def _ensure_not_billed(session: Session, bill: Bill, item_type: str, description_prefix: str) -> None:
    """Identify a booking by its ID even after its date or name changes."""
    # Serialize booking charges for a member, including charges on separate bills.
    session.execute(
        select(Member.member_id).where(Member.member_id == bill.member_id)
        .with_for_update(key_share=True)
    ).scalar_one()
    earlier = session.execute(
        select(BillItem.bill_id)
        .join(Bill, Bill.bill_id == BillItem.bill_id)
        .where(
            Bill.member_id == bill.member_id,
            Bill.status != "cancelled",
            BillItem.item_type == item_type,
            BillItem.description.startswith(description_prefix),
        )
    ).first()
    if earlier is not None:
        raise ValidationError(f"That is already billed on bill #{earlier.bill_id}.")


def add_pt_session_item(session: Session, bill_id: int, session_id: int) -> BillItem:
    """Bill one of the member's personal training sessions:
    trainer's hourly rate x session length."""
    bill = check_editable(session, bill_id)
    pt = session.get(PTSession, session_id, options=[joinedload(PTSession.trainer)])
    if pt is None or pt.member_id != bill.member_id:
        raise ValidationError(f"{bill.member.full_name} has no PT session #{session_id}.")
    if pt.status == "cancelled":
        raise ValidationError("A cancelled session cannot be billed.")

    minutes = int((pt.end_time - pt.start_time).total_seconds() // 60)
    prefix = f"PT session #{pt.session_id} with "
    description = f"{prefix}{pt.trainer.full_name}, {pt.start_time.astimezone():%Y-%m-%d} ({minutes} min)"
    _ensure_not_billed(session, bill, "pt_session", prefix)
    return add_line_item(
        session,
        bill_id,
        item_type="pt_session",
        description=description,
        unit_price=(pt.trainer.hourly_rate * minutes / 60).quantize(CENT),
    )


def add_class_item(session: Session, bill_id: int, class_id: int) -> BillItem:
    """Bill a group class the member is registered for, at the class fee."""
    bill = check_editable(session, bill_id)
    registration = session.get(ClassRegistration, (bill.member_id, class_id))
    if registration is None:
        raise ValidationError(f"{bill.member.full_name} is not registered for class #{class_id}.")
    group_class: GroupClass = registration.group_class
    if group_class.status == "cancelled":
        raise ValidationError("A cancelled class cannot be billed.")
    prefix = f"Group class #{group_class.class_id} "
    description = f"{prefix}{group_class.name}, {group_class.start_time.astimezone():%Y-%m-%d}"
    _ensure_not_billed(session, bill, "group_class", prefix)
    return add_line_item(
        session,
        bill_id,
        item_type="group_class",
        description=description,
        unit_price=group_class.fee,
    )


def billable_sessions(session: Session, member_id: int) -> list[PTSession]:
    """The member's PT sessions that could be put on a bill (not cancelled)."""
    return list(
        session.execute(
            select(PTSession)
            .options(joinedload(PTSession.trainer))
            .where(PTSession.member_id == member_id, PTSession.status != "cancelled")
            .order_by(PTSession.start_time)
        ).scalars()
    )


def billable_classes(session: Session, member_id: int) -> list[GroupClass]:
    """The group classes the member is registered for (not cancelled)."""
    return list(
        session.execute(
            select(GroupClass)
            .join(ClassRegistration, ClassRegistration.class_id == GroupClass.class_id)
            .where(ClassRegistration.member_id == member_id, GroupClass.status != "cancelled")
            .order_by(GroupClass.start_time)
        ).scalars()
    )


def remove_line_item(session: Session, bill_id: int, line_no: int) -> None:
    bill = check_editable(session, bill_id)
    item = session.get(BillItem, (bill_id, line_no))
    if item is None:
        raise ValidationError(f"Bill #{bill_id} has no line {line_no}.")
    bill.items.remove(item)  # delete-orphan cascade issues the DELETE
    session.flush()


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------


def check_payable(session: Session, bill_id: int) -> BillSummary:
    """Return the bill's totals, or explain why it cannot take a payment."""
    summary = get_summary(session, bill_id)
    if summary.status == "cancelled":
        raise ValidationError(f"Bill #{bill_id} is cancelled and cannot be paid.")
    if summary.status == "paid":
        raise ValidationError(f"Bill #{bill_id} is already paid in full.")
    if summary.total_amount <= 0:
        raise ValidationError(f"Bill #{bill_id} has no charges yet. Add a line item first.")
    return summary


def check_payment_amount(summary: BillSummary, amount) -> Decimal:
    """A payment must be positive and no more than the balance due."""
    paid = to_money(amount, "Payment amount")
    if paid <= 0:
        raise ValidationError("Payment amount must be greater than zero.")
    if paid > summary.balance_due:
        raise ValidationError(
            f"Payment of {money(paid)} is more than the balance due of "
            f"{money(summary.balance_due)}."
        )
    return paid


def record_payment(session: Session, bill_id: int, *, amount, method: str) -> Payment:
    """Record a simulated payment. Partial payments are allowed; paying more
    than the balance is not.

    The bill's status is not set here. Inserting the payment fires the
    apply_payment trigger, which moves the bill to 'partially_paid' or 'paid'.
    """
    summary = check_payable(session, bill_id)
    paid = check_payment_amount(summary, amount)
    if method not in PAYMENT_METHODS:
        raise ValidationError(f"Payment method must be one of: {', '.join(PAYMENT_METHODS)}.")
    bill = get_bill(session, bill_id)

    payment = Payment(bill_id=bill_id, amount=paid, method=method)
    try:
        with session.begin_nested():
            session.add(payment)
            session.flush()  # INSERT INTO payment ... -> trigger runs here
    except IntegrityError as exc:
        # The trigger enforces the same rules for anything that slips past the
        # checks above, such as two payments entered at the same moment.
        raise ValidationError(explain_db_error(exc)) from exc
    session.refresh(bill)  # the trigger changed bill.status behind the ORM's back
    return payment


def check_cancellable(session: Session, bill_id: int, *, lock: bool = False) -> Bill:
    """A bill can be voided only before any payment has been made."""
    bill = get_bill(session, bill_id, lock=lock)
    if bill.status == "cancelled":
        raise ValidationError(f"Bill #{bill_id} is already cancelled.")
    if bill.status != "pending":
        raise ValidationError(
            f"Bill #{bill_id} has payments recorded against it and cannot be cancelled."
        )
    return bill


def cancel_bill(session: Session, bill_id: int) -> Bill:
    """Void a bill. It is kept, with status 'cancelled', for the record."""
    # The payment trigger takes the same lock before changing the status.
    bill = check_cancellable(session, bill_id, lock=True)
    bill.status = "cancelled"
    session.flush()  # UPDATE bill SET status = 'cancelled' ...
    return bill


# ---------------------------------------------------------------------------
# Financial reporting
# ---------------------------------------------------------------------------


@dataclass
class FinancialReport:
    total_billed: Decimal = Decimal(0)  # all bills except cancelled ones
    total_collected: Decimal = Decimal(0)
    outstanding: Decimal = Decimal(0)  # still owed on open bills
    overdue: Decimal = Decimal(0)  # owed on open bills past their due date
    bills_by_status: dict[str, int] = field(default_factory=dict)
    collected_by_method: dict[str, Decimal] = field(default_factory=dict)


def financial_report(session: Session, today: Optional[date] = None) -> FinancialReport:
    today = today or date.today()
    zero = Decimal(0)
    is_open = BillSummary.status.in_(OPEN_STATUSES)

    billed, collected, outstanding, overdue = session.execute(
        select(
            func.coalesce(
                func.sum(BillSummary.total_amount).filter(BillSummary.status != "cancelled"), zero
            ),
            func.coalesce(func.sum(BillSummary.amount_paid), zero),
            func.coalesce(func.sum(BillSummary.balance_due).filter(is_open), zero),
            func.coalesce(
                func.sum(BillSummary.balance_due).filter(is_open, BillSummary.due_date < today),
                zero,
            ),
        )
    ).one()

    by_status = dict(
        session.execute(
            select(Bill.status, func.count()).group_by(Bill.status).order_by(Bill.status)
        ).all()
    )
    by_method = dict(
        session.execute(
            select(Payment.method, func.sum(Payment.amount))
            .group_by(Payment.method)
            .order_by(Payment.method)
        ).all()
    )
    return FinancialReport(
        total_billed=Decimal(billed),
        total_collected=Decimal(collected),
        outstanding=Decimal(outstanding),
        overdue=Decimal(overdue),
        bills_by_status=by_status,
        collected_by_method=by_method,
    )
