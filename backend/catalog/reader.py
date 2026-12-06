"""Read global catalog snapshots independently of road graph availability."""

import base64
from datetime import date
import hashlib
import json
from math import asin, cos, floor, radians, sin, sqrt
from zoneinfo import ZoneInfo

from backend.ingestion.schedules.partition import instant
from backend.ingestion.schedules.storage import encode
from backend.venues.resolver import point


_CANDIDATE_STATUS = {"cancelled", "postponed", "completed", "in_progress"}


class InvalidCursor(ValueError):
    pass


def _digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def _bounds(bbox):
    if bbox is None:
        return None
    west, south, east, north = bbox
    point({"latitude": south, "longitude": west})
    point({"latitude": north, "longitude": east})
    if south > north:
        raise ValueError("Bounding box south exceeds north")
    return west, south, east, north


def _contains(bbox, loc):
    if bbox is None:
        return True
    west, south, east, north = bbox
    lat, lon = loc["latitude"], loc["longitude"]
    longitude_ok = west <= lon <= east if west <= east else lon >= west or lon <= east
    return south <= lat <= north and longitude_ok


def _distance(origin, destination):
    if origin is None:
        return None
    lat1, lat2 = [radians(p["latitude"]) for p in (origin, destination)]
    lon1, lon2 = [radians(p["longitude"]) for p in (origin, destination)]
    term = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return floor(2 * 6371008.8 * asin(sqrt(min(term, 1))) + 0.5)


def _filter_times(filters):
    first, end = [instant(filters[k]) if filters.get(k) else None for k in ("fromUtc", "untilUtc")]
    local_first, local_through = [date.fromisoformat(filters[k]) if filters.get(k) else None
                                  for k in ("localDateFrom", "localDateThrough")]
    if ((first is None) != (end is None) or first is not None and first >= end
            or (local_first is None) != (local_through is None)
            or local_first is not None and local_first > local_through):
        raise ValueError("Invalid catalog time range")
    return first, end, local_first, local_through


def upcoming(event, now):
    if event.get("gameStatus") in _CANDIDATE_STATUS:
        return False
    if event.get("startUtc"):
        return instant(event["startUtc"]) >= now
    day = event.get("localDate") or event.get("sourceLocalDate")
    if not day:
        return False
    zone = event.get("venueTimeZone")
    today = now.astimezone(ZoneInfo(zone)).date() if zone else now.date()
    return date.fromisoformat(day) >= today


def _matches(event, filters, ranges):
    for field, key in (("sportId", "sportIds"), ("seasonId", "seasonIds")):
        if filters.get(key) and event.get(field) not in filters[key]:
            return False
    competition_ids = event.get("competitionIds") or ()
    if filters.get("leagueIds") and not set(filters["leagueIds"]).intersection(
        (event.get("leagueId"), *competition_ids)
    ):
        return False
    if filters.get("competitionIds") and not set(competition_ids).intersection(filters["competitionIds"]):
        return False
    if filters.get("teamIds") and not set(filters["teamIds"]).intersection(
        member.get("teamId") for member in event.get("participants") or []
    ):
        return False
    first, end, local_first, local_through = ranges
    if event.get("startUtc"):
        return first is None or first <= instant(event["startUtc"]) < end
    day = event.get("localDate") or event.get("sourceLocalDate")
    if day and local_first is not None:
        return local_first <= date.fromisoformat(day) <= local_through
    return first is None and local_first is None


def _identity(ref):
    return ref["eventId"], ref.get("sessionId")


def _find_ref(state, ref):
    event = state.get("event", ref["eventId"])
    session_id = ref.get("sessionId")
    if event is None:
        return None, None
    session = next((item for item in event.get("sessions", []) if item["id"] == session_id), None)
    if session_id and session is None or not session_id and event["eventKind"] == "tournament":
        return event, None
    return event, session or event


