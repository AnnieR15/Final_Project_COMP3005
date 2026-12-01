"""Declarative base shared by every ORM entity class."""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Predictable constraint names (uq_member_email, ck_payment_amount_positive, ...)
# so the application can tell which rule a database error came from.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Every entity class inherits from this; Base.metadata holds the whole schema."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
