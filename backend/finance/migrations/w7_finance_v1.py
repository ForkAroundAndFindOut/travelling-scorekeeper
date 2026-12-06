"""W7 draft for W0 registration after the private principal/store foundation."""

revision = "w7_finance_v1"
down_revision = None  # W0 assigns the preceding platform revision during promotion.
branch_labels = None
depends_on = None

CREATE_FINANCE_REVISIONS = """
CREATE TABLE finance_revisions (
    owner_id TEXT NOT NULL,
    resource_kind VARCHAR(16) NOT NULL CHECK (resource_kind IN ('profile', 'assignment', 'expense')),
    resource_id TEXT NOT NULL,
    version BIGINT NOT NULL CHECK (version >= 1),
    payload TEXT NOT NULL,
    PRIMARY KEY (owner_id, resource_kind, resource_id, version)
)
"""


def upgrade() -> None:
    from alembic import op

    op.execute(CREATE_FINANCE_REVISIONS)


def downgrade() -> None:
    from alembic import op

    op.drop_table("finance_revisions")
