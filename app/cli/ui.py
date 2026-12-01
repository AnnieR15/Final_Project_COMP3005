"""Building blocks for the text interface: prompts, tables and menus.

Prompt rules, the same everywhere:
  * A value in [brackets] is the default; press Enter to accept it.
  * "(optional)" questions can be skipped with Enter.
  * Pressing Enter on any other question cancels the current action.
  * An invalid answer prints the reason and asks again.
"""

import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from getpass import getpass
from typing import Any, Callable, Optional, Sequence

from sqlalchemy.exc import DBAPIError

from app.services.errors import ValidationError, explain_db_error

WIDTH = 68


class Cancelled(Exception):
    """The user backed out of the current action."""


class EndOfInput(Exception):
    """Standard input was closed; the program should exit."""


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def heading(title: str) -> None:
    print()
    print("=" * WIDTH)
    print(f" {title}")
    print("=" * WIDTH)


def section(title: str) -> None:
    print()
    print(f"{title}")
    print("-" * len(title))


def info(message: str) -> None:
    print(f"  {message}")


def success(message: str) -> None:
    print(f"  [OK] {message}")


def error(message: str) -> None:
    print(f"  [ERROR] {message}")


def fmt_dt(value: datetime) -> str:
    """Timestamps are stored with a time zone; show them in local time."""
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


def fmt_range(start: datetime, end: datetime) -> str:
    return f"{fmt_dt(start)}-{end.astimezone():%H:%M}"


