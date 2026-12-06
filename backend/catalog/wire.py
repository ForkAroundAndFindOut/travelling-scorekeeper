"""Validate domain facts against W0's pinned v1 boundary models."""

from datetime import timedelta

from contracts.v1.models import CatalogChange, CatalogCoverage, SportsEvent, Venue

from backend.ingestion.schedules.partition import instant


def event_model(event):
    return SportsEvent.model_validate({
        **{key: event[key] for key in (
            "id", "sportId", "leagueId", "competitionIds", "seasonId", "phase", "round",
            "name", "venueId", "localDate", "startUtc", "endUtc", "venueTimeZone",
            "timeConfidence", "conditional", "sourceUpdatedAt", "verifiedAt", "revision",
        )},
        "kind": event["eventKind"], "status": event["gameStatus"], "neutral": event["neutralSite"],
        "participants": [
            {**participant, "slotLabel": participant.get("slotLabel"), "teamId": participant.get("teamId")}
            for participant in event["participants"] or []
        ],
        "sessions": [
            {**session, "eventId": event["id"]} for session in event.get("sessions", [])
        ],
    })


def venue_model(venue):
    return Venue.model_validate({
        "id": venue["id"], "name": venue["name"], "locality": venue.get("city"),
        "address": venue["address"], "country": venue["country"], "point": venue["point"],
        "routablePoint": venue["entrance"], "timeZone": venue["timeZone"],
        "coordinateVersion": venue["coordinateVersion"] or 1, "resolution": "matched",
        "provenance": sorted({source for key in ("provenance", "pointProvenance", "entranceProvenance")
                              if (source := venue.get(key))}),
    })


def coverage_model(coverage, *, checkpoint, clock, refresh_seconds):
    last_good = checkpoint.get("lastGoodAt")
    source_updated = checkpoint.get("sourceUpdatedAt")
    clock = instant(clock)
    freshness_evidence = source_updated or last_good
    fresh = bool(freshness_evidence and
                 clock - instant(freshness_evidence) <= timedelta(seconds=2 * refresh_seconds))
    return CatalogCoverage.model_validate({
        **{key: coverage[key] for key in (
            "competitionId", "seasonId", "phase", "asOf", "publishedCount", "matchedIds",
            "missingIds", "extraIds", "venuePointCount", "confirmedStartCount",
        )},
        "window": {"fromUtc": coverage["from"] + "T00:00:00Z", "untilUtc": coverage["until"] + "T00:00:00Z"},
        "sourceAccess": {"authorized": "available", "blocked": "unavailable",
                         "pending": "pending"}[coverage["sourceAccess"]],
        "reference": coverage["evidenceReference"], "referenceVerifiedAt": coverage["verifiedAt"],
        "venueIdCount": coverage["venueIdentityCount"],
        "complete": coverage["publicationState"] in {"verified_populated", "verified_empty"},
        "fresh": fresh, "lastGoodAt": last_good,
    })


def change_model(notice):
    fields = {"gameStatus": "status", "neutralSite": "neutral", "eventKind": "kind",
              "entrance": "routablePoint"}
    return CatalogChange.model_validate({
        **{key: notice[key] for key in ("dedupeId", "eventId", "venueId", "oldVersion", "newVersion")},
        "changedFields": sorted(fields.get(key, key) for key in notice["changedFields"]),
        "occurredAt": notice["changedAt"],
    })
