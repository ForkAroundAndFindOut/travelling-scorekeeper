"""Adapt the W2 reader to W3's discovery service protocol."""

from datetime import date, timedelta

from .reader import InvalidCursor, _digest, upcoming
from backend.ingestion.schedules.partition import instant


class DiscoveryCatalog:
    def __init__(self, reader, *, models, road_coverage, clock, cursor_error=InvalidCursor):
        self.reader = reader
        self.models = models
        self.road_coverage = road_coverage
        self.clock = clock
        self.cursor_error = cursor_error

    @staticmethod
    def _filters(value):
        raw = value.model_dump(mode="json", exclude_none=True, exclude_defaults=True, exclude={"leagueId", "leagueIds"})
        if value.selected_league_ids:
            raw["leagueIds"] = list(value.selected_league_ids)
        for field in ("sportId", "teamId"):
            if field in raw:
                raw[field + "s"] = [raw.pop(field)]
        return raw

    def _venue(self, venue):
        if venue is None:
            return None
        return self.models.Venue(
            id=venue["id"], name=venue["name"], locality=venue["city"], address=venue["address"],
            point=venue["point"], entrance=venue["entrance"], timeZone=venue["timeZone"],
            coordinateVersion=str(venue["coordinateVersion"]) if venue["coordinateVersion"] else None,
            websiteUrl=venue["website"], attribution=venue["provenance"],
        )

    def _event(self, event, now):
        return self.models.Event(
            **{name: event[name] for name in (
                "id", "name", "sportId", "leagueId", "seasonId", "venueId", "venueTimeZone",
                "startUtc", "endUtc", "timeConfidence",
            )},
            localDate=event["localDate"] or event.get("sourceLocalDate"),
            competitionIds=event.get("competitionIds", ()),
            teamIds=tuple(p["teamId"] for p in event["participants"] or [] if p.get("teamId")),
            status=event["gameStatus"], neutral=event["neutralSite"], revision=str(event["revision"]),
            planningAvailable=upcoming(event, now),
            attribution=event["rightsReference"],
        )

    def _row(self, event, venue, now, distance=None):
        return self.models.DiscoveryEvent(event=self._event(event, now), venue=self._venue(venue), distanceMeters=distance)

    def _coverage(self, facts):
        now = instant(self.clock())
        rows = []
        for item in facts["coverage"]:
            scope = ("competitionId", "seasonId", "phase", "from", "until")
            matches = [record for record in facts["freshness"] if record.get("partition") and all(
                record["partition"][key] == item[key] for key in scope
            )]
            checkpoint = max(matches, key=lambda row: row["lastGoodAt"] or "", default={})
            verified = checkpoint.get("sourceUpdatedAt") or checkpoint.get("lastGoodAt")
            target = checkpoint.get("refreshTargetSeconds")
            if verified and target:
                fresh = "current" if now - instant(verified) <= timedelta(seconds=target * 2) else "stale"
            else:
                fresh = "unknown"
            publication = item["publicationState"]
            empty = publication == "verified_empty"
            publication = {"verified_empty": "complete", "verified_populated": "complete",
                           "unpublished": "unpublished", "partial": "partial", "capped": "partial",
                           "review": "partial"}.get(publication, "unknown")
            rows.append(self.models.CompetitionCoverage(
                leagueId=item["competitionId"], seasonId=item["seasonId"], phase=item["phase"],
                fromDate=item["from"], throughDate=date.fromisoformat(item["until"]) - timedelta(days=1),
                asOf=item["asOf"], access=item["sourceAccess"], publication=publication,
                freshness=fresh, publishedCount=item["publishedCount"], matchedCount=item["matchCount"],
                missingCount=len(item["missingIds"]) if item["missingIds"] is not None else None,
                extraCount=len(item["extraIds"]) if item["extraIds"] is not None else None,
                venueIdCount=item["venueIdentityCount"], pointCount=item["venuePointCount"],
                confirmedStartCount=item["confirmedStartCount"], reference=item["evidenceReference"],
                verifiedAt=item["verifiedAt"], verifiedEmptyImport=empty,
            ))
        return rows

    def search(self, filters, bbox, origin, cursor, limit, page_by):
        now = instant(self.clock())
        try:
            page = self.reader.search(
                self._filters(filters), bbox, origin.model_dump() if origin else None, cursor,
                limit=limit, page_by=page_by, upcoming_at=now,
            )
        except InvalidCursor as error:
            raise self.cursor_error(str(error)) from error

        def badges(groups):
            return [self.models.LocatedVenue(
                venue=self._venue(row["venue"]), distanceMeters=row["distanceMeters"], eventCount=row["eventCount"],
                eventIds=row["eventIds"],
            ) for row in groups]

        league_ids = filters.selected_league_ids
        coverage = self._coverage(page)
        return self.models.DiscoveryPage(
            catalogVersion=page["catalogVersion"], totalEvents=page["matchingEventCount"],
            totalVenues=page["matchingVenueCount"], totalUnlocated=page["unlocatedEventCount"],
            mapVenues=badges(page["mapGroups"]), venues=badges(page["groups"]),
            events=[self._row(row["event"], row["venue"], now, row["distanceMeters"]) for row in page["events"]],
            unlocated=[self._row(event, None, now) for event in page["unlocatedEvents"]],
            nextCursor=page["nextCursor"],
            coverage=[row for row in coverage if not league_ids or row.leagueId in league_ids],
            roadCoverage=self.road_coverage(),
        )

    def get_venue(self, venue_id, filters):
        now = instant(self.clock())
        row = self.reader.discovery_venue(venue_id, self._filters(filters), upcoming_at=now)
        if not row:
            return None
        return self.models.VenueDetail(venue=self._venue(row["venue"]),
                                       events=[self._event(event, now) for event in row["events"]])

    def get_event(self, event_id):
        row = self.reader.discovery_event(event_id)
        return self._row(row["event"], row["venue"], instant(self.clock())) if row else None

    def data_health(self):
        facts = self.reader.health_facts()
        version = _digest([[(e["id"], e["revision"]) for e in facts["events"]],
                           [(v["id"], v["revision"]) for v in facts["venues"].values()]])
        unknown_dates, unresolved = [], []
        now = instant(self.clock())
        for event in facts["events"]:
            venue = facts["venues"].get(event["venueId"])
            if not (event["localDate"] or event["startUtc"] or event.get("sourceLocalDate")):
                row = self._row(event, venue, now)
                unknown_dates.append(row)
            elif upcoming(event, now) and (not venue or not venue["point"]):
                unresolved.append(self._row(event, venue, now))
        return self.models.DataHealth(catalogVersion=version, coverage=self._coverage(facts),
                                      roadCoverage=self.road_coverage(), unknownDateEvents=unknown_dates,
                                      unresolvedEvents=unresolved)
