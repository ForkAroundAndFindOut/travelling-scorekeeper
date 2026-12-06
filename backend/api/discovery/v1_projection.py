"""Project W0 v1 models into the purpose-built W3 discovery view."""

from typing import TYPE_CHECKING

from .models import Event, Parking, Point, Venue

if TYPE_CHECKING:
    from contracts.v1.catalog import SportsEvent, Venue as CatalogVenue


def venue_view(venue: "CatalogVenue", *, attribution: str, website_url: str | None = None,
               team_ids: tuple[str, ...] = (), parking: Parking | None = None) -> Venue:
    mapped = venue.resolution in ("matched", "created") and venue.point is not None
    return Venue(
        id=venue.id, name=venue.name, locality=venue.locality, address=venue.address,
        point=Point.model_validate(venue.point.model_dump()) if mapped else None,
        entrance=Point.model_validate(venue.routable_point.model_dump()) if mapped and venue.routable_point else None,
        timeZone=venue.time_zone, coordinateVersion=venue.coordinate_version,
        websiteUrl=website_url, teamIds=team_ids, parking=parking, attribution=attribution,
    )


def event_view(event: "SportsEvent", *, attribution: str, unresolved_location: str | None = None) -> Event:
    return Event(
        id=event.id, name=event.name, sportId=event.sport_id, leagueId=event.league_id,
        competitionIds=event.competition_ids, seasonId=event.season_id,
        teamIds=[participant.team_id for participant in event.participants if participant.team_id is not None],
        venueId=event.venue_id, locationLabel=unresolved_location, venueTimeZone=event.venue_time_zone,
        localDate=event.local_date, startUtc=event.start_utc, endUtc=event.end_utc,
        timeConfidence=event.time_confidence, status=event.status, neutral=event.neutral,
        conditional=event.conditional, revision=event.revision, attribution=attribution,
    )
