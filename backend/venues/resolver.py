"""Resolve provider venue observations within the caller's transaction."""

from collections.abc import Callable
from datetime import datetime
import json
from math import isfinite
import unicodedata
from uuid import NAMESPACE_URL, uuid5


def stable_id(kind: str, *identity: str) -> str:
    return str(uuid5(NAMESPACE_URL, json.dumps(["ts", kind, *identity])))


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def point(value: dict | None) -> dict | None:
    if value is None:
        return None
    for axis, limit in (("latitude", 90), ("longitude", 180)):
        coordinate = value.get(axis)
        if (type(coordinate) not in (int, float) or not isfinite(coordinate)
                or not -limit <= coordinate <= limit):
            raise ValueError(f"Invalid WGS84 {axis}")
    return {axis: value[axis] for axis in ("latitude", "longitude")}


def _physical_key(body: dict) -> tuple[str, str, str, str] | None:
    parts = [body.get(k) for k in ("name", "city", "country", "address")]
    return tuple(map(normalized, parts)) if all(parts) else None


def _result(state: str, venue: dict | None, evidence: str) -> dict:
    return {
        "status": state, "venueId": venue["id"] if venue else None, "venue": venue,
        "evidence": [evidence], "confidence": "verified" if venue else "unresolved",
    }


class VenueResolver:
    def __init__(self, store, validate_zone: Callable[[str], object], emit: Callable[[dict], None]):
        self.store = store
        self.validate_zone = validate_zone
        self.emit = emit

    def resolve_venue(self, observation: dict | None, *, provider: str, at: str, recorded_at: str | None = None) -> dict:
        if not observation:
            return _result("unresolved", None, "no_venue_observation")
        external_id = observation.get("externalId")
        evidence = observation.get("evidence")
        mapped = self.store.get("venue_identity", provider, external_id) if external_id else None
        approved_id = observation.get("verifiedSameSiteId")
        if approved_id and (not evidence or mapped and mapped != approved_id):
            return self._review(observation, provider, at, "conflicting_venue_crosswalk")
        venue_id = mapped or approved_id
        existing = self.store.get("venue", venue_id) if venue_id else None
        reason = "provider_crosswalk" if mapped else "verified_same_site"
        if venue_id and not existing:
            return self._review(observation, provider, at, "unknown_canonical_venue")
        if not existing:
            physical_key = _physical_key(observation)
            if physical_key and evidence:
                existing = self.store.get("venue", self.store.get("venue_physical", *physical_key))
                reason = "verified_name_and_address"
            if not existing and (not evidence or not observation.get("name") or not (external_id or physical_key)):
                return self._review(observation, provider, at, "insufficient_venue_identity", "unresolved")
        observed_point = point(observation.get("point"))
        observed_entrance = point(observation.get("entrance"))
        zone = observation.get("timeZone")
        if zone:
            self.validate_zone(zone)
        if (observed_point or observed_entrance) and not evidence:
            return self._review(observation, provider, at, "unverified_coordinates")
        physical_key = _physical_key(observation)
        other = self.store.get("venue_physical", *physical_key) if physical_key else None
        if existing and other and other != existing["id"]:
            return self._review(observation, provider, at, "conflicting_physical_key")
        if existing:
            for field in ("city", "region", "country", "address"):
                before, after = existing.get(field), observation.get(field)
                if before and after and normalized(before) != normalized(after):
                    if not (approved_id == existing["id"] and evidence):
                        return self._review(observation, provider, at, "conflicting_venue_location")
            venue = dict(existing)
            previous = existing.get("verifiedAt")
            late = previous and datetime.fromisoformat(at.replace("Z", "+00:00")) <= datetime.fromisoformat(previous.replace("Z", "+00:00"))
            if evidence and not late:
                old_name = venue["name"]
                for field in ("name", "city", "region", "country", "address", "timeZone", "website"):
                    if observation.get(field):
                        venue[field] = observation[field]
                if normalized(venue["name"]) != normalized(old_name):
                    venue["aliases"] = sorted(set([*venue["aliases"], old_name]) - {venue["name"]})
                self._update_point(venue, observation, "point", "coordinateVersion", observed_point, evidence)
                self._update_point(venue, observation, "entrance", "entranceVersion", observed_entrance, evidence)
                venue["provenance"] = evidence
                venue["verifiedAt"] = at
            venue["resolution"] = "located" if venue["point"] else "no_point"
            changed = sorted(key for key in venue if key not in {"verifiedAt", "provenance"} and venue[key] != existing[key])
            if changed:
                venue["revision"] += 1
                self.emit({
                    "dedupeId": stable_id("venue-change", venue["id"], str(venue["revision"])),
                    "venueId": venue["id"], "eventId": None, "oldVersion": existing["revision"],
                    "newVersion": venue["revision"], "changedFields": changed, "changedAt": recorded_at or at,
                })
            state = "matched"
        else:
            identity = (provider, external_id) if external_id else physical_key
            venue = {
                "id": stable_id("venue", *identity), "aliases": [], "revision": 1,
                "point": observed_point, "entrance": observed_entrance,
                "coordinateVersion": 1 if observed_point else None,
                "entranceVersion": 1 if observed_entrance else None,
                "pointProvenance": (observation.get("pointEvidence") or evidence) if observed_point else None,
                "entranceProvenance": (observation.get("entranceEvidence") or evidence) if observed_entrance else None,
                "provenance": evidence, "verifiedAt": at,
                **{key: observation.get(key) for key in
                   ("name", "city", "region", "country", "address", "timeZone", "website")},
            }
            state, reason = "created", "verified_observation"
        venue["resolution"] = "located" if venue["point"] else "no_point"
        if physical_key:
            self.store.put("venue_physical", *physical_key, value=venue["id"])
        if external_id:
            self.store.put("venue_identity", provider, external_id, value=venue["id"])
        self.store.put("venue", venue["id"], value=venue)
        if not existing or venue["revision"] != existing["revision"]:
            self.store.put("venue_revision", venue["id"], venue["revision"],
                           value={"recordedAt": recorded_at or at, "venue": venue})
        return _result(state, venue, reason)

    @staticmethod
    def _update_point(venue, observation, field, version, value, evidence):
        explicit_removal = observation.get("verifiedPointRemoval") == field
        if (value or explicit_removal) and value != venue[field]:
            venue[field] = value
            venue[version] = (venue[version] or 0) + 1
            venue[f"{field}Provenance"] = observation.get(f"{field}Evidence") or evidence

    def _review(self, observation, provider, at, reason, state="ambiguous"):
        identity = observation.get("externalId") or json.dumps(observation, sort_keys=True)
        self.store.put("venue_review", stable_id("venue-review", provider, identity, reason),
                       value={"provider": provider, "observedAt": at, "reason": reason,
                              "observation": observation})
        return _result(state, None, reason)
