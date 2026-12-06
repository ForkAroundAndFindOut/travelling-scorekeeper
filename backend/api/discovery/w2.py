"""Build W3's catalog dependency from W2's released reader and W0 v1 facts."""

from datetime import date

from . import models
from .catalog import InvalidCursor


def create_w2_catalog(reader, *, road_coverage, clock):
    from backend.catalog.discovery import DiscoveryCatalog
    from backend.catalog.reader import upcoming
    from backend.catalog.wire import event_model, venue_model

    from .v1_projection import event_view, venue_view

    class BoundCatalog(DiscoveryCatalog):
        @staticmethod
        def _filters(value):
            filters = DiscoveryCatalog._filters(value)
            if not (value.fromUtc or value.localDateFrom):
                # W2 interprets the absence of both windows as an undated browse.
                # W3 requires explicit dates for untimed rows even in that view.
                filters.update(fromUtc="0001-01-01T00:00:00Z", untilUtc="9999-12-31T23:59:59.999999Z")
            return filters

        def _event(self, event, now):
            result = event_view(
                event_model(event), attribution=event["rightsReference"],
                unresolved_location=event.get("locationLabel"),
            )
            source_day = event.get("sourceLocalDate")
            day = result.localDate or (date.fromisoformat(source_day) if source_day else None)
            return result.model_copy(update={"localDate": day, "planningAvailable": upcoming(event, now)})

        def _venue(self, venue):
            if venue is None:
                return None
            return venue_view(
                venue_model(venue), attribution=venue["provenance"], website_url=venue.get("website"),
            )

    return BoundCatalog(reader, models=models, road_coverage=road_coverage, clock=clock, cursor_error=InvalidCursor)
