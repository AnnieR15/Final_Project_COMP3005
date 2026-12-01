"""Member menu. A member only ever sees and changes their own data: every
action here passes the logged-in member's id to the service layer."""

from app.cli import scheduling_menu, ui
from app.db import session_scope
from app.services import member_service
from app.services.errors import ValidationError
from models import GENDERS


def member_menu(member_id: int, name: str) -> None:
    def title() -> str:
        # Looked up each time, so a name changed in the profile shows at once.
        with session_scope() as session:
            return f"Member menu - {member_service.get_member(session, member_id).full_name}"

    ui.run_menu(
        title,
        [
            ("Dashboard", lambda: show_dashboard(member_id)),
            ("Update my profile", lambda: edit_profile(member_id)),
            ("Fitness goals", lambda: goals_menu(member_id)),
            ("Log a health metric", lambda: log_metric(member_id)),
            ("Health history", lambda: show_history(member_id)),
            ("Personal training sessions", lambda: scheduling_menu.pt_sessions_menu(member_id)),
            ("Group classes", lambda: scheduling_menu.group_classes_menu(member_id)),
        ],
        exit_label="Log out",
    )


# ---------------------------------------------------------------------------
# Operation 4: Dashboard
# ---------------------------------------------------------------------------


def show_dashboard(member_id: int) -> None:
    with session_scope() as session:
        dash = member_service.get_dashboard(session, member_id)
        member = dash.member

        ui.heading(f"Dashboard - {member.full_name}")
        plan = (
            f"{member.plan.name} ({ui.fmt_money(member.plan.monthly_fee)}/month)"
            if member.plan
            else "none"
        )
        ui.info(f"Membership plan: {plan}")
        ui.info(f"Member since:    {member.joined_at.astimezone():%Y-%m-%d}")

        ui.section("Latest health metrics")
        ui.table(
            ["Metric", "Value", "Recorded"],
            [
                (m.metric_name, f"{ui.fmt_number(m.value)} {m.unit}", ui.fmt_dt(m.recorded_at))
                for m in dash.latest_metrics
            ],
            empty="No readings yet. Use 'Log a health metric' to add one.",
        )

        ui.section("Active goals")
        ui.table(
            ["Metric", "Start", "Target", "Now", "Progress", "Target date"],
            [_goal_row(g) for g in dash.goals],
            empty="No active goals. Use 'Fitness goals' to set one.",
        )

        ui.section("Group classes")
        ui.info(f"Past classes attended: {dash.past_class_count}")
        ui.table(
            ["When", "Class", "Room", "Trainer"],
            [
                (ui.fmt_range(c.start_time, c.end_time), c.name, c.room.name, c.trainer.full_name)
                for c in dash.upcoming_classes
            ],
            empty="No upcoming classes.",
        )

        ui.section("Upcoming personal training sessions")
        ui.table(
            ["When", "Trainer", "Room"],
            [
                (ui.fmt_range(s.start_time, s.end_time), s.trainer.full_name, s.room.name)
                for s in dash.upcoming_sessions
            ],
            empty="No upcoming sessions.",
        )

        ui.section("Billing")
        ui.info(f"Balance due: {ui.fmt_money(dash.balance_due)}")


def _goal_row(progress: member_service.GoalProgress) -> tuple:
    goal = progress.goal
    unit = goal.metric_type.unit
    return (
        goal.metric_type.name,
        f"{ui.fmt_number(goal.start_value)} {unit}",
        f"{ui.fmt_number(goal.target_value)} {unit}",
        f"{ui.fmt_number(progress.current)} {unit}" if progress.current is not None else "-",
        ui.progress_bar(progress.percent),
        goal.target_date.isoformat() if goal.target_date else "-",
    )


# ---------------------------------------------------------------------------
# Operation 2: Profile Management - personal details
# ---------------------------------------------------------------------------


