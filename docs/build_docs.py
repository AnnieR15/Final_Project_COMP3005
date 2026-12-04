"""Build the project documentation.

    python docs/build_docs.py

Writes three files next to this script:
    er_diagram.svg   the ER diagram, drawn from ENTITIES and RELATIONSHIPS below
    ERD.html         report_source.html with the diagram and the schema filled in
    ERD.pdf          ERD.html printed with Edge or Chrome (headless)

The relational schema tables are read from the ORM metadata, so they always
match the entity classes. To change the written sections, edit
report_source.html and run this script again.
"""

from __future__ import annotations

import html
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import CheckConstraint, Integer, UniqueConstraint  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402

from models import Base  # noqa: E402

# Group the schema tables by application area.
TABLES_A = [
    "membership_plan",
    "member",
    "metric_type",
    "health_metric",
    "fitness_goal",
    "admin_staff",
    "bill",
    "bill_item",
    "payment",
]
TABLES_B = [
    "trainer",
    "trainer_availability",
    "room",
    "group_class",
    "class_registration",
    "pt_session",
]

# ---------------------------------------------------------------------------
# ER diagram
# ---------------------------------------------------------------------------

EW = 170  # entity width
LH = 17  # attribute line height
HH = 28  # entity header height
DW, DH = 52, 30  # relationship diamond half-width and half-height
CHAR = 6.6  # width of one 12px monospace character
INK = "#1f2933"
CANVAS_W, CANVAS_H = 1545, 1130

Point = tuple[float, float]


@dataclass
class Entity:
    name: str
    cx: float
    cy: float
    attrs: list[str]  # "*name" = key attribute, "~name" = partial key (weak entity)
    weak: bool = False

    @property
    def h(self) -> float:
        return HH + LH * len(self.attrs) + 8

    @property
    def x(self) -> float:
        return self.cx - EW / 2

    @property
    def y(self) -> float:
        return self.cy - self.h / 2

    def top(self, x: float | None = None) -> Point:
        return (self.cx if x is None else x, self.y)

    def bottom(self, x: float | None = None) -> Point:
        return (self.cx if x is None else x, self.y + self.h)

    def left(self, y: float | None = None) -> Point:
        return (self.x, self.cy if y is None else y)

    def right(self, y: float | None = None) -> Point:
        return (self.x + EW, self.cy if y is None else y)


@dataclass
class End:
    path: list[Point]  # from the entity's edge to the diamond
    cardinality: str  # "1", "N" or "M"
    total: bool  # total participation is drawn as a double line


@dataclass
class Relationship:
    name: str
    cx: float
    cy: float
    ends: list[End] = field(default_factory=list)
    identifying: bool = False
    attribute: str | None = None  # an attribute of the relationship itself

    @property
    def top(self) -> Point:
        return (self.cx, self.cy - DH)

    @property
    def bottom(self) -> Point:
        return (self.cx, self.cy + DH)

    @property
    def left(self) -> Point:
        return (self.cx - DW, self.cy)

    @property
    def right(self) -> Point:
        return (self.cx + DW, self.cy)


E = {
    e.name: e
    for e in [
        Entity("MembershipPlan", 600, 80, ["*plan_id", "name", "monthly_fee", "description"]),
        Entity("Member", 560, 520, ["*member_id", "first_name", "last_name", "email", "password_hash", "date_of_birth", "gender", "phone", "joined_at"]),
        Entity("HealthMetric", 110, 170, ["*metric_id", "value", "recorded_at"]),
        Entity("MetricType", 110, 430, ["*metric_type_id", "name", "unit", "min_value", "max_value"]),
        Entity("FitnessGoal", 110, 690, ["*goal_id", "start_value", "target_value", "target_date", "status", "created_at"]),
        Entity("AdminStaff", 110, 930, ["*admin_id", "first_name", "last_name", "email", "password_hash"]),
        Entity("Bill", 600, 930, ["*bill_id", "issued_at", "due_date", "status"]),
        Entity("BillItem", 1040, 905, ["~line_no", "item_type", "description", "quantity", "unit_price"], weak=True),
        Entity("Payment", 1040, 1050, ["*payment_id", "amount", "method", "paid_at"]),
        Entity("GroupClass", 1010, 250, ["*class_id", "name", "start_time", "end_time", "capacity", "fee", "status"]),
        Entity("Room", 1010, 520, ["*room_id", "name", "capacity"]),
        Entity("PTSession", 1010, 770, ["*session_id", "start_time", "end_time", "status"]),
        Entity("Trainer", 1250, 520, ["*trainer_id", "first_name", "last_name", "email", "password_hash", "specialization", "hourly_rate"]),
        Entity("TrainerAvailability", 1430, 330, ["*availability_id", "day_of_week", "specific_date", "start_time", "end_time"]),
    ]
}


