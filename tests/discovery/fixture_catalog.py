"""Synthetic W2 catalog and coverage examples. No provider payloads."""

from backend.api.discovery.catalog import FixtureCatalog
from backend.api.discovery.models import CompetitionCoverage, Event, RoadCoverage, Venue

ATTRIBUTION = "Synthetic discovery fixture"


def venue(identifier, name, latitude, longitude, zone, locality, teams, parking=None):
    return Venue(
        id=identifier, name=name, locality=locality,
        point={"latitude": latitude, "longitude": longitude},
        timeZone=zone, coordinateVersion=1,
        attribution=ATTRIBUTION, teamIds=teams, parking=parking,
    )


VENUES = {
    row.id: row
    for row in (
        venue("fixture-court", "Pine Campus Court", 35.79, -78.65, "America/New_York",
              "Raleigh, NC", ["owls", "foxes"], {"status": "free", "verifiedAt": "2026-12-01T20:00:00Z"}),
        venue("fixture-field", "Pine Campus Field", 35.801, -78.67, "America/New_York",
              "Raleigh, NC", ["owls", "bears"], {"status": "credential_required", "restrictions": "Staff permit"}),
        venue("fixture-river", "River Arena", 35.999, -78.90, "America/New_York",
              "Durham, NC", ["rivers", "owls"], {"status": "unknown"}),
        venue("fixture-lake", "Lake Pavilion", 41.88, -87.63, "America/Chicago",
              "Chicago, IL", ["otters", "herons"], {"status": "paid"}),
        venue("fixture-overseas", "Harbor Pavilion", 51.507, -0.128, "Europe/London",
              "London, UK", ["otters", "owls"], {"status": "conditional_free", "restrictions": "After 19:00"}),
    )
}


def event(identifier, name, venue_id, start, *, teams=("owls", "foxes"), league="campus-hoops",
          competitions=(), day="2026-12-04", neutral=False, location=None):
    venue = VENUES.get(venue_id)
    return Event(
        id=identifier, name=name, sportId="football" if league == "campus-football" else "basketball",
        leagueId=league, competitionIds=competitions, seasonId="synthetic-2026", teamIds=teams, venueId=venue_id,
        locationLabel=location, venueTimeZone=venue.timeZone if venue else None, localDate=day,
        startUtc=start, timeConfidence="confirmed" if start else "tbd", status="scheduled",
        neutral=neutral, revision=1, attribution=ATTRIBUTION,
    )


EVENTS = (
    event("fixture-a", "Pine Campus opener", "fixture-court", "2026-12-04T22:00:00Z",
          competitions=("regional-playoffs",)),
    event("fixture-b", "Pine Campus evening game", "fixture-court", "2026-12-05T00:00:00Z"),
    event("fixture-c", "Pine Campus date-only game", "fixture-court", None),
    event("fixture-d", "Pine Campus football", "fixture-field", "2026-12-05T18:00:00Z",
          teams=("owls", "bears"), league="campus-football", day="2026-12-05"),
    event("fixture-e", "River rivalry", "fixture-river", "2026-12-05T20:00:00Z",
          teams=("rivers", "owls"), day="2026-12-05"),
    event("fixture-f", "Chicago late game", "fixture-lake", "2026-12-05T00:00:00Z",
          teams=("otters", "herons")),
    event("fixture-g", "London neutral game", "fixture-overseas", "2026-12-05T13:00:00Z",
          teams=("otters", "owls"), day="2026-12-05", neutral=True),
    event("fixture-h", "Regional playoff", None, "2026-12-05T21:00:00Z",
          teams=("rivers", "foxes"), competitions=("regional-playoffs",), day="2026-12-05",
          location="Triangle region · venue unresolved"),
    event("fixture-i", "Unannounced date", None, None, day=None, location="Host pending"),
)


def summary(league, access, publication, freshness, **counts):
    return CompetitionCoverage(
        leagueId=league, seasonId="synthetic-2026", phase="regular",
        fromDate="2026-12-04", throughDate="2026-12-05",
        asOf="2026-12-03T20:00:00Z", access=access, publication=publication,
        freshness=freshness, **counts,
    )


CATALOG = FixtureCatalog(
    version="synthetic-w3-catalog-1", events=EVENTS, venues=VENUES,
    coverage=(
        summary("campus-hoops", "authorized fixture", "partial", "stale", publishedCount=9, matchedCount=7,
                missingCount=2, extraCount=0, venueIdCount=6, pointCount=6, confirmedStartCount=6,
                reference="Synthetic independent source A", verifiedAt="2026-12-02T20:00:00Z"),
        summary("campus-football", "authorized fixture", "complete", "current", publishedCount=1,
                matchedCount=1, missingCount=0, extraCount=0, venueIdCount=1, pointCount=1, confirmedStartCount=1,
                reference="Synthetic independent source B", verifiedAt="2026-12-03T20:00:00Z"),
        summary("empty-league", "authorized fixture", "complete", "current", publishedCount=0, matchedCount=0,
                missingCount=0, extraCount=0, venueIdCount=0, pointCount=0, confirmedStartCount=0,
                reference="Synthetic empty census", verifiedAt="2026-12-03T20:00:00Z", verifiedEmptyImport=True),
        summary("future-league", "unavailable fixture", "unpublished", "unknown"),
    ),
    roads=RoadCoverage(status="available", networkVersion="synthetic-regional-1",
                       description="Synthetic Triangle-region graph. Chicago and London are outside this graph."),
)
