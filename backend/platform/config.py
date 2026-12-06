import os
import re
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Settings:
    mode: Literal["fixture", "private"] = "fixture"
    owner_id: str = "local-scorekeeper"
    token: str | None = None
    database_url: str | None = None
    secure_cookie: bool = False
    osrm_url: str | None = None
    osrm_network_version: str | None = None
    osrm_coverage_file: str | None = None
    brouter_url: str | None = None
    brouter_network_version: str | None = None
    planning_clock: str | None = None
    seed_fixtures: bool = True
    session_cookie: str = "scorekeeper_session"

    def __post_init__(self):
        if self.mode not in {"private", "fixture"}:
            raise ValueError("SCOREKEEPER_MODE must be fixture or private")
        if not self.owner_id:
            raise ValueError("SCOREKEEPER_OWNER_ID must not be empty")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.session_cookie):
            raise ValueError("SCOREKEEPER_SESSION_COOKIE must be a valid cookie name")
        if self.mode == "private" and (not self.token or len(self.token) < 24 or not self.database_url):
            raise ValueError("private mode requires a token of at least 24 characters and DATABASE_URL")

    @classmethod
    def from_env(cls):
        return cls(
            mode=os.environ.get("SCOREKEEPER_MODE", "fixture"),
            owner_id=os.environ.get("SCOREKEEPER_OWNER_ID", "local-scorekeeper"),
            token=os.environ.get("SCOREKEEPER_TOKEN"),
            database_url=os.environ.get("DATABASE_URL"),
            secure_cookie=os.environ.get("SCOREKEEPER_SECURE_COOKIE") == "1",
            osrm_url=os.environ.get("OSRM_URL"),
            osrm_network_version=os.environ.get("OSRM_NETWORK_VERSION"),
            osrm_coverage_file=os.environ.get("OSRM_COVERAGE_FILE"),
            brouter_url=os.environ.get("BROUTER_URL"),
            brouter_network_version=os.environ.get("BROUTER_NETWORK_VERSION"),
            planning_clock=os.environ.get("SCOREKEEPER_PLANNING_CLOCK"),
            seed_fixtures=os.environ.get("SCOREKEEPER_SEED_FIXTURES", "1") == "1",
            session_cookie=os.environ.get("SCOREKEEPER_SESSION_COOKIE", "scorekeeper_session"),
        )
