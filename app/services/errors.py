"""Errors shared by every service."""

from sqlalchemy.exc import DBAPIError


class ValidationError(Exception):
    """A business rule was broken. The message is written for the end user;
    menus catch this and print it."""


# Friendly wording for constraints the database enforces. Services check these
# rules themselves first; this is for the cases only the database can catch
# (for example two people registering the same email at the same moment).
CONSTRAINT_MESSAGES = {
    "uq_member_email": "An account with that email already exists.",
    "ck_member_dob_in_past": "Date of birth must be in the past.",
    "ck_member_gender_valid": "That gender option is not recognised.",
    "uq_fitness_goal_one_active_per_metric": "There is already an active goal for that metric.",
    "ck_fitness_goal_target_differs_from_start": "The target must differ from the starting value.",
    "uq_health_metric_reading": "That reading has already been recorded.",
    "ck_health_metric_value_positive": "A measurement must be greater than zero.",
    "ck_payment_amount_positive": "A payment must be greater than zero.",
    "ck_bill_item_quantity_positive": "Quantity must be at least 1.",
    "ck_bill_item_unit_price_non_negative": "Unit price cannot be negative.",
}


def explain_db_error(exc: DBAPIError) -> str:
    """Turn a database error into a sentence a user can act on."""
    diag = getattr(exc.orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint in CONSTRAINT_MESSAGES:
        return CONSTRAINT_MESSAGES[constraint]
    # Errors raised by our triggers carry their own readable message.
    message = getattr(diag, "message_primary", None)
    if message:
        return f"{message}."
    return "The database rejected this change."
