"""Run the project's ordered PostgreSQL migrations."""

import os

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url


def database_url():
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("Set DATABASE_URL before running Alembic")
    url = make_url(value)
    if url.get_backend_name() != "postgresql":
        raise RuntimeError("Database migrations require PostgreSQL")
    return url.set(drivername="postgresql+psycopg")


def run_migrations():
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url=database_url(), literal_binds=True)
    run_migrations()
else:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        run_migrations()
