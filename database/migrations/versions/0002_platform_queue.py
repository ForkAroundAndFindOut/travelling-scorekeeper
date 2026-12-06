"""Promote the job lease and transactional outbox schema."""

from alembic import op

revision = "0002_platform_queue"
down_revision = "0001_postgis"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE platform_jobs (
            id uuid PRIMARY KEY,
            principal_id text NOT NULL,
            kind varchar(80) NOT NULL,
            idempotency_key varchar(200) NOT NULL,
            payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
            payload_fingerprint varchar(64) NOT NULL,
            status varchar(16) NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
            attempts integer NOT NULL,
            max_attempts integer NOT NULL,
            available_at timestamptz NOT NULL,
            lease_token uuid,
            lease_expires_at timestamptz,
            result jsonb CHECK (jsonb_typeof(result) = 'object'),
            error_code varchar(80),
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT platform_jobs_idempotency UNIQUE (principal_id, kind, idempotency_key),
            CONSTRAINT platform_jobs_attempt_bounds CHECK (
                max_attempts > 0 AND attempts BETWEEN 0 AND max_attempts
            ),
            CONSTRAINT platform_jobs_lease_state CHECK (
                (lease_token IS NOT NULL) = (status = 'running')
                AND (lease_expires_at IS NOT NULL) = (status = 'running')
            )
        )
    """)
    op.execute("""
        CREATE INDEX platform_jobs_available ON platform_jobs (kind, available_at, created_at, id)
        WHERE status = 'queued'
    """)
    op.execute("""
        CREATE INDEX platform_jobs_expiring ON platform_jobs (kind, lease_expires_at, created_at, id)
        WHERE status = 'running'
    """)
    op.execute("""
        CREATE TABLE platform_outbox (
            topic varchar(80) NOT NULL,
            dedupe_id varchar(200) NOT NULL,
            payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
            payload_fingerprint varchar(64) NOT NULL,
            created_at timestamptz NOT NULL,
            delivered_at timestamptz,
            PRIMARY KEY (topic, dedupe_id)
        )
    """)
    op.execute("""
        CREATE INDEX platform_outbox_pending ON platform_outbox (created_at, topic, dedupe_id)
        WHERE delivered_at IS NULL
    """)


def downgrade():
    op.drop_table("platform_outbox")
    op.drop_table("platform_jobs")
