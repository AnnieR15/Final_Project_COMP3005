"""Operation 5: Billing & Payment, including the two triggers and the bill_summary view."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.services import billing_service
from app.services.errors import ValidationError
from models import Bill, BillItem, Payment

DUE = date.today() + timedelta(days=14)


@pytest.fixture()
def bill(session, admin, member):
    return billing_service.create_bill(
        session, admin_id=admin.admin_id, member_id=member.member_id, due_date=DUE
    )


def add_charge(session, bill, amount="100.00", description="Charge"):
    return billing_service.add_line_item(
        session, bill.bill_id, item_type="other", description=description, unit_price=amount
    )


def totals(session, bill):
    summary = billing_service.get_summary(session, bill.bill_id)
    return summary.total_amount, summary.amount_paid, summary.balance_due


# --- Generating bills -----------------------------------------------------------------


def test_create_bill_starts_pending_and_empty(session, bill, admin, member):
    assert bill.status == "pending"
    assert (bill.member_id, bill.issued_by, bill.due_date) == (member.member_id, admin.admin_id, DUE)
    assert totals(session, bill) == (0, 0, 0)


def test_create_bill_rejects_bad_input(session, admin, member):
    with pytest.raises(ValidationError, match="cannot be in the past"):
        billing_service.create_bill(
            session,
            admin_id=admin.admin_id,
            member_id=member.member_id,
            due_date=date.today() - timedelta(days=1),
        )
    with pytest.raises(ValidationError, match="does not exist"):
        billing_service.create_bill(session, admin_id=admin.admin_id, member_id=999_999, due_date=DUE)
    # A member id is not an admin id: only administrators can bill.
    with pytest.raises(ValidationError, match="Only an administrator"):
        billing_service.create_bill(session, admin_id=999_999, member_id=member.member_id, due_date=DUE)


# --- Line items ---------------------------------------------------------------------------


def test_line_items_are_numbered_per_bill_and_totalled_by_the_view(session, bill, admin, member):
    first = add_charge(session, bill, "10.00", "Locker")
    second = billing_service.add_line_item(
        session, bill.bill_id, item_type="other", description="Towels", quantity=3, unit_price="2.50"
    )
    assert (first.line_no, second.line_no) == (1, 2)
    assert second.line_total == Decimal("7.50")
    assert totals(session, bill) == (Decimal("17.50"), 0, Decimal("17.50"))

    # Line numbers restart on another bill: (bill_id, line_no) is the key.
    other = billing_service.create_bill(
        session, admin_id=admin.admin_id, member_id=member.member_id, due_date=DUE
    )
    assert add_charge(session, other).line_no == 1


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"item_type": "bribe"}, "Item type must be one of"),
        ({"description": "  "}, "Description is required"),
        ({"quantity": 0}, "at least 1"),
        ({"unit_price": "-5"}, "cannot be negative"),
        ({"unit_price": "free"}, "must be a number"),
        ({"unit_price": "1.999"}, "two decimal places"),
    ],
)
def test_add_line_item_rejects_invalid_input(session, bill, overrides, message):
    details = dict(item_type="other", description="Charge", quantity=1, unit_price="10")
    details.update(overrides)
    with pytest.raises(ValidationError, match=message):
        billing_service.add_line_item(session, bill.bill_id, **details)
    assert totals(session, bill) == (0, 0, 0)


def test_membership_item_is_priced_from_the_members_plan(session, bill):
    item = billing_service.add_membership_item(session, bill.bill_id, months=2)
    assert (item.item_type, item.quantity, item.unit_price) == ("membership", 2, Decimal("49.99"))
    assert item.description == "Standard membership (monthly fee)"
    assert totals(session, bill)[0] == Decimal("99.98")


def test_membership_item_needs_a_plan(session, admin, make_member):
    no_plan = make_member("noplan@example.com", with_plan=False)
    bill = billing_service.create_bill(
        session, admin_id=admin.admin_id, member_id=no_plan.member_id, due_date=DUE
    )
    with pytest.raises(ValidationError, match="has no membership plan"):
        billing_service.add_membership_item(session, bill.bill_id)


def test_pt_session_item_is_trainer_rate_times_duration(session, bill, member, make_pt_session, now):
    pt = make_pt_session(member, now - timedelta(days=1), minutes=90)
    item = billing_service.add_pt_session_item(session, bill.bill_id, pt.session_id)
    assert item.unit_price == Decimal("90.00")  # $60/h x 1.5 h
    assert "Sam Carter" in item.description and "(90 min)" in item.description


def test_pt_session_item_rejects_other_members_cancelled_and_repeat_billing(
    session, bill, admin, member, make_member, make_pt_session, now
):
    stranger = make_member("stranger@example.com")
    theirs = make_pt_session(stranger, now)
    with pytest.raises(ValidationError, match="has no PT session"):
        billing_service.add_pt_session_item(session, bill.bill_id, theirs.session_id)

    cancelled = make_pt_session(member, now, status="cancelled")
    with pytest.raises(ValidationError, match="cancelled session cannot be billed"):
        billing_service.add_pt_session_item(session, bill.bill_id, cancelled.session_id)

    mine = make_pt_session(member, now - timedelta(days=2))
    billing_service.add_pt_session_item(session, bill.bill_id, mine.session_id)
    mine.start_time += timedelta(days=1)
    mine.end_time += timedelta(days=1)
    second_bill = billing_service.create_bill(
        session, admin_id=admin.admin_id, member_id=member.member_id, due_date=DUE
    )
    with pytest.raises(ValidationError, match=f"already billed on bill #{bill.bill_id}"):
        billing_service.add_pt_session_item(session, second_bill.bill_id, mine.session_id)
    # Once the first bill is cancelled the session can be billed again.
    billing_service.cancel_bill(session, bill.bill_id)
    billing_service.add_pt_session_item(session, second_bill.bill_id, mine.session_id)


def test_class_item_requires_registration_and_uses_the_class_fee(
    session, bill, member, make_class, register, now
):
    group_class = make_class(now - timedelta(days=1), name="Yoga", fee="15.00")
    with pytest.raises(ValidationError, match="is not registered for class"):
        billing_service.add_class_item(session, bill.bill_id, group_class.class_id)
    register(member, group_class)
    item = billing_service.add_class_item(session, bill.bill_id, group_class.class_id)
    assert (item.item_type, item.unit_price) == ("group_class", Decimal("15.00"))


def test_class_item_rejects_renamed_duplicates_and_cancelled_classes(
    session, bill, member, make_class, register, now
):
    group_class = make_class(now + timedelta(days=1), name="Yoga")
    register(member, group_class)
    billing_service.add_class_item(session, bill.bill_id, group_class.class_id)

    group_class.name = "Pilates"
    with pytest.raises(ValidationError, match="already billed"):
        billing_service.add_class_item(session, bill.bill_id, group_class.class_id)

    group_class.status = "cancelled"
    with pytest.raises(ValidationError, match="cancelled class cannot be billed"):
        billing_service.add_class_item(session, bill.bill_id, group_class.class_id)


def test_remove_line_item(session, bill):
    add_charge(session, bill, "10.00")
    add_charge(session, bill, "5.00")
    billing_service.remove_line_item(session, bill.bill_id, 1)
    assert totals(session, bill)[0] == Decimal("5.00")
    with pytest.raises(ValidationError, match="has no line 1"):
        billing_service.remove_line_item(session, bill.bill_id, 1)


# --- Payments and the apply_payment trigger ---------------------------------------------------


def test_partial_then_full_payment_moves_status_through_the_trigger(session, bill):
    add_charge(session, bill, "100.00")

    billing_service.record_payment(session, bill.bill_id, amount="40", method="credit_card")
    assert bill.status == "partially_paid"
    assert totals(session, bill) == (100, 40, 60)

    billing_service.record_payment(session, bill.bill_id, amount="60.00", method="cash")
    assert bill.status == "paid"
    assert totals(session, bill) == (100, 100, 0)

    # The service never assigns those statuses; the database row itself changed.
    session.expire_all()
    assert session.get(Bill, bill.bill_id).status == "paid"
    assert [p.method for p in bill.payments] == ["credit_card", "cash"]


def test_exact_single_payment_marks_the_bill_paid(session, bill):
    add_charge(session, bill, "39.99")
    billing_service.record_payment(session, bill.bill_id, amount="39.99", method="e_transfer")
    assert bill.status == "paid"


@pytest.mark.parametrize(
    "amount, method, message",
    [
        ("100.01", "cash", "more than the balance due of \\$100.00"),
        ("0", "cash", "greater than zero"),
        ("-5", "cash", "greater than zero"),
        ("ten", "cash", "must be a number"),
        ("10.005", "cash", "two decimal places"),
        ("10", "bitcoin", "Payment method must be one of"),
    ],
)
def test_record_payment_rejects_invalid_payments(session, bill, amount, method, message):
    add_charge(session, bill, "100.00")
    with pytest.raises(ValidationError, match=message):
        billing_service.record_payment(session, bill.bill_id, amount=amount, method=method)
    assert bill.status == "pending"
    assert totals(session, bill) == (100, 0, 100)


def test_overpayment_across_instalments_is_rejected(session, bill):
    add_charge(session, bill, "100.00")
    billing_service.record_payment(session, bill.bill_id, amount="70", method="cash")
    with pytest.raises(ValidationError, match="more than the balance due of \\$30.00"):
        billing_service.record_payment(session, bill.bill_id, amount="30.01", method="cash")
    assert totals(session, bill) == (100, 70, 30)


def test_bills_that_cannot_be_paid(session, bill, admin, member):
    with pytest.raises(ValidationError, match="has no charges yet"):
        billing_service.record_payment(session, bill.bill_id, amount="10", method="cash")

    add_charge(session, bill, "10.00")
    billing_service.record_payment(session, bill.bill_id, amount="10", method="cash")
    with pytest.raises(ValidationError, match="already paid in full"):
        billing_service.record_payment(session, bill.bill_id, amount="1", method="cash")

    cancelled = billing_service.create_bill(
        session, admin_id=admin.admin_id, member_id=member.member_id, due_date=DUE
    )
    add_charge(session, cancelled, "10.00")
    billing_service.cancel_bill(session, cancelled.bill_id)
    with pytest.raises(ValidationError, match="is cancelled and cannot be paid"):
        billing_service.record_payment(session, cancelled.bill_id, amount="10", method="cash")

    with pytest.raises(ValidationError, match="does not exist"):
        billing_service.record_payment(session, 999_999, amount="10", method="cash")


def test_trigger_rejects_overpayment_even_when_the_service_is_bypassed(session, bill):
    """Insert a Payment row directly: the database itself must refuse it."""
    add_charge(session, bill, "100.00")
    with pytest.raises(IntegrityError, match="would exceed the total"):
        with session.begin_nested():
            session.add(Payment(bill_id=bill.bill_id, amount=Decimal("150.00"), method="cash"))
            session.flush()
    session.refresh(bill)
    assert bill.status == "pending"
    assert totals(session, bill) == (100, 0, 100)


def test_trigger_rejects_payment_on_a_cancelled_bill(session, bill):
    add_charge(session, bill, "100.00")
    billing_service.cancel_bill(session, bill.bill_id)
    with pytest.raises(IntegrityError, match="is cancelled and cannot be paid"):
        with session.begin_nested():
            session.add(Payment(bill_id=bill.bill_id, amount=Decimal("10.00"), method="cash"))
            session.flush()


def test_check_constraints_reject_bad_rows_directly(session, bill):
    add_charge(session, bill, "100.00")
    bad_rows = [
        Payment(bill_id=bill.bill_id, amount=Decimal("-1.00"), method="cash"),
        Payment(bill_id=bill.bill_id, amount=Decimal("1.00"), method="bitcoin"),
        BillItem(bill_id=bill.bill_id, line_no=99, item_type="other", description="x", quantity=0, unit_price=1),
    ]
    for row in bad_rows:
        with pytest.raises(IntegrityError):
            with session.begin_nested():
                session.add(row)
                session.flush()


# --- Line items freeze once a payment exists ------------------------------------------------------


def test_line_items_are_frozen_after_the_first_payment(session, bill):
    add_charge(session, bill, "100.00")
    billing_service.record_payment(session, bill.bill_id, amount="10", method="cash")
    with pytest.raises(ValidationError, match="partially paid; its line items can no longer be changed"):
        add_charge(session, bill, "5.00")
    with pytest.raises(ValidationError, match="can no longer be changed"):
        billing_service.remove_line_item(session, bill.bill_id, 1)
    assert totals(session, bill) == (100, 10, 90)


def test_trigger_freezes_line_items_even_when_the_service_is_bypassed(session, bill):
    add_charge(session, bill, "100.00")
    billing_service.record_payment(session, bill.bill_id, amount="100", method="cash")
    with pytest.raises(IntegrityError, match="line items can no longer be changed"):
        with session.begin_nested():
            session.add(
                BillItem(bill_id=bill.bill_id, line_no=2, item_type="other", description="Late add", unit_price=Decimal("5.00"))
            )
            session.flush()
    assert totals(session, bill) == (100, 100, 0)


# --- Cancelling ------------------------------------------------------------------------------------


def test_cancel_only_before_any_payment(session, bill, admin, member):
    add_charge(session, bill, "100.00")
    billing_service.cancel_bill(session, bill.bill_id)
    assert bill.status == "cancelled"
    with pytest.raises(ValidationError, match="already cancelled"):
        billing_service.cancel_bill(session, bill.bill_id)

    paid = billing_service.create_bill(
        session, admin_id=admin.admin_id, member_id=member.member_id, due_date=DUE
    )
    add_charge(session, paid, "100.00")
    billing_service.record_payment(session, paid.bill_id, amount="1", method="cash")
    with pytest.raises(ValidationError, match="has payments recorded"):
        billing_service.cancel_bill(session, paid.bill_id)
    assert paid.status == "partially_paid"


def test_cancel_rechecks_bill_status_after_payment_trigger(session, bill):
    add_charge(session, bill)
    assert billing_service.check_cancellable(session, bill.bill_id).status == "pending"

    session.add(Payment(bill_id=bill.bill_id, amount=Decimal("100.00"), method="cash"))
    session.flush()
    assert bill.status == "pending"  # The trigger did not update the loaded object.

    with pytest.raises(ValidationError, match="has payments recorded"):
        billing_service.cancel_bill(session, bill.bill_id)
    assert bill.status == "paid"
    assert totals(session, bill) == (100, 100, 0)


# --- Listing and reporting --------------------------------------------------------------------------


def test_list_bills_filters_by_status_and_member(session, admin, member, make_member):
    other = make_member("other@example.com", first_name="Amira", last_name="Khan")

    def new_bill(owner, amount):
        bill = billing_service.create_bill(
            session, admin_id=admin.admin_id, member_id=owner.member_id, due_date=DUE
        )
        add_charge(session, bill, amount)
        return bill

    pending = new_bill(member, "10.00")
    paid = new_bill(member, "20.00")
    billing_service.record_payment(session, paid.bill_id, amount="20", method="cash")
    theirs = new_bill(other, "30.00")

    everything = billing_service.list_bills(session)
    assert [s.bill_id for s, _ in everything] == [pending.bill_id, paid.bill_id, theirs.bill_id]
    assert [m.last_name for _, m in everything] == ["Lee", "Lee", "Khan"]

    assert [s.bill_id for s, _ in billing_service.list_bills(session, status="paid")] == [paid.bill_id]
    assert [s.bill_id for s, _ in billing_service.list_bills(session, member_id=other.member_id)] == [theirs.bill_id]
    with pytest.raises(ValidationError, match="Status must be one of"):
        billing_service.list_bills(session, status="lost")


def test_financial_report(session, admin, member):
    def new_bill(amount, due=DUE):
        bill = Bill(member_id=member.member_id, issued_by=admin.admin_id, due_date=due)
        session.add(bill)
        session.flush()
        add_charge(session, bill, amount)
        return bill

    paid = new_bill("100.00")
    billing_service.record_payment(session, paid.bill_id, amount="100", method="cash")
    part = new_bill("80.00")
    billing_service.record_payment(session, part.bill_id, amount="30", method="credit_card")
    new_bill("50.00", due=date.today() - timedelta(days=5))  # unpaid and overdue
    billing_service.cancel_bill(session, new_bill("999.00").bill_id)

    report = billing_service.financial_report(session)
    assert report.total_billed == Decimal("230.00")  # cancelled bill excluded
    assert report.total_collected == Decimal("130.00")
    assert report.outstanding == Decimal("100.00")  # 50 + 50
    assert report.overdue == Decimal("50.00")
    assert report.bills_by_status == {"cancelled": 1, "paid": 1, "partially_paid": 1, "pending": 1}
    assert report.collected_by_method == {"cash": Decimal("100.00"), "credit_card": Decimal("30.00")}


def test_financial_report_on_an_empty_database(session):
    report = billing_service.financial_report(session)
    assert (report.total_billed, report.total_collected, report.outstanding, report.overdue) == (0, 0, 0, 0)
    assert report.bills_by_status == {} and report.collected_by_method == {}
