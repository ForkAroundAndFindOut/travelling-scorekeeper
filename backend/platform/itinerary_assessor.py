from datetime import datetime, timedelta, timezone
from itertools import permutations

from pydantic import TypeAdapter, ValidationError

from backend.catalog.wire import event_model, venue_model
from backend.finance.models import AssignmentRef, CostBasis, Expense, ExpenseKind, ProfileSnapshot
from backend.finance.pricing import FINANCE_VERSION, assignment_key
from backend.finance.repository import FinanceNotFound, FrozenFinance, SqlFinanceRepository
from backend.finance.v1 import to_v1_ledger
from backend.ingestion.schedules.storage import State as CatalogState
from backend.itineraries.service import Frozen
from backend.planning.validation.validator import VALIDATOR_VERSION, validate
from backend.planning.validation.wire import prepare_v1, read_ref, write_validation
from backend.planning.windows.eligibility import AssignmentRef as ValidationRef
from backend.routing.matrix.models import Estimate, TravelPair
from contracts.v1.catalog import SportsEvent, Venue
from contracts.v1.planning import PlanInput

from .optimizer_bridge import price_validated

FINANCE = TypeAdapter(FrozenFinance)


def utc_now():
    return datetime.now(timezone.utc)


def wire(value):
    return value.model_dump(mode="json", by_alias=True)


def canonical_plan(plan):
    """W6 stores incomplete drafts. Convert only a complete draft to the shared validation input."""
    if not (plan.get("origin") and plan.get("availability")):
        return None
    zone = plan.get("planningTimeZone", "America/New_York")
    keys = {
        "origin", "originTimeZone", "availability", "planningTimeZone", "filters", "searchScope",
        "policy", "profileId", "orderedRefs", "fixedCommitments", "selections", "action",
        "lockedRefs", "draftId", "draftVersion",
    }
    data = {
        "originTimeZone": zone, "planningTimeZone": zone, "filters": {}, "searchScope": {},
        "profileId": "default", "action": "generate",
        **{key: value for key, value in plan.items() if key in keys},
    }
    return PlanInput.model_validate(data)


def selection_key(ref):
    return ref["eventId"], ref.get("sessionId")


def finance_refs(plan):
    selections = plan.get("selections", {})
    refs = [*plan.get("orderedRefs", []), *selections.get("required", []), *selections.get("preferred", [])]
    return tuple(AssignmentRef(*key) for key in dict.fromkeys(map(selection_key, refs)))


def parking_id(ref):
    return "parking:" + assignment_key(ref)


def draft_costs(plan, revision, refs, *, fixture=False):
    lines = {item["lineId"]: item for item in revision.get("expenses", [])}
    expenses = []
    for ref in refs:
        line_id = parking_id(ref)
        entry = lines.get(line_id, {})
        amount = entry.get("amountCents", 0 if fixture else None)
        expenses.append(Expense(line_id, ExpenseKind.PARKING, CostBasis(entry.get("status", "forecast")),
                                amount, assignment_ref=ref,
                                reason="Parking cost has not been verified" if amount is None else None))
    for fixed in plan.get("fixedCommitments", []):
        line_id = fixed.get("expenseId")
        if line_id:
            entry = lines.get(line_id, {})
            amount = entry.get("amountCents")
            expenses.append(Expense(line_id, ExpenseKind.FARE, CostBasis(entry.get("status", "forecast")),
                                    amount, leg_id="fixed:" + fixed["id"],
                                    reason="Fare has not been entered" if amount is None else None))
    return tuple(expenses)


