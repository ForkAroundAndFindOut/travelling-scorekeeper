"""Persist ordered road cache edges for a pinned graph."""

from alembic import op

revision = "0003_w4_travel_edges"
down_revision = "0002_platform_queue"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE routing_travel_edge (
            cache_key text PRIMARY KEY,
            provider text NOT NULL,
            profile text NOT NULL,
            network_version text NOT NULL,
            mode text NOT NULL CHECK (mode = 'drive'),
            base_seconds integer NOT NULL CHECK (base_seconds >= 0),
            base_meters integer NOT NULL CHECK (base_meters >= 0),
            calculated_at timestamptz NOT NULL,
            expires_at timestamptz CHECK (expires_at IS NULL OR expires_at > calculated_at),
            snaps jsonb NOT NULL CHECK (jsonb_typeof(snaps) = 'array' AND jsonb_array_length(snaps) = 2)
        )
    """)
    op.execute("CREATE INDEX routing_travel_edge_network ON routing_travel_edge (provider, network_version)")


def downgrade():
    op.drop_table("routing_travel_edge")
