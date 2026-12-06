import csv
import io
from html.parser import HTMLParser

from backend.exports.itinerary import HEADERS, serialize, untimed_windows


def sample():
    game = {"eventId": "synthetic-fixture", "sessionId": "one"}
    second_session = {"eventId": "synthetic-fixture", "sessionId": "two"}
    untimed = {"eventId": "synthetic-unscheduled"}
    windows = [
        {"assignmentRef": assignment, "label": label, "location": "Gym, Entry; West\r\nSecond floor",
         "startUtc": "2026-11-01T06:30:00Z", "endUtc": "2026-11-01T08:30:00Z"}
        for assignment, label in ((game, "=SUM(4,2)<script>"), (second_session, "é節" * 30))
    ]
    return {
        "id": "synthetic-trip", "version": 3, "title": "<img src=x onerror=hello()>",
        "updatedAt": "2026-11-01T00:00:00Z",
        "plan": {"orderedRefs": [game, second_session, untimed]},
        "exportPermissions": {"allowedAssignments": [game, second_session], "includeFinancials": True,
                              "includeItineraryDetails": True},
        "approved": {
            "assessmentTime": "2026-11-01T00:03:00Z", "freshness": "current", "validation": {"status": "feasible"},
            "snapshot": {"stops": windows, "workWindows": windows, "assumptions": [" @not_a_formula"],
                         "travel": [{"label": "Rail", "detail": "110 minutes"}]},
            "ledger": {"grossCents": 11247, "netCents": None, "lines": [
                {"label": "Work", "amountCents": 11247, "unit": "USD cents", "valuation": "forecast"},
                {"label": "Toll", "amountCents": -400, "valuation": "actual"},
                {"label": "Parking", "amountCents": None, "valuation": "unknown", "reason": "Not published"},
            ]},
        },
        "assessment": {"assessmentTime": "2026-11-01T00:10:00Z", "freshness": "stale",
                       "validation": {"status": "infeasible"}},
    }


class Table(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.rows = []
        self.row = []
        self.cell = None
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        if tag in ("th", "td"):
            self.cell = ""

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag in ("th", "td"):
            self.row.append(self.cell.replace("\r\n", "\n"))
            self.cell = None
        if tag == "tr":
            self.rows.append(self.row)
            self.row = []


def test_table_formats_share_all_rows_and_escape():
    snapshot = sample()
    csv_text = serialize(snapshot, "csv").decode()
    csv_rows = list(csv.reader(io.StringIO(csv_text)))
    html = serialize(snapshot, "html").decode()
    assert "<script>" not in html and "<img" not in html
    assert csv_rows[0] == list(HEADERS)
    assert csv_rows[8][1] == "'=SUM(4,2)<script>"
    assert any(row[-1] == "' @not_a_formula" for row in csv_rows)
    assert [row for row in csv_rows if row[0] == "Ledger"][1][5] == "-400"
    normalized = [[value.removeprefix("'").replace("\r\n", "\n") for value in row] for row in csv_rows]
    assert normalized == Table(html).rows
    assert ["Total", "Net", "", "", "", "", "USD cents", "unknown", ""] in normalized
    assert ["Snapshot", "Current freshness", "", "", "", "", "", "", "stale"] in normalized


def test_ics_uses_stable_session_ids_folded_unicode_utc_and_no_money():
    snapshot = sample()
    raw = serialize(snapshot, "ics")
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    calendar = raw.decode().replace("\r\n ", "")
    assert calendar.count("BEGIN:VEVENT") == 2
    assert len({line for line in calendar.splitlines() if line.startswith("UID:")}) == 2
    assert "DTSTART:20261101T063000Z" in calendar
    assert "DTEND:20261101T083000Z" in calendar
    assert "LOCATION:Gym\\, Entry\\; West\\nSecond floor" in calendar
    assert "Current freshness stale" in calendar
    assert "11247" not in calendar and "Parking" not in calendar
    assert untimed_windows(snapshot) == 1
    later = serialize({**snapshot, "version": 4}, "ics").decode().replace("\r\n ", "")
    assert {line for line in later.splitlines() if line.startswith("UID:")} == {
        line for line in calendar.splitlines() if line.startswith("UID:")
    }
    assert "SEQUENCE:4" in later
    snapshot["exportPermissions"] = {}
    assert "BEGIN:VEVENT" not in serialize(snapshot, "ics").decode()
    assert "11247" not in serialize(snapshot, "csv").decode()
