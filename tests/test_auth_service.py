"""Login and role separation."""

import pytest

from app.security import hash_password, verify_password
from app.services import auth_service
from app.services.errors import ValidationError


def test_each_role_logs_in_against_its_own_table(session, member, trainer, admin):
    assert auth_service.authenticate(session, "member", member.email, "member123") is member
    assert auth_service.authenticate(session, "trainer", trainer.email, "trainer123") is trainer
    assert auth_service.authenticate(session, "admin", admin.email, "admin123") is admin


def test_email_is_matched_case_insensitively(session, member):
    assert auth_service.authenticate(session, "member", "  JORDAN.LEE@Example.com ", "member123") is member


@pytest.mark.parametrize(
    "role, email, password",
    [
        ("member", "jordan.lee@example.com", "wrong-password"),
        ("member", "nobody@example.com", "member123"),
        ("member", "jordan.lee@example.com", ""),
        # Valid member credentials do not open the admin or trainer side.
        ("admin", "jordan.lee@example.com", "member123"),
        ("trainer", "jordan.lee@example.com", "member123"),
        # ...and an admin cannot log in as a member.
        ("member", "alice.admin@example.com", "admin123"),
    ],
)
def test_login_failures_all_give_the_same_message(session, member, admin, role, email, password):
    with pytest.raises(ValidationError, match="^Incorrect email or password.$"):
        auth_service.authenticate(session, role, email, password)


def test_password_hashes_are_salted(session):
    first, second = hash_password("member123"), hash_password("member123")
    assert first != second
    assert verify_password("member123", first) and verify_password("member123", second)
    assert not verify_password("member124", first)
    assert not verify_password("member123", "not-a-valid-hash")
