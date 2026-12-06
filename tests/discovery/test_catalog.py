from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.discovery.router import create_router
from fixture_catalog import CATALOG

API = FastAPI()
API.include_router(create_router(CATALOG))
CLIENT = TestClient(API)
WINDOW = {
    "fromUtc": "2026-12-04T06:00:00Z",
    "untilUtc": "2026-12-06T00:00:00Z",
    "localDateFrom": "2026-12-04",
    "localDateThrough": "2026-12-05",
}
LOCAL = {"bbox": "-80,35,-77,37", "originLatitude": 35.79, "originLongitude": -78.65}


def test_counts_before_paging_and_distance_order():
    params = WINDOW | LOCAL | {"limit": 2}
    result = CLIENT.get("/events", params=params).json()
    assert (result["totalEvents"], result["totalVenues"], result["totalUnlocated"]) == (5, 3, 1)
    assert result["mapVenues"][0]["eventCount"] == 3
    assert [row["event"]["id"] for row in result["events"]] == ["fixture-a", "fixture-b"]
    assert all(row["distanceMeters"] == 0 for row in result["events"])
    assert result["unlocated"][0]["distanceMeters"] is None
    next_params = params | {"cursor": result["nextCursor"]}
    next_page = CLIENT.get("/events", params=next_params).json()
    assert [row["event"]["id"] for row in next_page["events"]] == ["fixture-c", "fixture-d"]
    changed_zone = CLIENT.get("/events", params=next_params | {"bbox": "-90,40,-85,44"})
    assert changed_zone.status_code == 422 and changed_zone.json()["code"] == "INVALID_CURSOR"
    assert CLIENT.get("/events", params=params | {"cursor": "invalid"}).status_code == 422


def test_exact_bound_and_explicit_local_date_are_independent():
    date_range = {"localDateFrom": "2026-12-04", "localDateThrough": "2026-12-04"}
    exact = {"fromUtc": "2026-12-04T22:00:00Z", "untilUtc": "2026-12-05T00:00:00Z"}
    for date_parameters, expected in (({}, ["fixture-a"]), (date_range, ["fixture-a", "fixture-c"])):
        page = CLIENT.get("/events", params=exact | date_parameters).json()
        assert [row["event"]["id"] for row in page["events"]] == expected
    assert CLIENT.get("/events", params={"fromUtc": "2026-12-04T21:00:00-05:00"}).status_code == 422
    assert CLIENT.get("/events", params={"localDateFrom": "2026-12-04"}).status_code == 422


def test_filters_and_international_neutral_detail_ignore_road_bounds():
    params = WINDOW | {"sportId": "basketball", "leagueId": "campus-hoops", "teamId": "otters"}
    page = CLIENT.get("/events", params=params).json()
    assert [row["event"]["id"] for row in page["events"]] == ["fixture-f", "fixture-g"]
    assert page["roadCoverage"]["networkVersion"] == "synthetic-regional-1"
    assert page["events"][1]["event"]["neutral"]
    assert page["events"][1]["venue"]["timeZone"] == "Europe/London"
    assert CLIENT.get("/events/fixture-g").json()["venue"]["id"] == "fixture-overseas"
    assert CLIENT.get("/venues/fixture-court", params=WINDOW).json()["events"][0]["id"] == "fixture-a"
    assert CLIENT.get("/events/unknown").status_code == 404


def test_repeated_league_filters_apply_to_events_venues_and_coverage():
    league_ids = ["campus-football", "regional-playoffs", "empty-league"]
    params = WINDOW | LOCAL | {"leagueIds": league_ids, "limit": 1}
    page = CLIENT.get("/events", params=params).json()
    assert (page["totalEvents"], page["totalVenues"], page["totalUnlocated"]) == (2, 2, 1)
    assert page["events"][0]["event"]["id"] == "fixture-a"
    assert page["unlocated"][0]["event"]["id"] == "fixture-h"
    assert {row["leagueId"] for row in page["coverage"]} == {"campus-football", "empty-league"}

    cursor_params = params | {"cursor": page["nextCursor"]}
    same_leagues = [*reversed(league_ids), "regional-playoffs"]
    next_page = CLIENT.get("/events", params=cursor_params | {"leagueIds": same_leagues}).json()
    assert next_page["events"][0]["event"]["id"] == "fixture-d"
    changed_leagues = CLIENT.get("/events", params=cursor_params | {"leagueIds": league_ids[:-1]})
    assert changed_leagues.status_code == 422 and changed_leagues.json()["code"] == "INVALID_CURSOR"

    venues = CLIENT.get("/venues", params=params).json()
    assert {row["venue"]["id"] for row in venues["mapVenues"]} == {"fixture-court", "fixture-field"}
    detail = CLIENT.get("/venues/fixture-court", params=params).json()
    assert [event["id"] for event in detail["events"]] == ["fixture-a"]


def test_legacy_league_filter_uses_the_same_matching_and_cursor_as_repeated_filter():
    params = WINDOW | LOCAL | {"limit": 1}
    legacy = CLIENT.get("/events", params=params | {"leagueId": "campus-hoops"}).json()
    repeated = CLIENT.get("/events", params=params | {"leagueIds": ["campus-hoops"]}).json()
    assert legacy == repeated and legacy["nextCursor"]
    mixed = CLIENT.get("/events", params=params | {
        "leagueId": "regional-playoffs", "leagueIds": ["campus-football"],
    }).json()
    assert (mixed["totalEvents"], mixed["totalUnlocated"]) == (2, 1)


def test_unknown_and_verified_empty_are_separate():
    result = CLIENT.get("/discovery/data-health").json()
    empty, unavailable = result["coverage"][2:]
    assert empty["publishedCount"] == 0 and empty["verifiedEmptyImport"]
    assert unavailable["publishedCount"] is None and unavailable["publication"] == "unpublished"
    assert result["coverage"][0]["freshness"] == "stale"
    assert result["unknownDateEvents"][0]["event"]["id"] == "fixture-i"
    assert CLIENT.get("/events").headers["Cache-Control"] == "no-store"


def test_wrapped_viewport_distinguishes_longitude_from_latitude():
    params = WINDOW | {"bbox": "170,-90,-170,90"}
    assert CLIENT.get("/events", params=params).json()["totalVenues"] == 0
    assert CLIENT.get("/events", params={"bbox": "nan,-90,180,90"}).status_code == 422


def test_search_area_and_unlocated_filters():
    assert CLIENT.get("/events", params={"radiusMiles": 1}).status_code == 422
    result = CLIENT.get("/events", params=WINDOW | LOCAL | {"radiusMiles": 1, "includeUnlocated": False})
    assert result.status_code == 200
    page = result.json()
    assert (page["totalEvents"], page["totalVenues"], page["totalUnlocated"]) == (3, 1, 0)
    assert {row["event"]["id"] for row in page["events"]} == set(page["mapVenues"][0]["eventIds"])
    assert not page["unlocated"]