def _relationships() -> list[Relationship]:
    rels: list[Relationship] = []

    def rel(name: str, cx: float, cy: float, **kw) -> Relationship:
        r = Relationship(name, cx, cy, **kw)
        rels.append(r)
        return r

    r = rel("subscribes_to", 600, 280)
    r.ends = [End([E["MembershipPlan"].bottom(600), r.top], "1", False),
              End([E["Member"].top(600), r.bottom], "N", False)]

    r = rel("logs", 330, 170)
    r.ends = [End([E["HealthMetric"].right(), r.left], "N", True),
              End([E["Member"].top(520), (520, 170), r.right], "1", False)]

    r = rel("measures", 110, 292)
    r.ends = [End([E["HealthMetric"].bottom(), r.top], "N", True),
              End([E["MetricType"].top(), r.bottom], "1", False)]

    r = rel("targets", 110, 556)
    r.ends = [End([E["MetricType"].bottom(), r.top], "1", False),
              End([E["FitnessGoal"].top(), r.bottom], "N", True)]

    r = rel("sets", 330, 690)
    r.ends = [End([E["FitnessGoal"].right(), r.left], "N", True),
              End([E["Member"].bottom(520), (520, 690), r.right], "1", False)]

    r = rel("receives", 600, 720)
    r.ends = [End([E["Member"].bottom(600), r.top], "1", False),
              End([E["Bill"].top(600), r.bottom], "N", True)]

    r = rel("issues", 330, 930)
    r.ends = [End([E["AdminStaff"].right(), r.left], "1", False),
              End([E["Bill"].left(), r.right], "N", True)]

    r = rel("contains", 820, 905, identifying=True)
    r.ends = [End([E["Bill"].right(905), r.left], "1", False),
              End([E["BillItem"].left(), r.right], "N", True)]

    r = rel("paid_by", 820, 1050)
    r.ends = [End([E["Bill"].bottom(640), (640, 1050), r.left], "1", False),
              End([E["Payment"].left(), r.right], "N", True)]

    r = rel("registers_for", 800, 250, attribute="registered_at")
    r.ends = [End([E["Member"].right(490), (800, 490), r.bottom], "M", False),
              End([E["GroupClass"].left(), r.right], "N", False)]

    r = rel("books", 800, 770)
    r.ends = [End([E["Member"].right(550), (800, 550), r.top], "1", False),
              End([E["PTSession"].left(), r.right], "N", True)]

    r = rel("hosts", 1010, 400)
    r.ends = [End([E["Room"].top(), r.bottom], "1", False),
              End([E["GroupClass"].bottom(), r.top], "N", True)]

    r = rel("held_in", 1010, 645)
    r.ends = [End([E["Room"].bottom(), r.top], "1", False),
              End([E["PTSession"].top(), r.bottom], "N", True)]

    r = rel("teaches", 1250, 250)
    r.ends = [End([E["GroupClass"].right(), r.left], "N", True),
              End([E["Trainer"].top(), r.bottom], "1", False)]

    r = rel("conducts", 1250, 770)
    r.ends = [End([E["PTSession"].right(), r.left], "N", True),
              End([E["Trainer"].bottom(), r.top], "1", False)]

    r = rel("has", 1430, 520)
    r.ends = [End([E["Trainer"].right(), r.left], "1", False),
              End([E["TrainerAvailability"].bottom(), r.top], "N", True)]

    return rels


RELATIONSHIPS = _relationships()


def _points(path: list[Point]) -> str:
    return " ".join(f"{x:g},{y:g}" for x, y in path)


def _line(path: list[Point], total: bool) -> str:
    pts = _points(path)
    if not total:
        return f'<polyline points="{pts}" fill="none" stroke="{INK}" stroke-width="1.4"/>'
    # Double line: a thick dark stroke with a thinner white stroke on top.
    return (
        f'<polyline points="{pts}" fill="none" stroke="{INK}" stroke-width="5.4"/>'
        f'<polyline points="{pts}" fill="none" stroke="#ffffff" stroke-width="2.4"/>'
    )


