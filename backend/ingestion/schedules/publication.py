"""Publish one validated schedule partition and its notices atomically."""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from backend.venues.resolver import VenueResolver, stable_id
from .partition import instant, in_partition, refresh_interval, stamp


_EVENT_FIELDS = (
    "sportId", "leagueId", "seasonId", "eventKind", "name", "participants",
    "localDate", "localDateThrough", "sourceLocalDate", "startUtc", "endUtc", "timeConfidence",
    "gameStatus", "neutralSite", "conditional", "sessions", "round",
)


def _fixture_reference(scope, reference, at, provider):
    if reference is None:
        return None
    if (reference.get("scope") != scope.as_dict() or not reference.get("evidenceReference")
            or not reference.get("sourceId") or reference["sourceId"] == provider.source_id
            or not reference.get("verifiedAt") or instant(reference["verifiedAt"]) > instant(at)):
        raise ValueError("Independent evidence must have a distinct source and match the partition")
    count, entries = reference.get("publishedCount"), reference.get("entries")
    if count is not None and (type(count) is not int or count < 0):
        raise ValueError("Invalid independent published count")
    if entries is not None:
        ids = [item["referenceId"] for item in entries]
        source_ids = [item["sourceEventId"] for item in entries]
        if (count != len(ids) or len(set(ids)) != len(ids)
                or len(set(source_ids)) != len(source_ids)):
            raise ValueError("Reference entries must be unique and match their denominator")
    return reference


def validate_event(observation, scope, at):
    for key in ("sourceEventId", "sportId", "leagueId", "seasonId", "name"):
        if not isinstance(observation.get(key), str) or not observation[key].strip():
            raise ValueError(f"Missing {key}")
    membership = observation.get("competitionIds")
    if (observation["seasonId"] != scope.season or not isinstance(membership, list)
            or scope.competition not in membership or observation.get("phase") != scope.phase):
        raise ValueError("Event is outside the expected competition, season or phase")
    if observation.get("eventKind") not in {"game", "tournament"}:
        raise ValueError("Unknown event kind")
    if observation.get("timeConfidence") not in {"confirmed", "tentative", "tbd"}:
        raise ValueError("Unknown time confidence")
    if observation.get("gameStatus") not in {
        "scheduled", "in_progress", "completed", "postponed", "cancelled", "unknown",
    }:
        raise ValueError("Unknown game status")
    for key in ("localDate", "localDateThrough", "sourceLocalDate"):
        if observation.get(key) and date.fromisoformat(observation[key]).isoformat() != observation[key]:
            raise ValueError(f"Expected ISO local date in {key}")
    if observation.get("startUtc"):
        start = instant(observation["startUtc"])
        if not (observation.get("localDate") or observation.get("sourceLocalDate")):
            raise ValueError("A timed event requires a local or source date")
        if observation.get("endUtc") and start >= instant(observation["endUtc"]):
            raise ValueError("Event end must follow start")
    elif observation.get("timeConfidence") == "confirmed" or observation.get("endUtc"):
        raise ValueError("Confirmed time and event end require startUtc")
    if observation.get("sourceUpdatedAt") and instant(observation["sourceUpdatedAt"]) > instant(at):
        raise ValueError("Source update cannot follow retrieval")
    if type(observation.get("neutralSite")) not in (bool, type(None)):
        raise ValueError("Invalid neutral-site flag")
    if type(observation.get("conditional", False)) is not bool:
        raise ValueError("Invalid conditional flag")


def _ordered(observation, at, previous):
    new_time, prior_time = observation.get("sourceUpdatedAt"), previous.get("sourceUpdatedAt")
    if prior_time:
        if not new_time:
            return False
        return instant(new_time) > instant(prior_time) or (
            instant(new_time) == instant(prior_time) and instant(at) > instant(previous["retrievedAt"])
        )
    return instant(at) > instant(previous["retrievedAt"])


def _default_notice(state, notice):
    state.put("catalog_notice", notice["dedupeId"], value=notice)


