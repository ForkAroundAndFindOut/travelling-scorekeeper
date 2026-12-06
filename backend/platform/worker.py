import logging
from collections.abc import Mapping
from threading import Event

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from backend.platform_queue import dispatch_notice, run_once

from .config import Settings
from .domain_routes import runtime_services

logger = logging.getLogger(__name__)


def operate(engine, *, jobs: Mapping, notices: Mapping, stop: Event, poll_seconds: float = 0.25):
    while not stop.is_set():
        try:
            delivered = False
            if notices:
                with engine.begin() as connection:
                    delivered = dispatch_notice(connection, notices)
            worked = run_once(engine, jobs) if jobs else False
        except SQLAlchemyError:
            logger.warning("Queue transaction failed; polling will resume")
            worked = delivered = False
        if not (worked or delivered):
            stop.wait(poll_seconds)


def main():
    settings = Settings.from_env()
    if not settings.database_url:
        raise SystemExit("DATABASE_URL is required for the worker")
    logging.basicConfig(level=logging.INFO)
    engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    try:
        services = runtime_services(settings, engine)
        operate(engine, jobs=services.jobs, notices=services.notices, stop=Event())
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