def _cardinality(end: End) -> str:
    (x0, y0), (x1, y1) = end.path[0], end.path[1]
    if abs(x1 - x0) >= abs(y1 - y0):  # leaves the entity horizontally: label above the line
        x = x0 + (15 if x1 > x0 else -15)
        y = y0 - 8
    else:  # leaves vertically: label to the right of the line
        x = x0 + 13
        y = y0 + (19 if y1 > y0 else -9)
    return (
        f'<text x="{x:g}" y="{y:g}" text-anchor="middle" font-size="13.5" '
        f'font-weight="700" fill="{INK}">{end.cardinality}</text>'
    )


def _diamond(cx: float, cy: float, inset: float = 0) -> str:
    w, h = DW - inset * DW / DH, DH - inset
    return f"{cx - w:g},{cy:g} {cx:g},{cy - h:g} {cx + w:g},{cy:g} {cx:g},{cy + h:g}"


def _draw_relationship(r: Relationship) -> str:
    out = [f'<polygon points="{_diamond(r.cx, r.cy)}" fill="#fff6d9" stroke="{INK}" stroke-width="1.4"/>']
    if r.identifying:
        out.append(f'<polygon points="{_diamond(r.cx, r.cy, 5)}" fill="none" stroke="{INK}" stroke-width="1.2"/>')
    out.append(
        f'<text x="{r.cx:g}" y="{r.cy + 4:g}" text-anchor="middle" font-size="11.5" fill="{INK}">{r.name}</text>'
    )
    if r.attribute:
        ay = r.cy - DH - 42
        out.insert(0, f'<line x1="{r.cx:g}" y1="{r.cy - DH:g}" x2="{r.cx:g}" y2="{ay + 15:g}" stroke="{INK}" stroke-width="1.2"/>')
        out.append(f'<ellipse cx="{r.cx:g}" cy="{ay:g}" rx="58" ry="15" fill="#ffffff" stroke="{INK}" stroke-width="1.2"/>')
        out.append(
            f'<text x="{r.cx:g}" y="{ay + 4:g}" text-anchor="middle" font-size="12" '
            f'font-family="Consolas, \'Courier New\', monospace" fill="{INK}">{r.attribute}</text>'
        )
    return "".join(out)


def _draw_entity(e: Entity) -> str:
    out = []
    if e.weak:  # weak entity: double rectangle
        out.append(f'<rect x="{e.x - 4:g}" y="{e.y - 4:g}" width="{EW + 8}" height="{e.h + 8:g}" fill="#ffffff" stroke="{INK}" stroke-width="1.2"/>')
    out.append(f'<rect x="{e.x:g}" y="{e.y:g}" width="{EW}" height="{e.h:g}" fill="#ffffff" stroke="{INK}" stroke-width="1.4"/>')
    out.append(f'<rect x="{e.x:g}" y="{e.y:g}" width="{EW}" height="{HH}" fill="#dfe8f5" stroke="{INK}" stroke-width="1.4"/>')
    out.append(
        f'<text x="{e.cx:g}" y="{e.y + 19:g}" text-anchor="middle" font-size="13.5" '
        f'font-weight="700" fill="{INK}">{e.name}</text>'
    )
    for i, raw in enumerate(e.attrs):
        name = raw.lstrip("*~")
        tx, ty = e.x + 12, e.y + HH + LH * (i + 1) - 2
        out.append(
            f'<text x="{tx:g}" y="{ty:g}" font-size="12" '
            f'font-family="Consolas, \'Courier New\', monospace" fill="{INK}">{name}</text>'
        )
        if raw[0] in "*~":  # key: solid underline; partial key: dashed underline
            dash = ' stroke-dasharray="3 2"' if raw[0] == "~" else ""
            out.append(
                f'<line x1="{tx:g}" y1="{ty + 3:g}" x2="{tx + CHAR * len(name):g}" y2="{ty + 3:g}" '
                f'stroke="{INK}" stroke-width="1.1"{dash}/>'
            )
    return "".join(out)


