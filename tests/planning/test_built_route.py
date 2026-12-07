from datetime import date, timezone
from decimal import Decimal

from backend.catalog.wire import event_model, venue_model
from backend.finance.models import ProfileSnapshot
from backend.finance.repository import FrozenFinance
from backend.ingestion.schedules.partition import instant
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import SQLiteStore
from backend.planning.validation.wire import prepare_v1
from backend.platform import synthetic
from backend.platform.route_builder import PreviewInput, preview


def test_route_report_uses_the_same_geometry_and_mileage_for_each_start_point():
    store = SQLiteStore(":memory:")
    try:
        synthetic.seed(CanonicalPublisher(store))
        with store.transaction() as state:
            events = {row["id"]: event_model(row) for row in state.all("event")}
            venues = {row["id"]: venue_model(row) for row in state.all("venue")}
    finally:
        store.close()

    west = next(event for event in events.values() if event.name == "Synthetic West Game")
    early = next(event for event in events.values() if event.name == "Synthetic Raleigh Football")
    request = PreviewInput.model_validate({
        "originTimeZone": "America/Chicago", "planningTimeZone": "America/Chicago",
        "availability": synthetic.AVAILABILITY,
        "orderedRefs": [{"eventId": west.id}, {"eventId": early.id}],
    })
    home = next(venue.point for venue in venues.values() if venue.name == "Synthetic North Arena")
    plan, snapshot, _ = prepare_v1(request.plan({"id": None, "point": home, "coordinateVersion": None}),
                                  events=events, venues=venues, estimates=(), as_of=instant(synthetic.CLOCK),
                                  network_version=synthetic.NETWORK_VERSION)
    estimator = synthetic.make_estimator()
    finance = FrozenFinance(ProfileSnapshot("default", 1, vehicle_usd_per_mile=Decimal("0.50")), (), (), (), ())
    report_context = events, venues, finance

    home_route = preview(plan, snapshot, estimator, optimize=True, report_context=report_context, origin_name="Home")
    venue_route = preview(plan, snapshot, estimator, optimize=True, report_context=report_context,
                          start_at_first_game=True, game_dates=(date(2026, 12, 4), date(2026, 12, 6)))
    assert home_route["status"] == venue_route["status"] == "feasible", (home_route, venue_route)
    assert venue_route["effectiveZone"] == "America/New_York"
    assert instant(venue_route["effectiveAvailability"]["fromUtc"]).hour == 5
    home_report, venue_report = home_route["report"], venue_route["report"]
    assert home_report["startName"] == "Home"
    assert venue_report["startName"] == "Synthetic Raleigh Field"
    assert [entry["game"] for entry in venue_report["stops"]] == [early.name, west.name]
    assert [entry["driveSeconds"] for entry in venue_report["stops"]][0] == 0
    assert [leg["stopIndex"] for leg in home_report["map"]["legs"]] == [0, 1]
    leg, = venue_report["map"]["legs"]
    assert leg["stopIndex"] == 1
    assert leg["geometry"]["geometry"]["type"] == "LineString"
    assert venue_report["distanceMeters"] == sum(stop["distanceMeters"] for stop in venue_report["stops"])
    assert home_report["distanceMeters"] > venue_report["distanceMeters"] > 0
    assert home_report["ledger"]["operatingCostCents"] > venue_report["ledger"]["operatingCostCents"] > 0
    assert venue_report["stops"][0]["departureUtc"].astimezone(timezone.utc) >= venue_report["stops"][0]["releaseUtc"]