class CatalogReader:
    def __init__(self, store, *, resolve_zone=None, freshness=None):
        self.store = store
        self.resolve_zone = resolve_zone
        self.freshness = freshness

    def origin_time_zone(self, origin):
        validated = point(origin)
        if validated is None:
            raise ValueError("Origin point is required")
        return self.resolve_zone(validated) if self.resolve_zone else None

    def search(self, filters=None, bbox=None, origin=None, cursor=None, *, limit=50, page_by="venues", upcoming_at=None):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Venue page limit must be 1 through 200")
        if page_by not in {"events", "venues"}:
            raise ValueError("Page by events or venues")
        filters, bbox, origin = filters or {}, _bounds(bbox), point(origin)
        ranges = _filter_times(filters)
        radius = filters.get("radiusMiles")
        if radius is not None and origin is None:
            raise ValueError("A radius requires an origin")
        with self.store.transaction() as state:
            events, venues = self._discovery_rows(state, bbox)
            coverage = state.all("catalog_coverage")
            freshness = self._freshness(state)
        grouped = {}
        unlocated = []
        for event in sorted(events, key=lambda row: (row.get("startUtc") or row.get("localDate") or "", row["id"])):
            if upcoming_at is not None and not upcoming(event, upcoming_at):
                continue
            if not _matches(event, filters, ranges):
                continue
            if not any(event.get(key) for key in ("startUtc", "localDate", "sourceLocalDate")):
                continue
            venue = venues.get(event.get("venueId"))
            if not venue or not venue.get("point"):
                if filters.get("includeUnlocated", True):
                    unlocated.append(event)
            elif _contains(bbox, venue["point"]):
                grouped.setdefault(venue["id"], []).append(event)
        groups = [{"venue": venues[venue_id], "events": games, "eventCount": len(games),
                   "eventIds": sorted(event["id"] for event in games),
                   "distanceMeters": _distance(origin, venues[venue_id]["point"])}
                  for venue_id, games in grouped.items()]
        if radius is not None:
            groups = [group for group in groups if group["distanceMeters"] <= radius * 1609.344]
        groups.sort(key=lambda group: (group["distanceMeters"] or 0, group["venue"]["id"]))
        fingerprint = _digest([
            filters, bbox, origin, limit, page_by,
            [(g["venue"]["id"], g["venue"]["revision"],
              [(e["id"], e["revision"]) for e in g["events"]]) for g in groups],
            [(e["id"], e["revision"]) for e in unlocated],
        ])
        event_rows = []
        if page_by == "events":
            event_rows = sorted(
                ({"event": event, "venue": g["venue"], "distanceMeters": g["distanceMeters"]}
                 for g in groups for event in g["events"]),
                key=lambda row: (row["distanceMeters"] or 0, row["event"]["id"]),
            )
        length = max(len(event_rows) if page_by == "events" else len(groups), len(unlocated))
        offset = self._offset(cursor, fingerprint, length)
        stop = offset + limit
        next_cursor = None
        if stop < length:
            next_cursor = base64.urlsafe_b64encode(encode([fingerprint, stop]).encode()).decode()
        return {
            "groups": groups[offset:stop] if page_by == "venues" else [],
            "events": event_rows[offset:stop], "unlocatedEvents": unlocated[offset:stop],
            "mapGroups": [{key: value for key, value in g.items() if key != "events"} for g in groups],
            "matchingEventCount": sum(group["eventCount"] for group in groups),
            "matchingVenueCount": len(groups), "unlocatedEventCount": len(unlocated),
            "nextCursor": next_cursor, "limit": limit, "coverage": coverage, "freshness": freshness,
            "catalogVersion": _digest([(e["id"], e["revision"]) for e in sorted(events, key=lambda row: row["id"])]
                                      + [(v["id"], v["revision"]) for v in sorted(venues.values(), key=lambda row: row["id"])]),
        }

    @staticmethod
    def _offset(cursor, expected_fingerprint, length):
        if cursor is None:
            return 0
        try:
            fingerprint, offset = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        except (ValueError, TypeError) as error:
            raise InvalidCursor("Invalid catalog cursor") from error
        if fingerprint != expected_fingerprint or type(offset) is not int or not 0 < offset < length:
            raise InvalidCursor("Catalog cursor is invalid for this search snapshot")
        return offset

    def _freshness(self, state, *, through=None):
        if self.freshness:
            return self.freshness(state)
        checkpoints = state.all("checkpoint")
        if through is not None:
            latest = {}
            for row in state.all("checkpoint_history"):
                seen = instant(row["attemptAt"])
                key = (row["sourceId"], encode(row["partition"]))
                if seen <= through and (key not in latest or seen > instant(latest[key]["attemptAt"])):
                    latest[key] = row
            checkpoints = [latest[key] for key in sorted(latest)]
        return [{key: row.get(key) for key in
                 ("partition", "sourceId", "status", "lastGoodAt", "sourceUpdatedAt", "nextDueAt", "refreshTargetSeconds")}
                for row in checkpoints if row.get("attemptAt")]

    @staticmethod
    def _discovery_rows(state, bbox):
        if state.placeholder == "?" or bbox is None:
            return state.all("event"), {v["id"]: v for v in state.all("venue")}
        west, south, east, north = bbox
        boxes = [(west, south, east, north)] if west <= east else [
            (west, south, 180, north), (-180, south, east, north),
        ]
        intersects = " OR ".join(
            ["TS_catalog_venue_point(body) && ST_MakeEnvelope(?, ?, ?, ?, 4326)"] * len(boxes)
        )
        rows = state.execute(
            "WITH located AS (SELECT body FROM schedule_catalog_state WHERE kind = 'venue' "
            "AND TS_catalog_venue_point(body) IS NOT NULL AND (" + intersects + ")) "
            "SELECT event.body, matched.body FROM schedule_catalog_state event "
            "LEFT JOIN schedule_catalog_state venue ON venue.kind = 'venue' "
            "AND venue.identity = jsonb_build_array(event.body::jsonb ->> 'venueId')::text "
            "LEFT JOIN located matched ON matched.body::jsonb ->> 'id' = event.body::jsonb ->> 'venueId' "
            "WHERE event.kind = 'event' AND (matched.body IS NOT NULL OR TS_catalog_venue_point(venue.body) IS NULL)",
            *(coordinate for box in boxes for coordinate in box),
        )
        events, venues = [], {}
        for raw_event, raw_venue in rows:
            events.append(json.loads(raw_event))
            if raw_venue:
                venue = json.loads(raw_venue)
                venues[venue["id"]] = venue
        return events, venues

    def get_event(self, event_id):
        with self.store.transaction() as state:
            return state.get("event", event_id)

    def get_venue(self, venue_id):
        with self.store.transaction() as state:
            return state.get("venue", venue_id)

    def discovery_venue(self, venue_id, filters, *, upcoming_at=None):
        ranges = _filter_times(filters)
        with self.store.transaction() as state:
            venue = state.get("venue", venue_id)
            if not venue:
                return None
            events = [event for event in state.all("event") if event.get("venueId") == venue_id
                      and (upcoming_at is None or upcoming(event, upcoming_at))
                      and _matches(event, filters, ranges)]
            return {"venue": venue, "events": events}

    def discovery_event(self, event_id):
        with self.store.transaction() as state:
            event = state.get("event", event_id)
            return {"event": event, "venue": state.get("venue", event["venueId"])} if event else None

    def health_facts(self):
        with self.store.transaction() as state:
            events, venues = self._discovery_rows(state, None)
            return {"events": events, "venues": venues, "coverage": state.all("catalog_coverage"),
                    "freshness": self._freshness(state)}

    def get_events(self, refs):
        with self.store.transaction() as state:
            found, missing = [], []
            for ref in refs:
                event, selection = _find_ref(state, ref)
                if not selection:
                    missing.append(ref)
                    continue
                venue_id = selection.get("venueId") or event.get("venueId")
                found.append({"ref": ref, "event": event, "session": selection if selection is not event else None,
                              "venue": state.get("venue", venue_id)})
            return {"items": found, "missingRefs": missing}

    def candidate_snapshot(self, scope, filters, required_refs, *, as_of):
        clock = instant(as_of)
        filters = filters or {}
        scope = scope or {}
        bbox = _bounds(scope.get("bbox"))
        ranges = _filter_times(filters)
        required = {_identity(ref): ref for ref in required_refs}
        with self.store.transaction() as state:
            all_events = self._as_of(
                state.all("event"), state.all("event_revision"), clock, "verifiedAt",
            )
            all_venues = self._as_of(
                state.all("venue"), state.all("venue_revision"), clock, "recordedAt", nested="venue",
            )
            rows = {}
            for event in all_events.values():
                if event["eventKind"] == "tournament":
                    for session in event["sessions"]:
                        if _matches({**event, **session}, filters, ranges):
                            rows[(event["id"], session["id"])] = (event, session)
                elif _matches(event, filters, ranges):
                    rows[(event["id"], None)] = (event, event)
            for key, ref in required.items():
                event = all_events.get(ref["eventId"])
                session_id = ref.get("sessionId")
                selection = None
                if event:
                    if session_id:
                        selection = next((s for s in event["sessions"] if s["id"] == session_id), None)
                    elif event["eventKind"] == "game":
                        selection = event
                rows[key] = event, selection
            candidates, rejected = [], []
            for key, (event, selection) in sorted(rows.items(), key=lambda row: (row[0][0], row[0][1] or "")):
                ref = {"eventId": key[0], **({"sessionId": key[1]} if key[1] else {})}
                venue = all_venues.get(selection.get("venueId") or event.get("venueId")) if selection else None
                reason = self._exclusion(event, selection, venue, bbox if key not in required else None)
                if reason:
                    rejected.append({"ref": ref, "required": key in required, "reason": reason})
                else:
                    candidates.append({"ref": ref, "event": event, "session": selection if selection is not event else None,
                                       "venue": venue, "required": key in required})
            freshness = self._freshness(state, through=clock)
        version = _digest([as_of, candidates, rejected, freshness])
        return {"catalogVersion": version, "asOf": as_of, "candidates": candidates,
                "excluded": rejected, "freshness": freshness}

    @staticmethod
    def _as_of(current, history, clock, timestamp, *, nested=None):
        chosen = {}
        for row in history:
            body = row[nested] if nested else row
            latest = chosen.get(body["id"])
            if instant(row[timestamp]) <= clock and (not latest or body["revision"] > latest["revision"]):
                chosen[body["id"]] = body
        for body in current:
            latest = chosen.get(body["id"])
            if latest and latest["revision"] == body["revision"] and instant(body["verifiedAt"]) <= clock:
                chosen[body["id"]] = body
        return chosen

    @staticmethod
    def _exclusion(event, selection, venue, bbox):
        if not event or not selection:
            return "missing_ref"
        if event["gameStatus"] in _CANDIDATE_STATUS:
            return event["gameStatus"]
        if event["conditional"] or event["gameStatus"] != "scheduled":
            return "unconfirmed_status"
        if selection.get("timeConfidence") != "confirmed" or not selection.get("startUtc"):
            return "unconfirmed_time"
        if not venue or not venue["point"] or not venue["timeZone"]:
            return "unresolved_venue"
        if not _contains(bbox, venue["point"]):
            return "outside_search_scope"
        return None
