"""Lane storage and transaction boundaries for fixture and application sinks."""

from contextlib import contextmanager
import json
import sqlite3


def encode(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


STATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schedule_catalog_state (
    kind TEXT NOT NULL,
    identity TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (kind, identity)
)
"""


class State:
    def __init__(self, connection, *, placeholder="?"):
        self.connection = connection
        self.placeholder = placeholder

    def execute(self, statement, *values):
        # Only fixed SQL templates pass through this method.
        sql = statement.replace("?", self.placeholder)
        if self.placeholder != "?":
            return self.connection.exec_driver_sql(sql, values)
        return self.connection.execute(sql, values)

    def get(self, kind, *identity):
        row = self.execute(
            "SELECT body FROM schedule_catalog_state WHERE kind = ? AND identity = ?",
            kind, encode(identity),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind, *identity, value):
        self.execute(
            "INSERT INTO schedule_catalog_state(kind, identity, body) VALUES (?, ?, ?) "
            "ON CONFLICT(kind, identity) DO UPDATE SET body = excluded.body",
            kind, encode(identity), encode(value),
        )

    def all(self, kind):
        return [json.loads(row[0]) for row in self.execute(
            "SELECT body FROM schedule_catalog_state WHERE kind = ? ORDER BY identity", kind
        )]

    @contextmanager
    def publication(self):
        self.execute("SAVEPOINT schedule_publication")
        try:
            yield
        except BaseException:
            self.execute("ROLLBACK TO SAVEPOINT schedule_publication")
            raise
        finally:
            self.execute("RELEASE SAVEPOINT schedule_publication")


class SQLiteStore:
    def __init__(self, path):
        self.connection = sqlite3.connect(path, isolation_level=None)
        self.connection.execute(STATE_TABLE_SQL)

    @contextmanager
    def transaction(self, *, write=False):
        connection = self.connection
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield State(connection)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise

    def close(self):
        self.connection.close()


class PostgresStore:
    """Use W0's SQLAlchemy engine with a psycopg format-style driver."""

    def __init__(self, engine):
        self.engine = engine

    @contextmanager
    def transaction(self, *, write=False):
        with self.engine.connect() as connection, connection.begin():
            if write:
                # Serialize short publication/correction transactions across API and workers.
                connection.exec_driver_sql("SELECT pg_advisory_xact_lock(730124251)")
            else:
                connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield State(connection, placeholder="%s")
