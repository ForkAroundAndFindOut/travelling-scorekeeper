"""Private transactional storage. Accepts SQLite or a PostgreSQL DB-API factory."""

import sqlite3
from contextlib import contextmanager
from typing import Any, Callable

from .model import Json, Problem


DDL = (
    """CREATE TABLE w6_owner_lock (
        owner_id TEXT PRIMARY KEY
    )""",
    """CREATE TABLE w6_draft (
        owner_id TEXT NOT NULL, draft_id TEXT NOT NULL, head INTEGER NOT NULL,
        title TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY (owner_id, draft_id)
    )""",
    """CREATE INDEX w6_draft_library ON w6_draft (owner_id, updated_at DESC, draft_id DESC)""",
    """CREATE TABLE w6_revision (
        owner_id TEXT NOT NULL, draft_id TEXT NOT NULL, revision INTEGER NOT NULL,
        body TEXT NOT NULL, finalized INTEGER NOT NULL DEFAULT 0,
        generation INTEGER NOT NULL DEFAULT 0, assessment TEXT,
        PRIMARY KEY (owner_id, draft_id, revision),
        FOREIGN KEY (owner_id, draft_id) REFERENCES w6_draft(owner_id, draft_id)
    )""",
    """CREATE TABLE w6_dependency (
        owner_id TEXT NOT NULL, draft_id TEXT NOT NULL, revision INTEGER NOT NULL,
        kind TEXT NOT NULL, reference TEXT NOT NULL,
        PRIMARY KEY (owner_id, draft_id, revision, kind, reference),
        FOREIGN KEY (owner_id, draft_id, revision)
            REFERENCES w6_revision(owner_id, draft_id, revision)
    )""",
    """CREATE INDEX w6_dependency_lookup ON w6_dependency (kind, reference)""",
    """CREATE TABLE w6_operation (
        owner_id TEXT NOT NULL, scope TEXT NOT NULL, operation_key TEXT NOT NULL,
        signature TEXT NOT NULL, response TEXT NOT NULL,
        PRIMARY KEY (owner_id, scope, operation_key)
    )""",
)


class Transaction:
    def __init__(self, connection: Any, placeholder: str, *, sqlalchemy: bool = False):
        self.connection = connection
        self.placeholder = placeholder
        self.sqlalchemy = sqlalchemy

    @classmethod
    def platform(cls, connection):
        return cls(connection, "%s", sqlalchemy=True)

    def rows(self, sql: str, *values: Any) -> list[tuple]:
        if self.sqlalchemy:
            return [tuple(row) for row in self.connection.exec_driver_sql(sql.replace("?", self.placeholder), values)]
        with self.cursor() as cursor:
            cursor.execute(sql.replace("?", self.placeholder), values)
            return cursor.fetchall()

    def write(self, sql: str, *values: Any) -> int:
        if self.sqlalchemy:
            return self.connection.exec_driver_sql(sql.replace("?", self.placeholder), values).rowcount
        with self.cursor() as cursor:
            cursor.execute(sql.replace("?", self.placeholder), values)
            return cursor.rowcount

    @contextmanager
    def cursor(self):
        cursor = self.connection.cursor()
        try:
            yield cursor
        finally:
            cursor.close()

    def lock_owner(self, owner: str):
        self.write("INSERT INTO w6_owner_lock VALUES (?) ON CONFLICT DO NOTHING", owner)
        self.write("UPDATE w6_owner_lock SET owner_id = owner_id WHERE owner_id = ?", owner)

    def own_head(self, owner: str, draft: str) -> int:
        rows = self.rows("SELECT head FROM w6_draft WHERE owner_id = ? AND draft_id = ?", owner, draft)
        if not rows:
            raise Problem(404, "ITINERARY_NOT_FOUND", "The itinerary was not found.")
        return rows[0][0]


class Repository:
    def __init__(self, connect: Callable[[], Any], *, platform: bool = False):
        self.connect = connect
        self.platform = platform

    @classmethod
    def postgresql(cls, engine):
        return cls(engine.connect, platform=True)

    @classmethod
    def sqlite(cls, path: str):
        def connect():
            connection = sqlite3.connect(path, timeout=15)
            connection.execute("PRAGMA foreign_keys = ON")
            return connection

        return cls(connect)

    @contextmanager
    def transaction(self, *, owner: str | None = None):
        connection = self.connect()
        tx = Transaction.platform(connection) if self.platform else Transaction(connection, "?")
        try:
            if self.platform:
                connection.begin()
            else:
                tx.write("BEGIN IMMEDIATE" if owner is not None else "BEGIN")
            if owner is not None:
                tx.lock_owner(owner)
            yield tx
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize_fixture(self):
        """Create an empty fixture database. W0 applies migrations in production."""
        with self.transaction() as tx:
            for sql in DDL:
                tx.write(sql)


def require_version(head: int, expected: int):
    if head != expected:
        raise Problem(409, "ITINERARY_VERSION_CONFLICT", "The draft has changed.", currentVersion=head)
