"""AdminStaff entity."""

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.base import Base


class AdminStaff(Base):
    """An administrator. Issues bills and manages the class schedule."""

    __tablename__ = "admin_staff"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
    )

    admin_id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(50))
    last_name: Mapped[str] = mapped_column(String(50))
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))

    # One admin : many bills issued
    bills_issued: Mapped[list["Bill"]] = relationship(back_populates="issuer")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    def __repr__(self) -> str:
        return f"<AdminStaff {self.admin_id} {self.email}>"
