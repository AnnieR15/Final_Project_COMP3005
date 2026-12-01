"""Admin operation 5: Billing & Payment screens."""

from datetime import date, timedelta

from app.cli import ui
from app.db import session_scope
from app.services import billing_service, member_service
from app.services.errors import ValidationError
from models import BILL_STATUSES, PAYMENT_METHODS, Member


def billing_menu(admin_id: int) -> None:
    ui.run_menu(
        "Billing and payments",
        [
            ("Create a bill", lambda: create_bill(admin_id)),
            ("Add a line item to a bill", add_item),
            ("Record a payment", record_payment),
            ("View a bill", view_bill),
            ("List bills", list_bills),
            ("Cancel a bill", cancel_bill),
            ("Financial report", financial_report),
        ],
    )


# ---------------------------------------------------------------------------
# Shared pieces
# ---------------------------------------------------------------------------


def _label(text: str) -> str:
    """'partially_paid' -> 'partially paid'."""
    return text.replace("_", " ")


def _pick_member(session) -> Member:
    term = ui.ask("Member name or email")
    matches = member_service.search_members(session, term)
    if not matches:
        raise ValidationError(f"No member matches '{term}'.")
    if len(matches) == 1:
        return matches[0]
    member_id = ui.ask_choice(
        f"{len(matches)} members match",
        [(m.member_id, f"{m.full_name} <{m.email}>") for m in matches[:10]],
    )
    return next(m for m in matches if m.member_id == member_id)


def _print_bill(session, bill_id: int) -> None:
    bill = billing_service.get_bill(session, bill_id)
    summary = billing_service.get_summary(session, bill_id)

    ui.section(f"Bill #{bill.bill_id} - {bill.member.full_name} <{bill.member.email}>")
    overdue = bill.status in billing_service.OPEN_STATUSES and bill.due_date < date.today()
    ui.info(
        f"Issued {bill.issued_at.astimezone():%Y-%m-%d} by {bill.issuer.full_name}"
        f"   Due {bill.due_date}{' (OVERDUE)' if overdue else ''}"
        f"   Status: {_label(bill.status).upper()}"
    )
    print()
    ui.table(
        ["Line", "Type", "Description", "Qty", "Unit price", "Line total"],
        [
            (
                item.line_no,
                _label(item.item_type),
                item.description,
                item.quantity,
                ui.fmt_money(item.unit_price),
                ui.fmt_money(item.line_total),
            )
            for item in bill.items
        ],
        empty="No line items yet.",
    )
    print()
    ui.info(
        f"Total {ui.fmt_money(summary.total_amount)}   "
        f"Paid {ui.fmt_money(summary.amount_paid)}   "
        f"Balance due {ui.fmt_money(summary.balance_due)}"
    )
    if bill.payments:
        print()
        ui.table(
            ["Payment", "Received", "Method", "Amount"],
            [
                (p.payment_id, ui.fmt_dt(p.paid_at), _label(p.method), ui.fmt_money(p.amount))
                for p in bill.payments
            ],
        )


def _print_bill_list(rows) -> None:
    today = date.today()
    ui.table(
        ["Bill", "Member", "Due", "Total", "Paid", "Balance", "Status"],
        [
            (
                summary.bill_id,
                member.full_name,
                summary.due_date,
                ui.fmt_money(summary.total_amount),
                ui.fmt_money(summary.amount_paid),
                ui.fmt_money(summary.balance_due),
                _label(summary.status)
                + (
                    " (overdue)"
                    if summary.status in billing_service.OPEN_STATUSES and summary.due_date < today
                    else ""
                ),
            )
            for summary, member in rows
        ],
        empty="No bills match.",
    )


def _ask_bill_id() -> int:
    return ui.ask_int("Bill number", minimum=1)


def _add_item_interactive(session, bill_id: int) -> None:
    bill = billing_service.get_bill(session, bill_id)
    kind = ui.ask_choice(
        "Line item type",
        [
            ("membership", "Membership fee (priced from the member's plan)"),
            ("pt_session", "Personal training session (trainer's hourly rate)"),
            ("group_class", "Group class (class fee)"),
            ("other", "Other charge (enter the price)"),
        ],
    )
    if kind == "membership":
        months = ui.ask_int("Number of months", default=1, minimum=1)
        item = billing_service.add_membership_item(session, bill_id, months)
    elif kind == "pt_session":
        sessions = billing_service.billable_sessions(session, bill.member_id)
        if not sessions:
            raise ValidationError(f"{bill.member.full_name} has no personal training sessions.")
        session_id = ui.ask_choice(
            "Which session",
            [
                (
                    s.session_id,
                    f"{ui.fmt_range(s.start_time, s.end_time)} with {s.trainer.full_name} ({s.status})",
                )
                for s in sessions
            ],
        )
        item = billing_service.add_pt_session_item(session, bill_id, session_id)
    elif kind == "group_class":
        classes = billing_service.billable_classes(session, bill.member_id)
        if not classes:
            raise ValidationError(f"{bill.member.full_name} is not registered for any class.")
        class_id = ui.ask_choice(
            "Which class",
            [
                (c.class_id, f"{ui.fmt_range(c.start_time, c.end_time)} {c.name} ({ui.fmt_money(c.fee)})")
                for c in classes
            ],
        )
        item = billing_service.add_class_item(session, bill_id, class_id)
    else:
        description = ui.ask("Description")
        quantity = ui.ask_int("Quantity", default=1, minimum=1)
        unit_price = ui.ask_decimal(
            "Unit price ($)", validate=lambda v: billing_service.to_money(v, "Unit price")
        )
        item = billing_service.add_line_item(
            session,
            bill_id,
            item_type="other",
            description=description,
            quantity=quantity,
            unit_price=unit_price,
        )
    ui.success(
        f"Line {item.line_no} added: {item.description} "
        f"({item.quantity} x {ui.fmt_money(item.unit_price)} = {ui.fmt_money(item.line_total)})."
    )