def fmt_money(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def fmt_number(number: Decimal) -> str:
    """72.50 -> '72.5', 70.00 -> '70'."""
    return format(Decimal(number).normalize(), "f")


def progress_bar(percent: Optional[int], width: int = 20) -> str:
    if percent is None:
        return "no reading yet"
    filled = round(width * percent / 100)
    return f"[{'#' * filled}{'-' * (width - filled)}] {percent:>3}%"


def _is_numeric(text: str) -> bool:
    try:
        float(text.replace("$", "").replace(",", "").replace("%", ""))
        return True
    except ValueError:
        return False


def table(headers: Sequence[str], rows: Sequence[Sequence[Any]], empty: str = "(nothing to show)") -> None:
    """Print rows as aligned columns; columns of numbers are right-aligned."""
    if not rows:
        info(empty)
        return
    cells = [["" if cell is None else str(cell) for cell in row] for row in rows]
    columns = range(len(headers))
    widths = [max(len(headers[i]), *(len(row[i]) for row in cells)) for i in columns]
    numeric = [all(_is_numeric(row[i]) for row in cells if row[i]) for i in columns]

    def line(values: Sequence[str]) -> str:
        parts = [
            values[i].rjust(widths[i]) if numeric[i] else values[i].ljust(widths[i])
            for i in columns
        ]
        return "  " + "  ".join(parts).rstrip()

    print(line(list(headers)))
    print("  " + "  ".join("-" * width for width in widths))
    for row in cells:
        print(line(row))


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------


def _read(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        raise EndOfInput() from None


def ask(
    label: str,
    *,
    default: Any = None,
    optional: bool = False,
    validate: Optional[Callable[[str], Any]] = None,
    secret: bool = False,
) -> Any:
    """Ask one question. `validate` turns the typed text into a value or raises
    ValidationError, in which case the question is asked again."""
    if default is not None:
        hint = f" [{default}]"
    elif optional:
        hint = " (optional)"
    else:
        hint = ""
    prompt = f"  {label}{hint}: "
    while True:
        # getpass hides typing, but only works on a real terminal.
        raw = getpass(prompt) if secret and sys.stdin.isatty() else _read(prompt)
        raw = raw.strip()
        if raw == "":
            if default is not None:
                return default
            if optional:
                return None
            raise Cancelled()
        if validate is None:
            return raw
        try:
            return validate(raw)
        except ValidationError as exc:
            error(str(exc))


def ask_password(label: str = "Password", validate: Optional[Callable[[str], Any]] = None) -> str:
    return ask(label, validate=validate, secret=True)


def _then(parse: Callable[[str], Any], validate: Optional[Callable[[Any], Any]]) -> Callable[[str], Any]:
    """Parse the text, then apply an extra check to the parsed value."""
    if validate is None:
        return parse
    return lambda raw: validate(parse(raw))


def ask_int(
    label: str,
    *,
    default: Optional[int] = None,
    optional: bool = False,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> Optional[int]:
    def parse(raw: str) -> int:
        try:
            number = int(raw.lstrip("#"))
        except ValueError:
            raise ValidationError("Enter a whole number.") from None
        if minimum is not None and number < minimum:
            raise ValidationError(f"Enter a number of at least {minimum}.")
        if maximum is not None and number > maximum:
            raise ValidationError(f"Enter a number of at most {maximum}.")
        return number

    return ask(label, default=default, optional=optional, validate=parse)


def ask_decimal(
    label: str,
    *,
    default: Optional[Decimal] = None,
    optional: bool = False,
    validate: Optional[Callable[[Decimal], Any]] = None,
) -> Optional[Decimal]:
    def parse(raw: str) -> Decimal:
        try:
            number = Decimal(raw.replace("$", "").replace(",", ""))
        except InvalidOperation:
            raise ValidationError("Enter a number, for example 72.5.") from None
        if not number.is_finite():
            raise ValidationError("Enter a number, for example 72.5.")
        return number

    return ask(label, default=default, optional=optional, validate=_then(parse, validate))


def ask_date(
    label: str,
    *,
    default: Optional[date] = None,
    optional: bool = False,
    validate: Optional[Callable[[date], Any]] = None,
) -> Optional[date]:
    def parse(raw: str) -> date:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            raise ValidationError("Enter a real date as YYYY-MM-DD, for example 1998-04-23.") from None

    return ask(
        f"{label} (YYYY-MM-DD)", default=default, optional=optional, validate=_then(parse, validate)
    )


def ask_datetime(
    label: str,
    *,
    default: Optional[datetime] = None,
    optional: bool = False,
    validate: Optional[Callable[[datetime], Any]] = None,
) -> Optional[datetime]:
    """Returns a timezone-aware datetime, reading the typed value as local time."""

    def parse(raw: str) -> datetime:
        try:
            return datetime.strptime(raw, "%Y-%m-%d %H:%M").astimezone()
        except ValueError:
            raise ValidationError("Enter a date and time as YYYY-MM-DD HH:MM, for example 2026-12-03 17:30.") from None

    return ask(
        f"{label} (YYYY-MM-DD HH:MM)",
        default=default,
        optional=optional,
        validate=_then(parse, validate),
    )


def ask_choice(label: str, options: Sequence[tuple[Any, str]], *, optional: bool = False) -> Any:
    """Show a numbered list and return the value of the option picked.
    With optional=True, Enter returns None."""
    if not options:
        raise ValidationError(f"There is nothing to choose from for: {label}.")
    print(f"  {label}:")
    for number, (_, text) in enumerate(options, start=1):
        print(f"    {number}. {text}")
    picked = ask_int(
        f"Choose 1-{len(options)}" if len(options) > 1 else "Choose 1",
        optional=optional,
        minimum=1,
        maximum=len(options),
    )
    return None if picked is None else options[picked - 1][0]


def confirm(label: str, default: bool = False) -> bool:
    hint = "Y/n" if default else "y/N"
    while True:
        raw = _read(f"  {label} [{hint}]: ").strip().lower()
        if raw == "":
            return default
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False
        error("Answer y or n.")


# ---------------------------------------------------------------------------
# Menus
# ---------------------------------------------------------------------------


def run_action(action: Callable[[], None]) -> None:
    """Run one menu action and turn every expected failure into a message."""
    try:
        action()
    except Cancelled:
        info("Cancelled. Nothing was changed.")
    except KeyboardInterrupt:
        print()
        info("Cancelled. Nothing was changed.")
    except ValidationError as exc:
        error(str(exc))
    except NotImplementedError as exc:
        info(f"Not available yet. {exc}")
    except DBAPIError as exc:
        error(explain_db_error(exc))


def run_menu(
    title: "str | Callable[[], str]",
    options: Sequence[tuple[str, Callable[[], None]]],
    *,
    exit_label: str = "Back",
) -> None:
    """Show a numbered menu until the user picks 0. `title` may be a function,
    for a heading that should be re-read each time (a name that can change)."""
    while True:
        heading(title() if callable(title) else title)
        for number, (label, _) in enumerate(options, start=1):
            print(f"  {number}. {label}")
        print(f"  0. {exit_label}")
        choice = _read("\n  Select an option: ").strip()
        if choice == "0":
            return
        if not choice.isdigit() or not 1 <= int(choice) <= len(options):
            error(f"Enter a number from 0 to {len(options)}.")
            continue
        run_action(options[int(choice) - 1][1])
