"""Billing entities: Bill, BillItem (weak entity) and Payment."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import Base

BILL_STATUSES = ("pending", "partially_paid", "paid", "cancelled")
ITEM_TYPES = ("membership", "pt_session", "group_class", "other")
PAYMENT_METHODS = ("cash", "credit_card", "debit_card", "e_transfer")


class Bill(Base):
    """An invoice issued to a member by an admin.

    The total is not stored: it is the sum of the line items, exposed through
    the bill_summary view. `status` is kept in step with payments by the
    apply_payment trigger (see models/db_objects.py).
    """

    __tablename__ = "bill"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'partially_paid', 'paid', 'cancelled')",
            name="status_valid",
        ),
    )

    bill_id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(
        ForeignKey("member.member_id", ondelete="RESTRICT")
    )
    issued_by: Mapped[int] = mapped_column(
        ForeignKey("admin_staff.admin_id", ondelete="RESTRICT")
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        String(15), default="pending", server_default="pending"
    )

    member: Mapped["Member"] = relationship(back_populates="bills")
    issuer: Mapped["AdminStaff"] = relationship(back_populates="bills_issued")
    # One bill : many line items. Items cannot exist without their bill.
    items: Mapped[list["BillItem"]] = relationship(
        back_populates="bill",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BillItem.line_no",
    )
    # One bill : many payments (a bill can be paid in instalments).
    payments: Mapped[list["Payment"]] = relationship(
        back_populates="bill", order_by="Payment.payment_id"
    )

    def __repr__(self) -> str:
        return f"<Bill {self.bill_id} member={self.member_id} {self.status}>"


class BillItem(Base):
    """A line on a bill. Weak entity: identified by its bill plus a line number."""

    __tablename__ = "bill_item"
    __table_args__ = (
        CheckConstraint(
            "item_type IN ('membership', 'pt_session', 'group_class', 'other')",
            name="item_type_valid",
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
    )

    bill_id: Mapped[int] = mapped_column(
        ForeignKey("bill.bill_id", ondelete="CASCADE"), primary_key=True
    )
    line_no: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    item_type: Mapped[str] = mapped_column(String(15))
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(default=1)
    # Price at the time of billing; later price changes must not alter old bills.
    unit_price: Mapped[Decimal] = mapped_column(Numeric(8, 2))

    bill: Mapped["Bill"] = relationship(back_populates="items")

    @property
    def line_total(self) -> Decimal:
        return self.quantity * self.unit_price

    def __repr__(self) -> str:
        return f"<BillItem bill={self.bill_id} line={self.line_no} {self.description!r}>"


class Payment(Base):
    """A (simulated) payment against a bill."""

    __tablename__ = "payment"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint(
            "method IN ('cash', 'credit_card', 'debit_card', 'e_transfer')",
            name="method_valid",
        ),
    )

    payment_id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(
        ForeignKey("bill.bill_id", ondelete="RESTRICT")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    method: Mapped[str] = mapped_column(String(15))
    paid_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    bill: Mapped["Bill"] = relationship(back_populates="payments")

    def __repr__(self) -> str:
        return f"<Payment {self.payment_id} bill={self.bill_id} ${self.amount}>"