class ItineraryAssessor:
    def __init__(self, estimator, *, clock=utc_now, preserve_fixture_clock=False):
        self.estimator = estimator
        self.network = estimator.provider.network_version
        self.clock = clock
        self.preserve_fixture_clock = preserve_fixture_clock

    def freeze(self, tx, owner, revision):
        raw = revision["plan"]
        refs = finance_refs(raw)
        source = CatalogState(tx.connection, placeholder=tx.placeholder)
        events, venues, rights = {}, {}, {}
        for ref in refs:
            event = source.get("event", ref.event_id)
            if event is None:
                continue
            events[ref.event_id] = wire(event_model(event))
            rights[ref.event_id] = event.get("rightsReference", "")
            for venue_id in {event["venueId"], *(item.get("venueId") for item in event.get("sessions", []))} - {None}:
                venue = source.get("venue", venue_id)
                if venue is not None:
                    venues[venue_id] = wire(venue_model(venue))

        profile = raw.get("profileId") or "default"
        expenses = draft_costs(raw, revision, refs, fixture=self.preserve_fixture_clock)
        try:
            finances = SqlFinanceRepository.freeze_in_transaction(
                tx.rows, owner, profile, refs, [item.expense_id for item in expenses], baseline_expenses=expenses,
            )
        except FinanceNotFound:
            finances = FrozenFinance(ProfileSnapshot(profile, 1), (), expenses, (), ())
        allowed = [
            ref for ref in raw.get("orderedRefs", [])
            if self._export_allowed(rights.get(ref["eventId"], ""))
        ]
        pins = {
            "schemaVersion": "v1", "networkVersion": self.network,
            "validatorVersion": VALIDATOR_VERSION, "financeVersion": FINANCE_VERSION,
            "profileId": profile, "financeFingerprint": finances.fingerprint,
            "eventRevisions": {key: item["revision"] for key, item in events.items()},
            "pointVersions": {key: item["coordinateVersion"] for key, item in venues.items()},
        }
        return Frozen(pins, {
            "snapshot": {}, "events": events, "venues": venues, "asOf": self.clock().isoformat(),
            "finance": FINANCE.dump_python(finances, mode="json"),
            "exportPermissions": {"allowedAssignments": allowed,
                                  "includeItineraryDetails": True, "includeFinancials": True},
        }, {
            "venue": list(venues), "profile": [profile], "assignment": [assignment_key(ref) for ref in refs],
            "expense": [item.expense_id for item in expenses],
        })

    @staticmethod
    def _export_allowed(rights):
        return rights.startswith(("synthetic:", "Synthetic fixture schedule", "https://collegefootballdata.com/terms",
                                  "https://collegebasketballdata.com/terms", "CC-BY-4.0"))

    def assess(self, revision, frozen):
        raw = revision["plan"]
        try:
            plan = canonical_plan(raw)
        except ValidationError:
            plan = None
        if plan is None:
            return {"validation": {"status": "indeterminate", "violations": [{
                "code": "PLANNING_INPUT_NEEDED", "message": "Set the origin and complete the trip availability.",
            }]}, "ledger": None, "snapshot": {"stops": [], "workWindows": [], "travel": []}}

        departure = raw.get("departureUtc")
        departures = {read_ref(plan.ordered_refs[0]): datetime.fromisoformat(departure.replace("Z", "+00:00"))} if (
            departure and plan.ordered_refs
        ) else {}
        domain, snapshot, events, venues, finances = self.validation_inputs(plan, frozen, departures)
        points = [domain.origin]
        facts = {}
        for ref in domain.ordered:
            observation = snapshot.events.get(ref)
            facts[ref] = observation
            if observation and observation.point:
                points.append(observation.point)
        for commitment in domain.fixed:
            points.extend((commitment.origin, commitment.destination))
        # An ordered trip without fixed commitments only consumes adjacent legs.
        legs = permutations(dict.fromkeys(points), 2) if domain.fixed else zip(points, points[1:])
        pairs = [TravelPair(left, right) for left, right in legs]
        estimates = {edge.pair: edge for edge in self.estimator.estimate(pairs, self.network)}
        for point in points:
            same = TravelPair(point, point)
            estimates[same] = Estimate(same, "ok", 0, 0, "same_location", snapshot.as_of, self.network)
        for override in raw.get("travelOverrides", []):
            target = facts.get(ValidationRef(*selection_key(override["toRef"])))
            origin_ref = override.get("fromRef")
            origin = facts.get(ValidationRef(*selection_key(origin_ref))) if origin_ref else None
            source = origin.point if origin else domain.origin if not origin_ref else None
            seconds = override.get("durationSeconds")
            if source and target and target.point and type(seconds) is int and seconds > 0:
                pair = TravelPair(source, target.point)
                original = estimates.get(pair)
                distance = original.base_meters if original and original.status == "ok" else 0
                estimates[pair] = Estimate(pair, "ok", seconds, distance, "manual_duration", snapshot.as_of, self.network)
        validated = validate(domain, snapshot, estimates)
        boundary = write_validation(validated)
        ledger = to_v1_ledger(price_validated(validated, finances, planning_time_zone=plan.planning_time_zone))
        return {"validation": wire(boundary), "ledger": wire(ledger),
                "snapshot": self._projection(plan, events, venues, validated, ledger)}

    def validation_inputs(self, plan, frozen, departures=None):
        """Resolve the same catalog and assignment state for saved plans and live previews."""
        events = {key: SportsEvent.model_validate(value) for key, value in frozen.facts["events"].items()}
        venues = {key: Venue.model_validate(value) for key, value in frozen.facts["venues"].items()}
        as_of = datetime.fromisoformat(frozen.facts["asOf"])
        finances = FINANCE.validate_python(frozen.facts["finance"])
        assignment_states = {
            ValidationRef(state.assignment_ref.event_id, state.assignment_ref.session_id): state.status.value
            for state in finances.assignment_states
        }
        domain, snapshot, _ = prepare_v1(
            plan, events=events, venues=venues, estimates=[], as_of=as_of, network_version=self.network,
            assignment_states=assignment_states, departure_by_anchor=departures,
            valid_until={} if self.preserve_fixture_clock else {
                key: model.verified_at + timedelta(hours=12) for key, model in events.items()
            },
        )
        return domain, snapshot, events, venues, finances

    @staticmethod
    def _projection(plan, events, venues, validated, ledger):
        windows = {window.ref: window for window in validated.windows}
        stops = []
        for ref in plan.ordered_refs:
            event = events.get(ref.event_id)
            window = windows.get(read_ref(ref))
            event_venue = event.venue_id if event else None
            if event and ref.session_id:
                event_venue = next((session.venue_id for session in event.sessions if session.id == ref.session_id),
                                   event_venue)
            venue = venues.get(event_venue)
            stops.append({
                "assignmentRef": wire(ref), "label": event.name if event else ref.event_id,
                "location": (venue.address or venue.name) if venue else None,
                "startUtc": window.arrival.isoformat() if window else None,
                "endUtc": window.release.isoformat() if window else None,
                "status": event.status if event else "missing",
            })
        travel = [
            {"label": "Road leg", "unit": "seconds and meters", "status": edge.status,
             "detail": f"{edge.base_seconds} seconds, {edge.base_meters} meters ({edge.source})"}
            for edge in validated.road_legs
        ]
        return {"stops": stops, "workWindows": stops, "travel": travel, "assumptions": ledger.assumptions}
