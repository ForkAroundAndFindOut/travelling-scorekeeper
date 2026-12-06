# PostgreSQL queue and outbox

Use `migration.sql` as the DDL draft for the platform Alembic revision. It creates `platform_jobs` and `platform_outbox`. The downgrade drops `platform_outbox` followed by `platform_jobs`.

## Jobs

Open a SQLAlchemy 2 connection transaction at the composition root. The storage functions use the supplied `Connection`. PostgreSQL `READ COMMITTED` is the expected isolation level. At stricter isolation levels, retry transactions that receive serialization errors. The API should pass a server-resolved `principal_id` to `enqueue_job` and `get_job`. Map `IdempotencyConflict` to `409`. A retry with identical JSON content and the same `(principal_id, kind, idempotency_key)` returns the original job and attempt budget. Fingerprints ignore object key order and preserve array order. The payload should capture the immutable submission inputs or stable references to them.

`run_once(engine, handlers)` claims one job for a registered kind, commits the claim, and invokes `handler(lease)`. It returns `True` if a job was claimed. Handlers access the payload through `lease.job.payload` and return a result dictionary or `JobOutcome(result, publish)`. Place durable SQL writes in `publish(connection)` so the writes and fenced completion commit together. The worker does not automatically renew leases. A long-running handler can use `renew_lease` in a separate short transaction and should repeat any work outside `publish` safely after a restart.

The defaults are a 60-second lease and three attempts. Claims consume an attempt and receive a fresh token. Expired claims can be redispatched while budget remains. A later claim scan marks expired jobs with no remaining attempts `failed` using `lease_expired`. Expiry is based on database time. `complete_job`, `fail_job` and `renew_lease` raise `LeaseLost` on an expired or replaced token. Handlers can raise `JobFailure` with a stable error code, retry flag and delay in whole seconds. The runner records unexpected exceptions as `handler_error` and retries while budget remains.

Set `hide_parameters=True` on the application engine and keep SQL echo off. Publish only the intended fields from `Job` in API responses. Job handler and worker logs should omit submission and result payloads, idempotency keys, principals and lease tokens.

## Outbox

`record_notice(connection, topic=..., dedupe_id=..., payload=...)` uses the transaction that accepts the domain revision. The producer supplies a stable dedupe ID and reuses the same payload on replay. A different payload for the same topic and ID raises `IdempotencyConflict`.

Call `dispatch_notice(connection, handlers)` with a topic-to-handler map inside a short worker transaction. The handler receives `(connection, notice)` and uses that same connection for SQL effects. Consumer writes and the delivered timestamp commit together. Let handler failures roll back that transaction to leave the notice pending. A topic has one logical consumer and concurrent dispatchers can process different notices. Handlers should use the notice's revision when applying out-of-order deliveries.

## Verification

Set `QUEUE_TEST_DATABASE_URL` to a PostgreSQL test database where the test role may create schemas. `python -m pytest -q tests/worker` creates and drops a unique test schema per database test and skips those tests when the variable is absent.
