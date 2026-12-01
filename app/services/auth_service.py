"""Login for the three roles."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.security import verify_password
from app.services.errors import ValidationError
from models import AdminStaff, Member, Trainer

# Each role logs in against its own table, which keeps the roles separate.
ROLE_MODELS = {"member": Member, "trainer": Trainer, "admin": AdminStaff}


def authenticate(session: Session, role: str, email: str, password: str):
    """Return the Member, Trainer or AdminStaff for these credentials."""
    model = ROLE_MODELS[role]
    user = session.execute(
        select(model).where(model.email == (email or "").strip().lower())
    ).scalar_one_or_none()
    # Same message for "no such account" and "wrong password", so the login
    # screen does not reveal which emails are registered.
    if user is None or not verify_password(password or "", user.password_hash):
        raise ValidationError("Incorrect email or password.")
    return user
