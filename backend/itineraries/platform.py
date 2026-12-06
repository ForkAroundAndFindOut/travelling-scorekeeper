"""Adapters for W0's SQLAlchemy queue and leased publication."""

from .repository import Repository, Transaction
from .service import Itineraries


ASSESSMENT_KIND = "w6.itinerary.assess"
CATALOG_TOPIC = "catalog.change"
FINANCE_TOPIC = "finance.changed"


def create_service(engine, assessor, *, results=None, optimize=None) -> Itineraries:
    from backend.platform_queue import enqueue_job

    def enqueue(tx, job):
        enqueue_job(tx.connection, principal_id=job["ownerId"], kind=ASSESSMENT_KIND,
                    idempotency_key=f'{job["draftId"]}/{job["revision"]}/{job["generation"]}', payload=job)

    return Itineraries(Repository.postgresql(engine), assessor, enqueue=enqueue, results=results, optimize=optimize)


def assessment_handler(service: Itineraries):
    from backend.platform_queue.runner import JobFailure, JobOutcome

    def handle(lease):
        job = lease.job.payload
        if job.get("ownerId") != lease.job.principal_id:
            raise JobFailure("invalid_principal", retryable=False)
        prepared = service.prepare_assessment(job)

        def publish(connection):
            tx = Transaction.platform(connection)
            tx.lock_owner(job["ownerId"])
            service.publish_assessment(tx, job, prepared)

        return JobOutcome({"revision": job["revision"], "generation": job["generation"]}, publish=publish)

    return handle


def catalog_handler(service: Itineraries):
    def handle(connection, notice):
        service.catalog_change({**notice.payload, "dedupeId": notice.dedupe_id},
                               transaction=Transaction.platform(connection))

    return handle


def finance_handler(service: Itineraries):
    def handle(connection, notice):
        service.finance_change({**notice.payload, "dedupeId": notice.dedupe_id},
                               transaction=Transaction.platform(connection))

    return handle