def _legend(x: float, y: float) -> str:
    mono = "font-family=\"Consolas, 'Courier New', monospace\""
    rows = [
        (f'<rect x="0" y="-11" width="34" height="16" fill="#dfe8f5" stroke="{INK}" stroke-width="1.2"/>', "Entity"),
        (f'<rect x="0" y="-12" width="34" height="18" fill="#fff" stroke="{INK}" stroke-width="1"/><rect x="3" y="-9" width="28" height="12" fill="#fff" stroke="{INK}" stroke-width="1"/>', "Weak entity"),
        (f'<polygon points="0,-3 17,-13 34,-3 17,7" fill="#fff6d9" stroke="{INK}" stroke-width="1.2"/>', "Relationship"),
        (f'<polygon points="0,-3 17,-13 34,-3 17,7" fill="#fff6d9" stroke="{INK}" stroke-width="1"/><polygon points="6,-3 17,-9.5 28,-3 17,3.5" fill="none" stroke="{INK}" stroke-width="1"/>', "Identifying relationship"),
        (f'<text x="0" y="2" font-size="12" {mono} fill="{INK}">key</text><line x1="0" y1="5" x2="20" y2="5" stroke="{INK}" stroke-width="1.1"/>', "Primary key attribute"),
        (f'<text x="0" y="2" font-size="12" {mono} fill="{INK}">key</text><line x1="0" y1="5" x2="20" y2="5" stroke="{INK}" stroke-width="1.1" stroke-dasharray="3 2"/>', "Partial key (weak entity)"),
        (f'<ellipse cx="17" cy="-3" rx="17" ry="8" fill="#fff" stroke="{INK}" stroke-width="1.1"/>', "Attribute of a relationship"),
        (f'<line x1="0" y1="-3" x2="34" y2="-3" stroke="{INK}" stroke-width="1.4"/>', "Partial participation (may take part)"),
        (f'<line x1="0" y1="-3" x2="34" y2="-3" stroke="{INK}" stroke-width="5.4"/><line x1="0" y1="-3" x2="34" y2="-3" stroke="#fff" stroke-width="2.4"/>', "Total participation (must take part)"),
        (f'<text x="0" y="2" font-size="13" font-weight="700" fill="{INK}">1 N M</text>', "Cardinality at that end"),
    ]
    out = [
        f'<g transform="translate({x:g},{y:g})">',
        f'<rect x="-14" y="-30" width="352" height="{len(rows) * 22 + 40}" fill="#ffffff" stroke="#9aa5b1" stroke-width="1"/>',
        f'<text x="0" y="-9" font-size="13" font-weight="700" fill="{INK}">Notation</text>',
    ]
    for i, (symbol, text) in enumerate(rows):
        out.append(f'<g transform="translate(0,{18 + i * 22})">{symbol}<text x="50" y="2" font-size="12" fill="{INK}">{text}</text></g>')
    out.append("</g>")
    return "".join(out)


