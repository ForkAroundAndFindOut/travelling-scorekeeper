"""Composition seam for the shared app engine and outbox."""

from .reader import CatalogReader
from .wire import change_model
from backend.ingestion.schedules.publication import CanonicalPublisher
from backend.ingestion.schedules.storage import PostgresStore

CATALOG_CHANGE_TOPIC = "catalog.change"


def create_services(engine, *, record_notice, resolve_zone=None):
    """Return the W1 publisher and W2 reader over a shared SQLAlchemy engine."""
    store = PostgresStore(engine)

    def emit(state, notice):
        model = change_model(notice)
        record_notice(state.connection, topic=CATALOG_CHANGE_TOPIC, dedupe_id=model.dedupe_id,
                      payload=model.model_dump(mode="json", by_alias=True))

    return CanonicalPublisher(store, record_notice=emit), CatalogReader(store, resolve_zone=resolve_zone)
