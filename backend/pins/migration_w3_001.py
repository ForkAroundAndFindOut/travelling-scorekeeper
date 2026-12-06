"""W3 migration draft. Promote into the W0-managed Alembic chain.

Draft ID: w3_001_saved_items
Depends on: W0 baseline tenant/auth storage; owner IDs use the middleware string key.
Upgrade: isolated W3 private records. Downgrade: drops all saved origins/bookmarks.
"""

from .store import DDL


def upgrade(op):
    op.execute(DDL)


def downgrade(op):
    op.execute("DROP TABLE w3_saved_items")
