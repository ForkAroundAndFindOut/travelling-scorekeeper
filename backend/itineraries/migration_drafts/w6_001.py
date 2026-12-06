"""W6 draft ID w6_001. W0 assigns the final Alembic down_revision.

No foreign keys to other workstreams. Apply after platform baseline, before W6
router/worker activation. Downgrade drops saved W6 data and requires a backup.
"""

from backend.itineraries.repository import DDL

revision = "w6_001"
down_revision = None  # W0 replaces when registering the final chain.


def upgrade():
    from alembic import op

    for statement in DDL:
        op.execute(statement)


def downgrade():
    from alembic import op

    for table in ("w6_operation", "w6_dependency", "w6_revision", "w6_draft", "w6_owner_lock"):
        op.drop_table(table)
