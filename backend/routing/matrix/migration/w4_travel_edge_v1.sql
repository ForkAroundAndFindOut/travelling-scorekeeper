-- Draft ID w4_travel_edge_v1. No domain dependencies.
-- Upgrade (W0 registers this in Alembic)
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
);
CREATE INDEX routing_travel_edge_network ON routing_travel_edge (provider, network_version);

-- Downgrade (W0 implements separately)
-- DROP TABLE routing_travel_edge;
