"""Resolve the catalog's indexed PostGIS expression during pg_restore."""

from alembic import op

revision = "0008_catalog_spatial_restore"
down_revision = "0007_w6_itineraries"
branch_labels = None
depends_on = None


def upgrade():
    # Restore builds indexes with an empty caller search path.
    op.execute("ALTER FUNCTION ts_catalog_venue_point(text) SET search_path = pg_catalog, public")


def downgrade():
    op.execute("ALTER FUNCTION ts_catalog_venue_point(text) RESET search_path")