def edit_profile(member_id: int) -> None:
    ui.heading("Update my profile")
    ui.info("Press Enter to keep the value shown in [brackets].")
    with session_scope() as session:
        member = member_service.get_member(session, member_id)
        answers = {
            "first_name": ui.ask(
                "First name",
                default=member.first_name,
                validate=lambda v: member_service.clean_name(v, "First name"),
            ),
            "last_name": ui.ask(
                "Last name",
                default=member.last_name,
                validate=lambda v: member_service.clean_name(v, "Last name"),
            ),
            "email": ui.ask(
                "Email",
                default=member.email,
                validate=lambda v: member_service.ensure_email_available(
                    session, v, exclude_member_id=member_id
                ),
            ),
            "phone": ui.ask(
                "Phone",
                default=member.phone,
                optional=True,
                validate=member_service.clean_phone,
            ),
            "date_of_birth": ui.ask_date(
                "Date of birth",
                default=member.date_of_birth,
                validate=member_service.clean_date_of_birth,
            ),
        }

        ui.info(f"Gender is currently: {member.gender}")
        gender = ui.ask_choice(
            "Gender (Enter keeps it)", [(g, g.title()) for g in GENDERS], optional=True
        )
        answers["gender"] = gender if gender is not None else member.gender

        ui.info(f"Membership plan is currently: {member.plan.name if member.plan else 'none'}")
        plans = member_service.list_plans(session)
        plan_choice = ui.ask_choice(
            "Membership plan (Enter keeps it)",
            [(p.plan_id, f"{p.name} - {ui.fmt_money(p.monthly_fee)}/month") for p in plans]
            + [(0, "No plan")],
            optional=True,
        )
        answers["plan_id"] = member.plan_id if plan_choice is None else (plan_choice or None)

        # Send only what actually changed to the service.
        changes = {k: v for k, v in answers.items() if v != getattr(member, k)}
        if not changes:
            ui.info("No changes made.")
            return
        member_service.update_profile(session, member_id, **changes)

    ui.success("Profile updated: " + ", ".join(k.replace("_", " ") for k in changes) + ".")


# ---------------------------------------------------------------------------
# Operation 2: Profile Management - fitness goals
# ---------------------------------------------------------------------------


def goals_menu(member_id: int) -> None:
    ui.run_menu(
        "Fitness goals",
        [
            ("View my goals", lambda: show_goals(member_id)),
            ("Set a new goal", lambda: set_goal(member_id)),
            ("Change a goal's target", lambda: change_goal(member_id)),
            ("Abandon a goal", lambda: abandon_goal(member_id)),
        ],
    )


def show_goals(member_id: int) -> None:
    with session_scope() as session:
        ui.section("Active goals")
        ui.table(
            ["Metric", "Start", "Target", "Now", "Progress", "Target date"],
            [_goal_row(g) for g in member_service.list_goals(session, member_id)],
            empty="No active goals.",
        )
        finished = member_service.list_goals(session, member_id, "achieved")
        finished += member_service.list_goals(session, member_id, "abandoned")
        if finished:
            ui.section("Past goals")
            ui.table(
                ["Metric", "Start", "Target", "Outcome"],
                [
                    (
                        g.goal.metric_type.name,
                        f"{ui.fmt_number(g.goal.start_value)} {g.goal.metric_type.unit}",
                        f"{ui.fmt_number(g.goal.target_value)} {g.goal.metric_type.unit}",
                        g.goal.status,
                    )
                    for g in finished
                ],
            )


def _pick_metric_type(session, label: str = "Metric"):
    types = member_service.list_metric_types(session)
    type_id = ui.ask_choice(label, [(t.metric_type_id, f"{t.name} ({t.unit})") for t in types])
    return next(t for t in types if t.metric_type_id == type_id)


def set_goal(member_id: int) -> None:
    ui.heading("Set a new goal")
    with session_scope() as session:
        metric_type = _pick_metric_type(session, "Goal for which metric")
        name, unit = metric_type.name.lower(), metric_type.unit

        current = member_service.latest_metric_value(
            session, member_id, metric_type.metric_type_id
        )
        current_value = None
        if current is None:
            ui.info(f"You have no {name} reading yet, so one is needed as the starting point.")
            current_value = ui.ask_decimal(
                f"Current {name} ({unit})",
                validate=lambda v: member_service.check_metric_value(
                    metric_type, v, f"Current {name}"
                ),
            )
        else:
            ui.info(f"Your latest {name} is {ui.fmt_number(current)} {unit}.")

        target = ui.ask_decimal(
            f"Target {name} ({unit})",
            validate=lambda v: member_service.check_metric_value(metric_type, v, f"Target {name}"),
        )
        target_date = ui.ask_date("Target date", optional=True)
        goal = member_service.set_goal(
            session,
            member_id,
            metric_type.metric_type_id,
            target,
            target_date=target_date,
            current_value=current_value,
        )
        message = (
            f"Goal set: {metric_type.name} from {ui.fmt_number(goal.start_value)} "
            f"to {ui.fmt_number(goal.target_value)} {unit}."
        )
    ui.success(message)


