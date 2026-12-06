from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routing.routes import create_router
from backend.catalog.reader import CatalogReader
from backend.catalog.wire import event_model, venue_model
from backend.ingestion.schedules.partition import instant
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import SQLiteStore
from backend.platform import synthetic


def test_synthetic_seed_publishes_repeatable_catalog_facts():
    store = SQLiteStore(":memory:")
    try:
        publisher = CanonicalPublisher(store)
        assert [(r["status"], r["insertCount"]) for r in synthetic.seed(publisher)] == [
            ("complete", 5), ("complete", 1),
        ]
        reader = CatalogReader(store)
        original = reader.health_facts()
        assert [(r["status"], r["insertCount"]) for r in synthetic.seed(publisher)] == [
            ("superseded", 0), ("superseded", 0),
        ]
        assert reader.health_facts() == original

        events = [event_model(event) for event in original["events"]]
        venues = {row["id"]: venue_model(row) for row in original["venues"].values()}
        assert all(event.revision == 1 for event in events)
        assert all(venue.coordinate_version == 1 for venue in venues.values())
        assert all(row["rightsReference"] == "Synthetic fixture schedule" for row in original["events"])
        terminal = [event for event in events if event.start_utc == instant(synthetic.TERMINAL_START)]
        assert {venues[event.venue_id].locality for event in terminal} == {"Triad, NC", "Central Virginia", "Cape Fear, NC"}
        assert len(terminal) == 3

        filters = synthetic.AVAILABILITY | {"localDateFrom": "2026-12-04", "localDateThrough": "2026-12-06"}
        assert instant(filters["fromUtc"]) > instant(synthetic.CLOCK)
        basketball = reader.search(filters | {"sportIds": ["basketball"]})
        assert basketball["matchingEventCount"] == 4
        assert [event["name"] for event in basketball["unlocatedEvents"]] == ["Synthetic Unlocated Game"]
        snapshot = reader.candidate_snapshot({"bbox": synthetic.REGIONAL_BBOX},
                                             filters | {"sportIds": ["basketball"]}, [], as_of=synthetic.CLOCK)
        assert {item["ref"]["eventId"] for item in snapshot["candidates"]} == {event.id for event in terminal}
        assert {item["reason"] for item in snapshot["excluded"]} == {"unconfirmed_time", "outside_search_scope"}
        assert reader.search(filters | {"sportIds": ["football"]})["matchingEventCount"] == 1
        assert {row["publishedCount"] for row in original["coverage"]} == {1, 5}
        assert {row["publicationState"] for row in original["coverage"]} == {"verified_populated"}
        assert {row["sourceId"] for row in original["freshness"]} == {"synthetic:weekend-schedules"}
        assert synthetic.resolve_origin_zone(synthetic.RALEIGH) == "America/New_York"
        assert synthetic.resolve_origin_zone(synthetic.OUTSIDE_POINT) is None
    finally:
        store.close()


def test_synthetic_graph_keeps_directions_and_typed_coverage_through_w4():
    app = FastAPI()
    app.include_router(create_router(synthetic.make_estimator()))
    raleigh = {"id": None, "point": synthetic.RALEIGH, "coordinateVersion": None}
    west, north, south = (
        {"id": region, "point": synthetic.CORRIDORS[region][0], "coordinateVersion": 1}
        for region in ("west", "north", "south")
    )
    outside = {"id": "outside", "point": synthetic.OUTSIDE_POINT, "coordinateVersion": 1}
    unmapped = raleigh | {"point": {"latitude": 35.79, "longitude": -78.65}}
    pairs = [(raleigh, west), (raleigh, north), (raleigh, south), (west, raleigh),
             (west, north), (raleigh, outside), (raleigh, unmapped)]
    request = {
        "networkVersion": synthetic.NETWORK_VERSION,
        "pairs": [{"origin": origin, "destination": destination, "mode": "drive"} for origin, destination in pairs],
    }
    with TestClient(app) as client:
        estimate_response = client.post("/routes/estimate", json=request)
        geometry_response = client.post("/routes/geometry", json=request)
        wrong_graph = client.post("/routes/estimate", json=request | {"networkVersion": "private-graph"})

    for response in (estimate_response, geometry_response, wrong_graph):
        assert response.status_code == 200, response.text
    estimates = estimate_response.json()["estimates"]
    overlays = geometry_response.json()["legs"]
    assert [(edge["status"], edge["durationSeconds"], edge["distanceMeters"]) for edge in estimates] == [
        ("ok", 7200, 155000), ("ok", 10100, 252000), ("ok", 8200, 198000), ("ok", 7800, 159000),
        ("no_route", None, None), ("out_of_coverage", None, None), ("out_of_coverage", None, None),
    ]
    assert {edge["calculatedAt"] for edge in estimates} == {synthetic.CLOCK}
    assert {edge["source"] for edge in estimates} == {synthetic.ROAD_SOURCE}
    assert [leg["estimate"] for leg in overlays] == estimates
    assert [leg["status"] for leg in overlays] == [edge["status"] for edge in estimates]
    assert overlays[0]["geojson"] == {"type": "LineString", "coordinates": [[-78.64, 35.78], [-80.01, 35.96]]}
    assert overlays[3]["geojson"]["coordinates"] == list(reversed(overlays[0]["geojson"]["coordinates"]))
    assert [leg["geojson"] for leg in overlays[4:]] == [None, None, None]
    assert [leg["reason"] for leg in overlays[4:]] == ["DISCONNECTED", "OUTSIDE_SERVICE_POLYGON", "SYNTHETIC_POINT_UNMAPPED"]
    assert {edge["reason"] for edge in wrong_graph.json()["estimates"]} == {"NETWORK_VERSION_UNAVAILABLE"}
