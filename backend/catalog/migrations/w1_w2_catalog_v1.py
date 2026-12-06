"""Draft for W0's Alembic chain. Run after the PostGIS extension is installed."""

from alembic import op

from backend.ingestion.schedules.storage import STATE_TABLE_SQL

revision = "w1_w2_catalog_v1"
down_revision = None  # W0 sets the final predecessor during registration.
branch_labels = None
depends_on = None


def upgrade():
    op.execute(STATE_TABLE_SQL)
    op.execute("""
        CREATE FUNCTION ts_catalog_venue_point(body text)
        RETURNS geometry(Point, 4326) LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
            SELECT CASE WHEN jsonb_typeof(body::jsonb -> 'point') = 'object'
                THEN ST_SetSRID(ST_MakePoint(
                    (body::jsonb -> 'point' ->> 'longitude')::double precision,
                    (body::jsonb -> 'point' ->> 'latitude')::double precision), 4326)
            END
        $$
    """)
    op.execute("""
        CREATE INDEX schedule_catalog_venue_point_gist ON schedule_catalog_state
        USING gist (ts_catalog_venue_point(body))
        WHERE kind = 'venue' AND ts_catalog_venue_point(body) IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX schedule_catalog_event_venue_idx ON schedule_catalog_state
        ((body::jsonb ->> 'venueId')) WHERE kind = 'event'
    """)


def downgrade():
    # W0 takes a backup before dropping canonical data and checkpoints.
    op.execute("DROP TABLE schedule_catalog_state")
    op.execute("DROP FUNCTION ts_catalog_venue_point(text)")
