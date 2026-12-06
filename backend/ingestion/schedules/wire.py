"""Project normalized source partitions and receipts into the W0 v1 contract."""

from contracts.v1.models import ImportReceipt, SourceBatch


def _scope(partition):
    return {
        "competitionId": partition["competitionId"], "seasonId": partition["seasonId"],
        "phase": partition["phase"], "partitionTimeZone": partition["timeZone"],
        "partition": {"fromUtc": partition["from"] + "T00:00:00Z",
                      "untilUtc": partition["until"] + "T00:00:00Z"},
    }


def _status(status):
    return status if status in {"complete", "partial", "capped", "failed"} else "partial"


def batch_model(provider, scope, retrieval, retrieved_at):
    observations = []
    for entity, key, values in (("venue", "externalId", retrieval.venues),
                                 ("event", "sourceEventId", retrieval.events)):
        for body in values:
            observations.append({
                "sourceRef": {"provider": provider.source_id, "entityType": entity, "externalId": body[key]},
                "sourceUpdatedAt": body.get("sourceUpdatedAt"), "rightsRef": provider.rights_reference,
                "fields": {name: value for name, value in body.items() if name not in {key, "sourceUpdatedAt"}},
            })
    return SourceBatch.model_validate({
        **_scope(scope.as_dict()),
        "sourceId": provider.source_id, "assetVersion": provider.asset_version,
        "retrievedAt": retrieved_at, "sourceUpdatedAt": retrieval.source_updated_at,
        "rightsRef": provider.rights_reference, "retentionRef": provider.retention_reference,
        "nextCursor": None, "coverageState": _status(retrieval.status), "complete": retrieval.status == "complete",
        "expectedCount": None, "receivedCount": len(observations),
        "observations": observations, "warnings": retrieval.warnings,
    })


def receipt_model(receipt):
    return ImportReceipt.model_validate({
        **_scope(receipt["partition"]),
        "sourceId": receipt["sourceId"], "assetVersion": receipt["assetVersion"],
        "retrievedAt": receipt["retrievedAt"], "sourceUpdatedAt": receipt["sourceUpdatedAt"],
        "rightsRef": receipt["rightsReference"], "retentionRef": receipt["retentionReference"],
        "coverageState": _status(receipt["status"]), "inserted": receipt["insertCount"],
        "updated": receipt["updateCount"], "duplicate": receipt["duplicateCount"],
        "quarantined": receipt["quarantineCount"], "revisions": receipt["revisionCount"],
        "lastGoodAt": receipt["lastGoodAt"],
    })
