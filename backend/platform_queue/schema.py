from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB


metadata = MetaData()

jobs = Table(
    "platform_jobs",
    metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("principal_id", Text, nullable=False),
    Column("kind", String(80), nullable=False),
    Column("idempotency_key", String(200), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("payload_fingerprint", String(64), nullable=False),
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("lease_token", Uuid(as_uuid=False)),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("result", JSONB(none_as_null=True)),
    Column("error_code", String(80)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

notices = Table(
    "platform_outbox",
    metadata,
    Column("topic", String(80), primary_key=True),
    Column("dedupe_id", String(200), primary_key=True),
    Column("payload", JSONB, nullable=False),
    Column("payload_fingerprint", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("delivered_at", DateTime(timezone=True)),
)
