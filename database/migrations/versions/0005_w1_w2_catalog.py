"""Register canonical schedules, venue revisions and their spatial indexes."""

from backend.catalog.migrations.w1_w2_catalog_v1 import downgrade, upgrade

revision = "0005_w1_w2_catalog"
down_revision = "0004_w7_finance"
branch_labels = None
depends_on = None
