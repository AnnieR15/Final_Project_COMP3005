# Health and Fitness Club Management System

COMP 3005 final project. A PostgreSQL-backed club management system with three
roles (member, trainer, admin), built with **Python and the SQLAlchemy ORM**.

**Demo video:** _TODO: add the unlisted YouTube/Vimeo link here before submitting._

## What is implemented

| # | Operation | Role | Status |
|---|-----------|------|--------|
| 1 | User Registration | Member | done |
| 2 | Profile Management (details and fitness goals) | Member | done |
| 3 | Health History | Member | done |
| 4 | Dashboard | Member | done |
| 5 | Billing & Payment | Admin | done |
| 6 | Set Availability | Trainer | to do (Person B) |
| 7 | Schedule View | Trainer | to do (Person B) |
| 8 | Class Management (with room booking) | Admin | to do (Person B) |
| 9 | PT Session Scheduling | Member | to do (Person B) |
| 10 | Group Class Registration | Member | to do (Person B) |

Database features: 15 tables, 2 views (`member_latest_metric`, `bill_summary`),
2 triggers (`trg_payment_apply`, `trg_bill_item_guard`), a partial unique index
(`uq_fitness_goal_one_active_per_metric`), plus CHECK, UNIQUE and foreign key
constraints throughout. _TODO (Person B): the explicit index for scheduling lookups._

## Project layout

```
models/              ORM entity classes (this is the schema; there is no DDL.sql)
  base.py              declarative Base and constraint naming
  member.py            Member, MembershipPlan
  health.py            MetricType, HealthMetric, FitnessGoal
  billing.py           Bill, BillItem (weak entity), Payment
  staff.py             AdminStaff
  scheduling.py        Trainer, TrainerAvailability, Room, GroupClass,
                       ClassRegistration, PTSession
  views.py             read-only classes mapped onto the two views
  db_objects.py        view and trigger definitions, attached to table creation
app/
  db.py                database connection: engine, sessions, transactions
  init_db.py           creates the tables, views and triggers from the classes
  seed.py              sample data, inserted through the ORM (there is no DML.sql)
  security.py          password hashing
  main.py              entry point
  services/            business rules and every database query, one module per area
  cli/                 text menus, one module per role
tests/               pytest suite (runs against a separate test database)
docs/
  ERD.pdf              ER diagram, relational mapping, normalization, ORM notes
  er_diagram.svg       the ER diagram on its own (opens in any browser; good for the video)
  report_source.html   the written sections of ERD.pdf; edit this, not ERD.html
  build_docs.py        rebuilds er_diagram.svg, ERD.html and ERD.pdf:  python docs/build_docs.py
docker-compose.yml   PostgreSQL 16 for local development
```

## How to run

Requirements: Python 3.10 or newer, and either Docker or a local PostgreSQL 14+.

```bash
# 1. Start PostgreSQL (listens on localhost:5433)
docker compose up -d

# 2. Install the Python packages
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 3. Create the schema and load the sample data, both through the ORM
python -m app.init_db --reset --seed

# 4. Start the application
python -m app.main
```

Not using Docker? Create a database yourself and point the app at it:

```bash
# PowerShell:  $env:DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/DBNAME"
export DATABASE_URL="postgresql+psycopg://USER:PASSWORD@localhost:5432/DBNAME"
```

### Demo logins

| Role | Email | Password |
|------|-------|----------|
| Member | `jordan.lee@example.com` (also `amira.khan`, `chris.okafor`, `taylor.brooks`, `sofia.rossi`) | `member123` |
| Trainer | `sam.trainer@example.com` (also `lena`, `diego`, `mei`) | `trainer123` |
| Admin | `alice.admin@example.com` (also `omar`, `priya`) | `admin123` |

`sofia.rossi` has no activity at all, which shows the dashboard's empty states.
The sample classes and sessions are dated relative to today, so re-run step 3
before recording the demo.

### Seeing the SQL the ORM generates

```bash
# PowerShell:  $env:SQL_ECHO = "1"; python -m app.main
SQL_ECHO=1 python -m app.main
```

### Tests

```bash
python -m pytest
```

The tests create and use a separate database, `fitness_club_test`, on the same
server, and roll back after every test (set `TEST_DATABASE_URL` to use another
server). They cover the success and failure
cases of operations 1 to 5, and they insert rows directly to prove that the
constraints and triggers hold even when the application checks are bypassed.

## Conventions

- **ORM only.** All reads and writes go through SQLAlchemy sessions. The only
  SQL in the project is the view and trigger definitions in `models/db_objects.py`,
  which an ORM cannot express.
- **Services hold the rules.** A service function takes a `Session`, raises
  `ValidationError` with a user-readable message when a rule is broken, and never
  commits. Menus wrap each action in `session_scope()`, which commits on success
  and rolls back on any error.
- **Times** are stored with a time zone (`timestamptz`) and shown in local time.
- **Role separation.** Each role logs in against its own table and gets its own
  menu. Member actions always receive the logged-in member's id, so a member can
  only read and change their own data.
