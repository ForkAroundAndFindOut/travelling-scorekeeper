"""Ensure PostGIS is enabled in the scorekeeper database."""

from alembic import op


revision = "0001_postgis"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")


def downgrade():
    # The extension may already be installed and used outside this migration.
    pass