def _pick_active_goal(session, member_id: int) -> member_service.GoalProgress:
    goals = member_service.list_goals(session, member_id)
    if not goals:
        raise ValidationError("You have no active goals.")
    goal_id = ui.ask_choice(
        "Which goal",
        [
            (
                g.goal.goal_id,
                f"{g.goal.metric_type.name}: target "
                f"{ui.fmt_number(g.goal.target_value)} {g.goal.metric_type.unit}",
            )
            for g in goals
        ],
    )
    return next(g for g in goals if g.goal.goal_id == goal_id)


def change_goal(member_id: int) -> None:
    ui.heading("Change a goal's target")
    with session_scope() as session:
        goal = _pick_active_goal(session, member_id).goal
        unit = goal.metric_type.unit
        target = ui.ask_decimal(
            f"New target ({unit})",
            default=goal.target_value,
            validate=lambda v: member_service.check_metric_value(goal.metric_type, v, "Target"),
        )
        target_date = ui.ask_date("New target date", default=goal.target_date, optional=True)
        goal = member_service.update_goal(
            session,
            member_id,
            goal.goal_id,
            target_value=target,
            target_date=target_date if target_date != goal.target_date else None,
        )
        message = f"{goal.metric_type.name} goal is now {ui.fmt_number(goal.target_value)} {unit}"
        if goal.status == "achieved":
            message += " - and your latest reading already meets it. Goal achieved"
    ui.success(message + ".")


def abandon_goal(member_id: int) -> None:
    ui.heading("Abandon a goal")
    with session_scope() as session:
        goal = _pick_active_goal(session, member_id).goal
        name = goal.metric_type.name
        if not ui.confirm(f"Stop tracking your {name} goal?"):
            raise ui.Cancelled()
        member_service.abandon_goal(session, member_id, goal.goal_id)
    ui.success(f"{name} goal abandoned. It stays in your past goals.")


# ---------------------------------------------------------------------------
# Operation 3: Health History
# ---------------------------------------------------------------------------


def log_metric(member_id: int) -> None:
    ui.heading("Log a health metric")
    with session_scope() as session:
        metric_type = _pick_metric_type(session)
        # The valid range comes from the metric_type row, not from the code.
        value = ui.ask_decimal(
            f"{metric_type.name} ({metric_type.unit})",
            validate=lambda v: member_service.check_metric_value(metric_type, v, metric_type.name),
        )
        metric, achieved = member_service.log_metric(
            session, member_id, metric_type.metric_type_id, value
        )
        message = (
            f"Logged {metric_type.name} {ui.fmt_number(metric.value)} {metric_type.unit} "
            f"at {ui.fmt_dt(metric.recorded_at)}. Earlier readings are kept."
        )
        goals_met = [
            f"{g.metric_type.name} target of {ui.fmt_number(g.target_value)} {g.metric_type.unit}"
            for g in achieved
        ]
    ui.success(message)
    for goal_text in goals_met:
        ui.success(f"Goal achieved: {goal_text}!")


def show_history(member_id: int) -> None:
    ui.heading("Health history")
    with session_scope() as session:
        types = member_service.list_metric_types(session)
        type_id = ui.ask_choice(
            "Show",
            [(0, "All metrics")] + [(t.metric_type_id, f"{t.name} ({t.unit})") for t in types],
        )
        history = member_service.get_metric_history(session, member_id, type_id or None)

        # Rows are newest first, so the previous reading of the same metric is
        # the next one further down the list.
        rows = []
        for index, metric in enumerate(history):
            previous = next(
                (m for m in history[index + 1 :] if m.metric_type_id == metric.metric_type_id),
                None,
            )
            change = f"{metric.value - previous.value:+.2f}" if previous else "-"
            rows.append(
                (
                    ui.fmt_dt(metric.recorded_at),
                    metric.metric_type.name,
                    f"{ui.fmt_number(metric.value)} {metric.metric_type.unit}",
                    change,
                )
            )
        ui.section(f"{len(rows)} reading(s), newest first")
        ui.table(
            ["Recorded", "Metric", "Value", "Change"],
            rows,
            empty="No readings yet. Use 'Log a health metric' to add one.",
        )
