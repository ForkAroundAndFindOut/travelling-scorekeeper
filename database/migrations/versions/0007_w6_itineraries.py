"""Register owner-scoped itinerary storage, history and dependency indexes."""

from backend.itineraries.migration_drafts.w6_001 import downgrade, upgrade

revision = "0007_w6_itineraries"
down_revision = "0006_w3_saved_items"
branch_labels = None
depends_on = None
