# Health and Fitness Club Management System

COMP 3005 final project. A PostgreSQL-backed club management system with three
roles (member, trainer, admin), built with **Python and the SQLAlchemy ORM**.

demo video: https://youtu.be/s44KPwA5hJk

## Application operations

| # | Operation | Role | What it does |
|---|-----------|------|--------------|
| 1 | User Registration | Member | Create an account with a unique email and personal details. |
| 2 | Profile Management | Member | Update personal details, membership plan, and fitness goals. |
| 3 | Health History | Member | Log time-stamped metrics and filter past readings. |
| 4 | Dashboard | Member | See the latest metrics, active goals, class history, upcoming bookings, and balance due. |
| 5 | Billing & Payment | Admin | Create bills and line items, record simulated payments, and view financial reports. |
| 6 | Set Availability | Trainer | Add, edit, and remove weekly or date-specific availability windows. |
| 7 | Schedule View | Trainer | View assigned personal training sessions and group classes in time order. |
| 8 | Class Management | Admin | Create, update, and cancel classes with trainer, room, capacity, and fee. |
| 9 | PT Session Scheduling | Member | Book, reschedule, and cancel personal training sessions. |
| 10 | Group Class Registration | Member | Browse scheduled classes, check remaining spots, and register. |

Bookings require an available trainer and a free room. The scheduler also
checks member conflicts across classes and personal training, prevents classes
from exceeding capacity, and preserves registrations when an admin updates a class.

The database has 15 tables, two views (`member_latest_metric`, `bill_summary`),
two triggers (`trg_payment_apply`, `trg_bill_item_guard`), and indexes for
schedule lookups and uniqueness rules. Its CHECK, UNIQUE, and foreign key
constraints are documented in [the database report](docs/ERD.pdf).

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
  er_diagram.svg       the standalone ER diagram
  report_source.html   the written sections of ERD.pdf; edit this, not ERD.html
  build_docs.py        rebuilds er_diagram.svg, ERD.html and ERD.pdf:  python docs/build_docs.py
docker-compose.yml   PostgreSQL 16 for local development
```

## How to run

Requirements: Python 3.10 or newer, and either Docker or a local PostgreSQL 14+.

```powershell
# 1. Start PostgreSQL (listens on localhost:5433)
docker compose up -d --wait

# 2. Install the Python packages
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# 3. Create the schema and load the sample data, both through the ORM
python -m app.init_db --seed

# 4. Start the application
python -m app.main
```

On macOS or Linux, activate the environment with `source .venv/bin/activate`.

With a local PostgreSQL installation, create a database and set `DATABASE_URL`
before running `app.init_db`.

```bash
# PowerShell:  $env:DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/DBNAME"
export DATABASE_URL="postgresql+psycopg://USER:PASSWORD@localhost:5432/DBNAME"
```

### Sample accounts

| Role | Email | Password |
|------|-------|----------|
| Member | `jordan.lee@example.com`, `sofia.rossi@example.com` | `member123` |
| Trainer | `sam.trainer@example.com`, `lena.trainer@example.com` | `trainer123` |
| Admin | `alice.admin@example.com` | `admin123` |

Sofia's account shows the dashboard's empty states. Sample classes and sessions
are dated relative to the day the sample data is loaded. Use
`python -m app.init_db --reset --seed` to replace all data in the configured database.
To add newly defined indexes to an existing schema, run `python -m app.init_db`.

### Seeing the SQL the ORM generates

```bash
# PowerShell:  $env:SQL_ECHO = "1"; python -m app.main
SQL_ECHO=1 python -m app.main
```

### Tests

```bash
python -m pytest
```

The tests create and reset a separate PostgreSQL database, `fitness_club_test`,
and roll back after each test. Set `TEST_DATABASE_URL` to use a different
dedicated test database. The suite covers authentication, member workflows,
scheduling conflicts, capacity, and the billing constraints and triggers.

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
