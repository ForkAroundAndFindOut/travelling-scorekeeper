"""Serialize the approved itinerary revision and the current assessment labels."""

import csv
import io
import re
from html import escape
from typing import Any

from backend.itineraries.model import Json, fingerprint, instant, ref_key


HEADERS = ("Section", "Item", "Start UTC", "End UTC", "Location", "Amount cents", "Unit", "Status", "Detail")
CONTENT_TYPES = {"csv": "text/csv", "html": "text/html", "ics": "text/calendar"}
FORMULA = re.compile(r"^[\t\r\n]|^[\s\ufeff]*[=+@-]")


def _validation(assessment: Json) -> str:
    validation = assessment.get("validation") or {}
    return validation.get("status") or assessment.get("status") or "pending"


def _approved(view: Json) -> Json:
    return view.get("approved") or {}


def _metadata(view: Json) -> list[tuple[str, Any]]:
    approved = _approved(view)
    current = view.get("assessment") or {}
    return [
        ("Revision", view["version"]),
        ("Approved assessment time", approved.get("assessmentTime")),
        ("Approved validation", _validation(approved)),
        ("Approved freshness", approved.get("freshness", "pending")),
        ("Current assessment time", current.get("assessmentTime")),
        ("Current validation", _validation(current)),
        ("Current freshness", current.get("freshness", "pending")),
    ]


def _allowed(view: Json, items: list[Json]) -> list[Json]:
    permissions = view.get("exportPermissions", {})
    allowed = {ref_key(ref) for ref in permissions.get("allowedAssignments", [])}
    return [item for item in items if item.get("assignmentRef") and ref_key(item["assignmentRef"]) in allowed]


def _table(view: Json) -> list[list[Any]]:
    approved = _approved(view)
    snapshot = approved.get("snapshot") or {}
    permissions = view.get("exportPermissions", {})
    rows = [["Snapshot", label, "", "", "", "", "", "", value] for label, value in _metadata(view)]
    for item in _allowed(view, snapshot.get("stops", [])):
        rows.append(["Stop", item["label"], item.get("startUtc"), item.get("endUtc"),
                     item.get("location"), "", "", item.get("status"), ""])
    if permissions.get("includeItineraryDetails"):
        for item in snapshot.get("travel", []):
            rows.append(["Travel", item["label"], item.get("startUtc"), item.get("endUtc"),
                         item.get("location"), "", item.get("unit"), item.get("status"), item.get("detail")])
        for assumption in snapshot.get("assumptions", []):
            rows.append(["Assumption", "", "", "", "", "", "", "", assumption])
    if permissions.get("includeFinancials") and approved.get("ledger"):
        ledger = approved["ledger"]
        totals = ledger.get("totals") or [
            {"label": label, "amountCents": ledger[field], "valuation": "forecast"}
            for field, label in (
                ("workPayCents", "Work pay"), ("travelPayCents", "Travel pay"),
                ("reimbursementCents", "Reimbursements"), ("grossCents", "Gross"),
                ("operatingCostCents", "Operating costs"), ("knownExpenseCents", "Known expenses"),
                ("netCents", "Net"), ("netPerCommittedHourCents", "Net per committed hour"),
            ) if field in ledger
        ]
        for section, group in (("Ledger", ledger.get("lines", [])), ("Total", totals)):
            for line in group:
                amount = line.get("amountCents")
                rows.append([section, line.get("label") or line.get("kind"), "", "", "", amount,
                             line.get("unit") or "USD cents",
                             "unknown" if amount is None else line.get("valuation") or line.get("status", "forecast"),
                             line.get("reason") or line.get("detail")])
    return rows


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, str) and FORMULA.match(value):
        return "'" + value
    return value


def _csv(view: Json) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(HEADERS)
    writer.writerows([_csv_value(cell) for cell in row] for row in _table(view))
    return stream.getvalue()


def _html(view: Json) -> str:
    header = "".join(f'<th scope="col">{escape(column)}</th>' for column in HEADERS)
    rows = "".join("<tr>" + "".join(f"<td>{escape(str('' if cell is None else cell))}</td>" for cell in row)
                   + "</tr>" for row in _table(view))
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><title>Itinerary revision</title>'
        '<style>body{font:1rem system-ui;margin:1.5rem}table{border-collapse:collapse;width:100%}'
        'td,th{border:1px solid #aaa;padding:.4rem;text-align:left;overflow-wrap:anywhere}'
        '@media print{tr{break-inside:avoid}thead{display:table-header-group}}</style>'
        f'<h1>{escape(view["title"])}</h1><table><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table></html>'
    )


def _ical_text(value: Any) -> str:
    return (str(value).replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n")
            .replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;"))


def _fold(line: str) -> str:
    parts = []
    current = ""
    length = 0
    for character in line:
        size = len(character.encode())
        if length + size > 75:
            parts.append(current)
            current = " "
            length = 1
        current += character
        length += size
    return "\r\n".join([*parts, current])


def _stamp(value: str) -> str:
    return instant(value, "workWindow").strftime("%Y%m%dT%H%M%SZ")


def untimed_windows(view: Json) -> int:
    snapshot = _approved(view).get("snapshot") or {}
    windows = snapshot.get("workWindows", [])
    timed = {ref_key(window["assignmentRef"]) for window in windows if window.get("startUtc") and window.get("endUtc")}
    return sum(ref_key(ref) not in timed for ref in view["plan"]["orderedRefs"])


def _ics(view: Json) -> str:
    approved = _approved(view)
    snapshot = approved.get("snapshot") or {}
    metadata = _metadata(view)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Travelling Scorekeeper//Itinerary//EN", "CALSCALE:GREGORIAN"]
    for label, value in metadata:
        if value is not None:
            lines.append(f"X-TS-{label.replace(' ', '-').upper()}:{_ical_text(value)}")
    emitted = set()
    for window in _allowed(view, snapshot.get("workWindows", [])):
        if not window.get("startUtc") or not window.get("endUtc"):
            continue
        ref = ref_key(window["assignmentRef"])
        if ref in emitted:
            continue
        emitted.add(ref)
        uid = fingerprint([view["id"], ref]) + "@travelling-scorekeeper"
        details = "\n".join(f"{label} {value}" for label, value in metadata if value is not None)
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"SEQUENCE:{view['version']}",
            f"DTSTAMP:{_stamp(approved.get('assessmentTime') or view['updatedAt'])}",
            f"DTSTART:{_stamp(window['startUtc'])}",
            f"DTEND:{_stamp(window['endUtc'])}",
            f"SUMMARY:{_ical_text(window['label'])}",
            f"DESCRIPTION:{_ical_text(details)}",
        ])
        if window.get("location"):
            lines.append(f"LOCATION:{_ical_text(window['location'])}")
        lines.append("END:VEVENT")
    return "\r\n".join(map(_fold, [*lines, "END:VCALENDAR", ""]))


def serialize(view: Json, format: str) -> bytes:
    return {"csv": _csv, "html": _html, "ics": _ics}[format](view).encode("utf-8")