def er_diagram_svg() -> str:
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {CANVAS_W} {CANVAS_H}" '
        f'font-family="Segoe UI, Arial, Helvetica, sans-serif" role="img" '
        f'aria-label="ER diagram of the Health and Fitness Club Management System">',
        f'<rect width="{CANVAS_W}" height="{CANVAS_H}" fill="#ffffff"/>',
        f'<text x="25" y="42" font-size="19" font-weight="700" fill="{INK}">Health and Fitness Club: ER diagram</text>',
        f'<text x="25" y="64" font-size="12.5" fill="#52606d">{len(E)} entity types, {len(RELATIONSHIPS)} relationship types</text>',
    ]
    for r in RELATIONSHIPS:  # lines first, so shapes sit on top of their ends
        parts.extend(_line(end.path, end.total) for end in r.ends)
    for r in RELATIONSHIPS:
        parts.append(_draw_relationship(r))
        parts.extend(_cardinality(end) for end in r.ends)
    parts.extend(_draw_entity(e) for e in E.values())
    parts.append(_legend(1195, 885))
    parts.append("</svg>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Relational schema, read from the ORM metadata
# ---------------------------------------------------------------------------

PG = postgresql.dialect()


def _type_of(column) -> str:
    table = column.table
    lone_integer_key = (
        column.primary_key
        and isinstance(column.type, Integer)
        and len(table.primary_key.columns) == 1
        and not column.foreign_keys
    )
    return "SERIAL" if lone_integer_key else column.type.compile(dialect=PG)


def _default_of(column) -> str | None:
    if column.server_default is None:
        return None
    arg = column.server_default.arg
    return f"'{arg}'" if isinstance(arg, str) else str(arg.compile(dialect=PG))


def _table_html(name: str) -> str:
    table = Base.metadata.tables[name]
    esc = html.escape
    pk = [c.name for c in table.primary_key.columns]
    unique_single = {
        next(iter(c.columns)).name
        for c in table.constraints
        if isinstance(c, UniqueConstraint) and len(c.columns) == 1
    }

    # One-line relational notation: keys underlined, foreign keys marked.
    notation = []
    for c in table.columns:
        text = esc(c.name)
        if c.name in pk:
            text = f"<u>{text}</u>"
        if c.foreign_keys:
            text = f"<i>{text}</i>"
        notation.append(text)

    rows = []
    for c in table.columns:
        notes = []
        if c.name in pk:
            notes.append("PRIMARY KEY" if len(pk) == 1 else "part of PRIMARY KEY")
        for fk in c.foreign_keys:
            action = f" ON DELETE {fk.ondelete}" if fk.ondelete else ""
            notes.append(f"FOREIGN KEY &rarr; {esc(fk.column.table.name)}({esc(fk.column.name)}){action}")
        if c.name in unique_single:
            notes.append("UNIQUE")
        if c.name not in pk:
            notes.append("NOT NULL" if not c.nullable else "nullable")
        default = _default_of(c)
        if default:
            notes.append(f"DEFAULT {esc(default)}")
        rows.append(
            f"<tr><td><code>{esc(c.name)}</code></td><td>{esc(_type_of(c))}</td><td>{', '.join(notes)}</td></tr>"
        )

    extra = []
    for c in table.constraints:
        if isinstance(c, UniqueConstraint) and len(c.columns) > 1:
            extra.append(f"UNIQUE ({', '.join(col.name for col in c.columns)})")
    for index in sorted(table.indexes, key=lambda i: i.name):
        where = index.dialect_options["postgresql"]["where"]
        condition = f" WHERE {where}" if where is not None else ""
        kind = "UNIQUE INDEX" if index.unique else "INDEX"
        extra.append(f"{kind} {index.name} ({', '.join(col.name for col in index.columns)}){condition}")
    checks = sorted(
        (c for c in table.constraints if isinstance(c, CheckConstraint)), key=lambda c: str(c.name)
    )
    extra.extend(f"CHECK ({c.sqltext})" for c in checks)
    extra_html = "".join(f"<li><code>{esc(item)}</code></li>" for item in extra)

    return (
        f'<div class="relation"><p class="notation"><b>{esc(name)}</b>({", ".join(notation)})</p>'
        f'<table class="schema"><thead><tr><th>Column</th><th>Type</th><th>Constraints</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
        + (f'<ul class="constraints">{extra_html}</ul>' if extra else "")
        + "</div>"
    )


def schema_html(tables: list[str]) -> str:
    return "\n".join(_table_html(name) for name in tables)


# ---------------------------------------------------------------------------
# Assemble the report and print it to PDF
# ---------------------------------------------------------------------------

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
]


def print_to_pdf(html_path: Path, pdf_path: Path) -> bool:
    for browser in (path for path in BROWSERS if Path(path).is_file()):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            output = temp / "ERD.pdf"
            try:
                subprocess.run(
                    [
                        browser,
                        "--headless=new",
                        "--disable-gpu",
                        "--no-pdf-header-footer",
                        f"--user-data-dir={temp / 'profile'}",
                        f"--print-to-pdf={output}",
                        html_path.as_uri(),
                    ],
                    check=True,
                    timeout=60,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            if output.is_file():
                pdf_path.write_bytes(output.read_bytes())
                return True
    return False


def main() -> None:
    documented = set(TABLES_A) | set(TABLES_B)
    views = {t.name for t in Base.metadata.tables.values() if t.info.get("is_view")}
    missing = set(Base.metadata.tables) - views - documented
    if missing:
        sys.exit(f"Add these tables to TABLES_A or TABLES_B: {', '.join(sorted(missing))}")

    svg = er_diagram_svg()
    (DOCS / "er_diagram.svg").write_text(svg, encoding="utf-8")

    report = (DOCS / "report_source.html").read_text(encoding="utf-8")
    report = (
        report.replace("{{ER_DIAGRAM}}", svg)
        .replace("{{SCHEMA_A}}", schema_html(TABLES_A))
        .replace("{{SCHEMA_B}}", schema_html(TABLES_B))
        .replace("{{ENTITY_COUNT}}", str(len(E)))
        .replace("{{RELATIONSHIP_COUNT}}", str(len(RELATIONSHIPS)))
        .replace("{{TABLE_COUNT}}", str(len(documented)))
        .replace("{{BUILD_DATE}}", date.today().isoformat())
    )
    html_path = DOCS / "ERD.html"
    html_path.write_text(report, encoding="utf-8")
    print("Wrote docs/er_diagram.svg and docs/ERD.html")

    if print_to_pdf(html_path, DOCS / "ERD.pdf"):
        print("Wrote docs/ERD.pdf")
    else:
        sys.exit("Could not print with Edge or Chrome. Open docs/ERD.html and print it to docs/ERD.pdf.")


if __name__ == "__main__":
    main()
