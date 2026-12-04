"""Database objects the ORM cannot express as classes: views and triggers.

An ORM maps tables to classes, but it has no construct for a view definition
or a PL/pgSQL trigger function. These are therefore kept here as SQL and
attached to the schema through SQLAlchemy metadata events, so that
Base.metadata.create_all() still builds the complete database in one call.
This is the only raw SQL in the project.
"""

from sqlalchemy import event

from models.base import Base

# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

# Latest reading of every metric for every member. DISTINCT ON keeps the first
# row of each (member, metric) group, and the ORDER BY makes that the newest.
MEMBER_LATEST_METRIC_VIEW = """
CREATE OR REPLACE VIEW member_latest_metric AS
SELECT DISTINCT ON (hm.member_id, hm.metric_type_id)
       hm.member_id,
       hm.metric_type_id,
       mt.name  AS metric_name,
       mt.unit,
       hm.value,
       hm.recorded_at
FROM health_metric hm
JOIN metric_type mt ON mt.metric_type_id = hm.metric_type_id
ORDER BY hm.member_id, hm.metric_type_id, hm.recorded_at DESC
"""

# Bill totals. Items and payments are aggregated separately before joining,
# otherwise a bill with 2 items and 2 payments would count each amount twice.
BILL_SUMMARY_VIEW = """
CREATE OR REPLACE VIEW bill_summary AS
SELECT b.bill_id,
       b.member_id,
       b.status,
       b.issued_at,
       b.due_date,
       COALESCE(i.total, 0)                        AS total_amount,
       COALESCE(p.paid, 0)                         AS amount_paid,
       COALESCE(i.total, 0) - COALESCE(p.paid, 0)  AS balance_due
FROM bill b
LEFT JOIN (SELECT bill_id, SUM(quantity * unit_price) AS total
           FROM bill_item GROUP BY bill_id) i ON i.bill_id = b.bill_id
LEFT JOIN (SELECT bill_id, SUM(amount) AS paid
           FROM payment GROUP BY bill_id) p ON p.bill_id = b.bill_id
"""

# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------

# Runs after every payment insert. Rejects payments on cancelled bills and
# payments that exceed the bill total, then sets the bill status.
APPLY_PAYMENT_FUNCTION = """
CREATE OR REPLACE FUNCTION apply_payment() RETURNS trigger AS $$
DECLARE
    v_status bill.status%TYPE;
    v_total  NUMERIC;
    v_paid   NUMERIC;
BEGIN
    -- Serialize changes without blocking foreign keys that reference the bill.
    SELECT status INTO v_status FROM bill WHERE bill_id = NEW.bill_id FOR NO KEY UPDATE;

    IF v_status = 'cancelled' THEN
        RAISE EXCEPTION 'Bill % is cancelled and cannot be paid', NEW.bill_id
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT COALESCE(SUM(quantity * unit_price), 0) INTO v_total
    FROM bill_item WHERE bill_id = NEW.bill_id;

    -- AFTER trigger: this sum already includes the new payment.
    SELECT COALESCE(SUM(amount), 0) INTO v_paid
    FROM payment WHERE bill_id = NEW.bill_id;

    IF v_paid > v_total THEN
        RAISE EXCEPTION 'Payments of % would exceed the total of % on bill %',
            v_paid, v_total, NEW.bill_id
            USING ERRCODE = 'check_violation';
    END IF;

    UPDATE bill
    SET status = CASE WHEN v_paid = v_total THEN 'paid' ELSE 'partially_paid' END
    WHERE bill_id = NEW.bill_id;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

APPLY_PAYMENT_TRIGGER = """
CREATE OR REPLACE TRIGGER trg_payment_apply
AFTER INSERT ON payment
FOR EACH ROW EXECUTE FUNCTION apply_payment()
"""

# Line items are frozen once a bill is no longer pending. Without this, adding
# an item to a paid bill would leave its status wrong.
BILL_ITEM_GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION bill_item_guard() RETURNS trigger AS $$
DECLARE
    v_bill_id bill.bill_id%TYPE;
    v_status  bill.status%TYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        v_bill_id := OLD.bill_id;
    ELSE
        v_bill_id := NEW.bill_id;
    END IF;

    SELECT status INTO v_status FROM bill WHERE bill_id = v_bill_id FOR NO KEY UPDATE;

    IF v_status <> 'pending' THEN
        RAISE EXCEPTION 'Bill % is %: its line items can no longer be changed',
            v_bill_id, v_status
            USING ERRCODE = 'check_violation';
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

BILL_ITEM_GUARD_TRIGGER = """
CREATE OR REPLACE TRIGGER trg_bill_item_guard
BEFORE INSERT OR UPDATE OR DELETE ON bill_item
FOR EACH ROW EXECUTE FUNCTION bill_item_guard()
"""

CREATE_STATEMENTS = (
    MEMBER_LATEST_METRIC_VIEW,
    BILL_SUMMARY_VIEW,
    APPLY_PAYMENT_FUNCTION,
    APPLY_PAYMENT_TRIGGER,
    BILL_ITEM_GUARD_FUNCTION,
    BILL_ITEM_GUARD_TRIGGER,
)

DROP_VIEWS = "DROP VIEW IF EXISTS bill_summary, member_latest_metric"
DROP_FUNCTIONS = (
    "DROP FUNCTION IF EXISTS apply_payment() CASCADE",
    "DROP FUNCTION IF EXISTS bill_item_guard() CASCADE",
)


@event.listens_for(Base.metadata, "after_create")
def _create_views_and_triggers(target, connection, **kw):
    """Install or refresh the objects on every metadata create_all() run."""
    for statement in CREATE_STATEMENTS:
        # The driver reads % as a parameter marker, so literal % signs
        # (bill.status%TYPE, RAISE '... % ...') are doubled on the way through.
        connection.exec_driver_sql(statement.replace("%", "%%"))


@event.listens_for(Base.metadata, "before_drop")
def _drop_views(target, connection, **kw):
    """Views depend on the tables, so they go first."""
    connection.exec_driver_sql(DROP_VIEWS)


@event.listens_for(Base.metadata, "after_drop")
def _drop_functions(target, connection, **kw):
    for statement in DROP_FUNCTIONS:
        connection.exec_driver_sql(statement)