# ---------------------------------------------------------------------------
# Menu actions
# ---------------------------------------------------------------------------


def create_bill(admin_id: int) -> None:
    ui.heading("Create a bill")
    with session_scope() as session:
        member = _pick_member(session)
        plan = member.plan.name if member.plan else "no plan"
        ui.info(f"Billing {member.full_name} <{member.email}> ({plan}).")
        due_date = ui.ask_date("Due date", default=date.today() + timedelta(days=14))
        bill = billing_service.create_bill(
            session, admin_id=admin_id, member_id=member.member_id, due_date=due_date
        )
        ui.success(f"Bill #{bill.bill_id} created for {member.full_name}.")

        while ui.confirm("Add a line item?", default=True):
            try:
                _add_item_interactive(session, bill.bill_id)
            except ValidationError as exc:
                ui.error(str(exc))
            except ui.Cancelled:
                break  # keep the bill and the items added so far
        _print_bill(session, bill.bill_id)


def add_item() -> None:
    ui.heading("Add a line item")
    with session_scope() as session:
        bill_id = _ask_bill_id()
        billing_service.check_editable(session, bill_id)  # fail before asking more
        _add_item_interactive(session, bill_id)
        _print_bill(session, bill_id)


def record_payment() -> None:
    ui.heading("Record a payment")
    with session_scope() as session:
        open_bills = billing_service.list_bills(session, status="pending")
        open_bills += billing_service.list_bills(session, status="partially_paid")
        ui.section("Bills awaiting payment")
        _print_bill_list(sorted(open_bills, key=lambda row: row[0].bill_id))
        print()

        bill_id = _ask_bill_id()
        summary = billing_service.check_payable(session, bill_id)
        ui.info(
            f"Bill #{bill_id}: total {ui.fmt_money(summary.total_amount)}, "
            f"paid {ui.fmt_money(summary.amount_paid)}, "
            f"balance due {ui.fmt_money(summary.balance_due)}, status {_label(summary.status)}."
        )
        amount = ui.ask_decimal(
            "Payment amount ($)",
            default=summary.balance_due,
            validate=lambda v: billing_service.check_payment_amount(summary, v),
        )
        method = ui.ask_choice("Payment method", [(m, _label(m).title()) for m in PAYMENT_METHODS])

        payment = billing_service.record_payment(session, bill_id, amount=amount, method=method)
        after = billing_service.get_summary(session, bill_id)
        message = (
            f"Payment #{payment.payment_id} of {ui.fmt_money(payment.amount)} recorded. "
            f"Bill #{bill_id} is now {_label(after.status).upper()} "
            f"(balance due {ui.fmt_money(after.balance_due)})."
        )
    ui.success(message)


def view_bill() -> None:
    ui.heading("View a bill")
    with session_scope() as session:
        _print_bill(session, _ask_bill_id())


def list_bills() -> None:
    ui.heading("List bills")
    status = ui.ask_choice(
        "Show", [("", "All bills")] + [(s, _label(s).title()) for s in BILL_STATUSES]
    )
    with session_scope() as session:
        print()
        _print_bill_list(billing_service.list_bills(session, status=status or None))


def cancel_bill() -> None:
    ui.heading("Cancel a bill")
    with session_scope() as session:
        bill_id = _ask_bill_id()
        billing_service.check_cancellable(session, bill_id)  # fail before asking more
        _print_bill(session, bill_id)
        if not ui.confirm(f"Cancel bill #{bill_id}?"):
            raise ui.Cancelled()
        billing_service.cancel_bill(session, bill_id)
    ui.success(f"Bill #{bill_id} cancelled.")


def financial_report() -> None:
    ui.heading("Financial report")
    with session_scope() as session:
        report = billing_service.financial_report(session)
    ui.table(
        ["Measure", "Amount"],
        [
            ("Total billed (excluding cancelled)", ui.fmt_money(report.total_billed)),
            ("Total collected", ui.fmt_money(report.total_collected)),
            ("Outstanding on open bills", ui.fmt_money(report.outstanding)),
            ("  of which overdue", ui.fmt_money(report.overdue)),
        ],
    )
    ui.section("Bills by status")
    ui.table(
        ["Status", "Bills"],
        [(_label(status), count) for status, count in report.bills_by_status.items()],
        empty="No bills yet.",
    )
    ui.section("Collected by payment method")
    ui.table(
        ["Method", "Collected"],
        [(_label(m), ui.fmt_money(total)) for m, total in report.collected_by_method.items()],
        empty="No payments yet.",
    )