class CanonicalPublisher:
    def __init__(self, store, *, record_notice=_default_notice, validate_zone=ZoneInfo):
        self.store = store
        self.record_notice = record_notice
        self.validate_zone = validate_zone

    def publish(self, provider, scope, retrieval, *, retrieved_at, reference=None, lease_id=None):
        with self.store.transaction(write=True) as state:
            key = (provider.source_id, *scope.identity())
            checkpoint = state.get("checkpoint", *key) or {}
            receipt = {
                "sourceId": provider.source_id, "assetVersion": provider.asset_version,
                "rightsReference": provider.rights_reference, "partition": scope.as_dict(),
                "retentionReference": provider.retention_reference,
                "retrievedAt": retrieved_at, "sourceUpdatedAt": retrieval.source_updated_at,
                "status": retrieval.status, "warnings": list(retrieval.warnings),
                "receivedCount": len(retrieval.events), "insertCount": 0, "updateCount": 0,
                "duplicateCount": 0, "quarantineCount": 0, "revisionCount": 0,
                "lastGoodAt": checkpoint.get("lastGoodAt"), "nextDueAt": None,
            }
            if (checkpoint.get("leaseId") != lease_id or lease_id and
                    instant(checkpoint["leaseUntil"]) <= instant(retrieved_at)):
                receipt["status"] = "superseded"
                return receipt
            if (checkpoint.get("attemptAt") and
                    instant(retrieved_at) <= instant(checkpoint["attemptAt"])):
                receipt["status"] = "superseded"
                status = "superseded"
            else:
                status = self._validate(provider, scope, retrieval, reference, retrieved_at, checkpoint, receipt)
            if status == "superseded":
                if lease_id:
                    checkpoint.pop("leaseId", None)
                    checkpoint.pop("leaseUntil", None)
                    state.put("checkpoint", *key, value=checkpoint)
                return receipt
            if status == "complete":
                try:
                    with state.publication():
                        records = self._write_events(state, provider, scope, retrieval, retrieved_at, receipt)
                except (ValueError, TypeError, KeyError) as error:
                    status = receipt["status"] = "invalid"
                    for count in ("insertCount", "updateCount", "duplicateCount", "quarantineCount", "revisionCount"):
                        receipt[count] = 0
                    receipt["warnings"].append(str(error))
                else:
                    if not receipt["quarantineCount"]:
                        checkpoint.update(lastGoodAt=retrieved_at, sourceUpdatedAt=retrieval.source_updated_at)
                    else:
                        status = receipt["status"] = "review"
                    if status == "complete":
                        coverage = self._coverage(scope, records, reference, status, retrieved_at)
                        state.put("catalog_coverage", *key, value=coverage)
            if status != "complete" and not checkpoint.get("lastGoodAt"):
                coverage = self._coverage(scope, {}, reference if status != "invalid" else None, status, retrieved_at)
                if "reconciliation" in receipt:
                    coverage.update(receipt["reconciliation"])
                state.put("catalog_coverage", *key, value=coverage)
            elif status != "complete":
                coverage = state.get("catalog_coverage", *key)
                if coverage:
                    coverage["latestAttemptState"] = status
                    state.put("catalog_coverage", *key, value=coverage)
            now = instant(retrieved_at)
            target = refresh_interval(scope, now)
            interval = (target if status == "complete"
                        else timedelta(days=7) if status == "unpublished" else None)
            receipt["nextDueAt"] = stamp(now + interval) if interval else retrieved_at
            receipt["lastGoodAt"] = checkpoint.get("lastGoodAt")
            checkpoint.update(attemptAt=retrieved_at, status=receipt["status"], nextDueAt=receipt["nextDueAt"])
            checkpoint.update(partition=scope.as_dict(), sourceId=provider.source_id)
            if status == "complete":
                checkpoint["refreshTargetSeconds"] = int(target.total_seconds())
            checkpoint.pop("leaseId", None)
            checkpoint.pop("leaseUntil", None)
            state.put("checkpoint", *key, value=checkpoint)
            state.put("checkpoint_history", *key, retrieved_at, value=checkpoint)
            state.put("catalog_attempt", *key, retrieved_at, value=receipt)
            return receipt

    def acquire(self, provider, scope, *, now, lease_id, due_only):
        with self.store.transaction(write=True) as state:
            key = (provider.source_id, *scope.identity())
            checkpoint = state.get("checkpoint", *key) or {}
            clock = instant(now)
            if checkpoint.get("leaseUntil") and instant(checkpoint["leaseUntil"]) > clock:
                return "leased"
            if due_only and checkpoint.get("nextDueAt") and instant(checkpoint["nextDueAt"]) > clock:
                return "not_due"
            checkpoint.update(leaseId=lease_id, leaseUntil=stamp(clock + timedelta(minutes=15)))
            state.put("checkpoint", *key, value=checkpoint)
            return "acquired"

    def _validate(self, provider, scope, retrieval, reference, at, checkpoint, receipt):
        status = retrieval.status
        try:
            _fixture_reference(scope, reference, at, provider)
            prior = checkpoint.get("sourceUpdatedAt")
            fresh = retrieval.source_updated_at
            if fresh and instant(fresh) > instant(at):
                raise ValueError("Batch source modification follows retrieval")
            if status == "complete" and prior and (not fresh or instant(fresh) < instant(prior)):
                status = "superseded"
            if status == "complete":
                seen = {}
                for event in retrieval.events:
                    validate_event(event, scope, at)
                    ref = event["sourceEventId"]
                    if ref in seen and event != seen[ref]:
                        raise ValueError("Conflicting observations for one source event")
                    seen[ref] = event
                dated = {key for key, event in seen.items() if
                         (event.get("startUtc") or event.get("localDate") or event.get("sourceLocalDate"))
                         and in_partition(event, scope)}
                entries = reference.get("entries") if reference else None
                if entries is not None:
                    references = {row["sourceEventId"]: row["referenceId"] for row in entries}
                    if dated != references.keys():
                        status = "partial"
                        receipt["warnings"].append("Import disagrees with independently enumerated slate")
                        receipt["reconciliation"] = {
                            "matchedIds": sorted(references[key] for key in dated & references.keys()),
                            "matchCount": len(dated & references.keys()),
                            "missingIds": sorted(references[key] for key in references.keys() - dated),
                            "extraIds": sorted(dated - references.keys()),
                        }
                elif not dated:
                    status = "unverified_empty"
        except (ValueError, TypeError, KeyError) as error:
            status = "invalid"
            receipt["warnings"].append(str(error))
        receipt["status"] = status
        return status

    def _write_events(self, state, provider, scope, retrieval, at, receipt):
        venues = {}
        for venue in retrieval.venues:
            external_id = venue["externalId"]
            if external_id in venues and venues[external_id] != venue:
                raise ValueError("Conflicting observations for one source venue")
            venues[external_id] = venue
        resolver = VenueResolver(state, self.validate_zone, lambda notice: self.record_notice(state, notice))
        returned = {}
        for observation in retrieval.events:
            external_id = observation["sourceEventId"]
            if not in_partition(observation, scope):
                continue
            if external_id in returned:
                receipt["duplicateCount"] += 1
                continue
            event = self._upsert(state, provider, observation, venues, at, resolver, receipt)
            if observation.get("startUtc") or observation.get("localDate") or observation.get("sourceLocalDate"):
                returned[external_id] = event
        return returned

    def _upsert(self, state, provider, observation, venues, at, resolver, receipt):
        source_key = (provider.source_id, observation["sourceEventId"])
        prior_id = state.get("event_identity", *source_key)
        verified_id = observation.get("verifiedSameEventId")
        event_id = prior_id or verified_id or stable_id("event", *source_key)
        existing = state.get("event", event_id)
        evidence = observation.get("identityEvidence")
        if verified_id and (not evidence or not existing or verified_id != event_id):
            self._quarantine(state, source_key, observation, at, "unverified_event_crosswalk", receipt)
            return None
        if existing and existing["sourceId"] != provider.source_id:
            self._quarantine(state, source_key, observation, at, "secondary_source_requires_review", receipt)
            return None
        previous = state.get("event_source_clock", event_id)
        if previous and not _ordered(observation, at, previous):
            receipt["duplicateCount"] += 1
            return existing
        if (observation["gameStatus"] == "cancelled" and not observation.get("statusEvidence")
                and (not existing or existing["gameStatus"] != "cancelled")):
            self._quarantine(state, source_key, observation, at, "cancellation_without_evidence", receipt)
            return None
        if (existing and existing["gameStatus"] == "cancelled" and observation["gameStatus"] != "cancelled"
                and not observation.get("statusEvidence")):
            self._quarantine(state, source_key, observation, at, "reinstatement_without_evidence", receipt)
            return None
        venue_obs = observation.get("venue") or venues.get(observation.get("sourceVenueId"))
        venue_observed_at = venue_obs.get("sourceUpdatedAt", at) if venue_obs else at
        if venue_observed_at is None:
            venue_observed_at = at
        if instant(venue_observed_at) > instant(at):
            raise ValueError("Venue update cannot follow retrieval")
        resolution = resolver.resolve_venue(
            venue_obs, provider=provider.source_id, at=venue_observed_at, recorded_at=at,
        )
        venue = resolution["venue"]
        fields = {key: observation.get(key) for key in _EVENT_FIELDS}
        for key in ("startUtc", "endUtc"):
            if fields[key]:
                fields[key] = stamp(instant(fields[key]))
        fields["conditional"] = observation.get("conditional", False)
        fields["competitionIds"] = sorted(set(observation["competitionIds"]) |
                                         set(existing["competitionIds"] if existing else []))
        fields["venueId"] = resolution["venueId"]
        fields["venueTimeZone"] = venue.get("timeZone") if venue else None
        fields["sessions"] = self._sessions(observation.get("sessions", []), event_id, fields["venueTimeZone"])
        fields["venueResolution"] = venue["resolution"] if venue else resolution["status"]
        changed = sorted(key for key, value in fields.items() if not existing or existing.get(key) != value)
        if (changed and previous and observation.get("sourceUpdatedAt") and
                observation["sourceUpdatedAt"] == previous.get("sourceUpdatedAt")):
            # A provider timestamp may be coarse. A later retrieval is retained alongside it
            # but material conflicts at the same asserted version require upstream review.
            raise ValueError("Conflicting event facts at the same source modification timestamp")
        revision = (existing["revision"] if existing else 0) + bool(changed)
        event = {
            **fields, "id": event_id, "revision": revision, "phase": observation["phase"],
            "sourceId": provider.source_id, "sourceUpdatedAt": observation.get("sourceUpdatedAt"),
            "rightsReference": provider.rights_reference, "verifiedAt": at,
        }
        state.put("event", event_id, value=event)
        state.put("event_identity", *source_key, value=event_id)
        state.put("event_source_clock", event_id,
                  value={"sourceUpdatedAt": event["sourceUpdatedAt"], "retrievedAt": at})
        if changed:
            state.put("event_revision", event_id, revision, value=event)
            self.record_notice(state, {
                "dedupeId": stable_id("event-change", event_id, str(revision)),
                "eventId": event_id, "venueId": event["venueId"],
                "oldVersion": existing["revision"] if existing else None,
                "newVersion": revision, "changedFields": changed, "changedAt": at,
            })
            receipt["updateCount" if existing else "insertCount"] += 1
            receipt["revisionCount"] += 1
        else:
            receipt["duplicateCount"] += 1
        return event

    @staticmethod
    def _sessions(sessions, event_id, zone):
        output = []
        seen = set()
        for session in sessions:
            source_id = session.get("sourceSessionId") or session.get("id")
            if not source_id or source_id in seen:
                raise ValueError("Sessions require stable and unique source IDs")
            seen.add(source_id)
            start = session.get("startUtc")
            end = session.get("endUtc")
            confidence = session.get("timeConfidence")
            if confidence not in {"confirmed", "tentative", "tbd"} or confidence == "confirmed" and not start:
                raise ValueError("Invalid session time confidence")
            if end and (not start or instant(end) <= instant(start)):
                raise ValueError("Invalid session interval")
            day = session.get("localDate")
            if day is None and start and zone:
                day = instant(start).astimezone(ZoneInfo(zone)).date().isoformat()
            output.append({
                "id": stable_id("session", event_id, source_id), "eventId": event_id,
                "venueId": session.get("venueId"), "localDate": day,
                "startUtc": stamp(instant(start)) if start else None,
                "endUtc": stamp(instant(end)) if end else None, "timeConfidence": confidence,
            })
        return sorted(output, key=lambda item: item["id"])

    @staticmethod
    def _quarantine(state, source_key, observation, at, reason, receipt):
        state.put("event_review", *source_key, value={"observation": observation, "at": at, "reason": reason})
        receipt["quarantineCount"] += 1

    @staticmethod
    def _coverage(scope, records, reference, status, at):
        reference = reference or {}
        expected = reference.get("entries")
        available = status == "complete" and expected is not None
        matches = [row for row in expected if records.get(row["sourceEventId"])] if available else None
        missing = [row["referenceId"] for row in expected if not records.get(row["sourceEventId"])] if available else None
        extras = sorted(set(records) - {row["sourceEventId"] for row in expected}) if available else None
        verified_empty = available and not expected and not extras
        located = None
        correct_venue = None
        independent_venues = None
        matched_venues = None
        if available:
            located = sum(records[row["sourceEventId"]]["venueResolution"] == "located" for row in matches)
            if all(row.get("canonicalVenueId") for row in expected):
                correct_rows = [row for row in matches if records[row["sourceEventId"]]["venueId"] == row["canonicalVenueId"]]
                correct_venue = len(correct_rows)
                independent_venues = len({row["canonicalVenueId"] for row in expected})
                matched_venues = len({row["canonicalVenueId"] for row in correct_rows})
        return {
            **scope.as_dict(), "asOf": at, "sourceAccess": "authorized",
            "publicationState": ("verified_empty" if verified_empty else "verified_populated"
                                 if available and not missing and not extras else status
                                 if status != "complete" else "unknown"),
            "publishedCount": reference.get("publishedCount") if verified_empty or reference.get("publishedCount") else None,
            "matchCount": len(matches) if available else None,
            "matchedIds": [row["referenceId"] for row in matches] if available else None,
            "missingIds": missing, "extraIds": extras, "venueIdentityCount": correct_venue,
            "venuePointCount": located,
            "independentVenueCount": independent_venues, "matchedVenueCount": matched_venues,
            "confirmedStartCount": sum(records[row["sourceEventId"]]["timeConfidence"] == "confirmed"
                                       for row in matches) if available else None,
            "verifiedAt": reference.get("verifiedAt"), "evidenceReference": reference.get("evidenceReference"),
            "latestAttemptState": status,
        }
