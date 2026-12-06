"""Transactional storage for named origins and bookmarks."""

from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4


DDL = """
CREATE TABLE w3_saved_items (
    owner_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('bookmark', 'origin')),
    item_key TEXT NOT NULL,
    id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (owner_id, kind, item_key),
    UNIQUE (owner_id, kind, id)
)
"""


class SqlSavedItems:
    """Use a DB-API connection factory with either qmark or format parameters."""

    def __init__(self, connect, placeholder="?"):
        if placeholder not in ("?", "%s"):
            raise ValueError("Unsupported SQL parameter style.")
        self._connect = connect
        self._placeholder = placeholder

    def _execute(self, cursor, sql, values):
        cursor.execute(sql.replace("?", self._placeholder), values)

    def list(self, owner, kind):
        import json

        with closing(self._connect()) as connection, closing(connection.cursor()) as cursor:
            self._execute(cursor, """
                SELECT payload FROM w3_saved_items
                WHERE owner_id = ? AND kind = ? ORDER BY id
            """, (owner, kind))
            return sorted(
                (json.loads(row[0]) for row in cursor.fetchall()),
                key=lambda row: (row["createdAt"], row["id"]),
                reverse=True,
            )

    def save(self, owner, kind, item_key, payload):
        import json

        row = payload | {
            "id": str(uuid4()),
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        }
        with closing(self._connect()) as connection, closing(connection.cursor()) as cursor:
            try:
                self._execute(cursor, """
                    INSERT INTO w3_saved_items (owner_id, kind, item_key, id, payload)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (owner_id, kind, item_key) DO NOTHING
                """, (owner, kind, item_key, row["id"], json.dumps(row, ensure_ascii=False)))
                self._execute(cursor, """
                    SELECT payload FROM w3_saved_items WHERE owner_id = ? AND kind = ? AND item_key = ?
                """, (owner, kind, item_key))
                stored = json.loads(cursor.fetchone()[0])
                connection.commit()
                return stored
            except Exception:
                connection.rollback()
                raise

    def delete(self, owner, kind, identifier):
        with closing(self._connect()) as connection, closing(connection.cursor()) as cursor:
            try:
                self._execute(cursor, """
                    DELETE FROM w3_saved_items WHERE owner_id = ? AND kind = ? AND id = ?
                """, (owner, kind, identifier))
                deleted = cursor.rowcount == 1
                connection.commit()
                return deleted
            except Exception:
                connection.rollback()
                raise
