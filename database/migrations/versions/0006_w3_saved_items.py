"""Register private discovery bookmarks and named origins."""

from alembic import op

revision = "0006_w3_saved_items"
down_revision = "0005_w1_w2_catalog"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE w3_saved_items (
            owner_id text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('bookmark', 'origin')),
            item_key text NOT NULL,
            id text NOT NULL,
            payload text NOT NULL,
            PRIMARY KEY (owner_id, kind, item_key),
            UNIQUE (owner_id, kind, id)
        )
    """)


def downgrade():
    op.drop_table("w3_saved_items")
