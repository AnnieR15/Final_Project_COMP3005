"""Business logic. Each function takes an ORM Session, enforces the rules for
one operation and raises ValidationError when a rule is broken. Services never
commit: the caller's session_scope() decides when the transaction ends."""
