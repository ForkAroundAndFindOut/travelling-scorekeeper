"""Store append-only private compensation, assignment and expense versions."""

from alembic import op

revision = "0004_w7_finance"
down_revision = "0003_w4_travel_edges"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE finance_revisions (
            owner_id text NOT NULL,
            resource_kind varchar(16) NOT NULL CHECK (resource_kind IN ('profile', 'assignment', 'expense')),
            resource_id text NOT NULL,
            version bigint NOT NULL CHECK (version >= 1),
            payload text NOT NULL,
            PRIMARY KEY (owner_id, resource_kind, resource_id, version)
        )
    """)


def downgrade():
    op.drop_table("finance_revisions")
