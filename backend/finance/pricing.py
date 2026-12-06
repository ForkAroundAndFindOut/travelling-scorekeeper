"""Deterministic USD ledger used by the editor, ranker and saved exports."""

import json
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from fractions import Fraction

from .models import (
    WORK, AssignmentRef, AssignmentState, AssignmentStatus, CostBasis, Expense, ExpenseKind,
    Ledger, LedgerLine, LineKind, MissingLine, PricingStatus, ProfileSnapshot, Segment, SegmentKind,
)

FINANCE_VERSION = "finance-v1"
METERS_PER_MILE = Fraction("1609.344")
SECOND_PER_HOUR = 3600
PHYSICAL = frozenset({SegmentKind.DRIVE, SegmentKind.TRANSIT})
RESERVED = PHYSICAL | {SegmentKind.BUFFER, SegmentKind.BREAK}
REIMBURSEMENTS = frozenset({LineKind.MILEAGE_REIMBURSEMENT, LineKind.PARKING_REIMBURSEMENT,
                            LineKind.TOLL_REIMBURSEMENT, LineKind.EXPENSE_REIMBURSEMENT})
EXPENSES = frozenset({LineKind.PARKING, LineKind.TOLL, LineKind.FARE, LineKind.CUSTOM})
PROJECTED_WORK = frozenset({AssignmentStatus.UNASSESSED, AssignmentStatus.AVAILABLE,
                            AssignmentStatus.REQUESTED})


def round_cent(value: Fraction) -> int:
    magnitude = abs(value)
    rounded = (2 * magnitude.numerator + magnitude.denominator) // (2 * magnitude.denominator)
    return rounded if value >= 0 else -rounded


def amount_cents(rate_usd: Decimal, units: int, units_per_rate: Fraction | int) -> int:
    return round_cent(Fraction(rate_usd) * 100 * units / units_per_rate)


def assignment_key(ref: AssignmentRef) -> str:
    return json.dumps((ref.event_id, ref.session_id), ensure_ascii=True, separators=(",", ":"))


def _work_lines(work, states, profile):
    billable = 0
    lines = []
    for ref in sorted(work, key=assignment_key):
        state = states[ref]
        terms = state.work_override or profile.work
        eligible = sum(part.seconds for part in work[ref] if part.kind in terms.eligible)
        if not eligible:
            continue
        if terms.fixed_fee_cents is not None:
            amount, units, unit = terms.fixed_fee_cents, 1, "assignment"
            billable += eligible
        else:
            units, unit = max(eligible, terms.minimum_billable_seconds), "second"
            billable += units
            amount = None if terms.hourly_usd is None else amount_cents(terms.hourly_usd, units, SECOND_PER_HOUR)
        lines.append(LedgerLine(
            "work:" + assignment_key(ref), LineKind.WORK_PAY, amount, CostBasis.FORECAST,
            assignment_ref=ref, units=units, unit=unit, rate_usd=terms.hourly_usd,
            rate_unit="hour" if terms.hourly_usd is not None else None,
            work_status=state.status, projected=state.status in PROJECTED_WORK,
            reason="work_pay_unconfigured" if amount is None and profile.flag_missing_work_pay else None,
        ))
    return lines, billable


def _travel_time_eligible(part: Segment, profile: ProfileSnapshot) -> bool:
    return part.kind in profile.paid_travel if part.time_billable is None else part.time_billable


def _travel_lines(segments, profile):
    travel_seconds = defaultdict(int)
    distances = defaultdict(set)
    drives = set()
    billable_drives = set()
    for part in segments:
        if part.kind == SegmentKind.DRIVE:
            drives.add(part.leg_id)
            if part.mileage_billable:
                billable_drives.add(part.leg_id)
            if part.distance_meters is not None:
                distances[part.leg_id].add(part.distance_meters)
        if part.kind not in WORK and _travel_time_eligible(part, profile) and part.seconds:
            travel_seconds[part.leg_id] += part.seconds

    lines = []
    for leg_id, seconds in sorted(travel_seconds.items(), key=lambda entry: (entry[0] is not None, entry[0])):
        identity = "trip" if leg_id is None else "leg:" + leg_id
        lines.append(LedgerLine(
            "travel:" + identity, LineKind.TRAVEL_PAY,
            amount_cents(profile.travel_hourly_usd, seconds, SECOND_PER_HOUR), CostBasis.FORECAST,
            leg_id=leg_id, units=seconds, unit="second", rate_usd=profile.travel_hourly_usd,
            rate_unit="hour",
        ))

    distance = 0
    missing_lines = []
    for leg_id in sorted(drives):
        observations = distances[leg_id]
        if len(observations) > 1:
            raise ValueError(f"Conflicting total road distances for leg {leg_id!r}")
        meters = next(iter(observations), None)
        if distance is not None:
            distance = distance + meters if meters is not None else None
        for kind, rate in ((LineKind.MILEAGE_REIMBURSEMENT, profile.mileage_usd_per_mile),
                           (LineKind.VEHICLE, profile.vehicle_usd_per_mile)):
            if not rate or (kind == LineKind.MILEAGE_REIMBURSEMENT and leg_id not in billable_drives):
                continue
            line_id = f"{kind.value}:{leg_id}"
            amount = amount_cents(rate, meters, METERS_PER_MILE) if meters is not None else None
            reason = "road_distance_unknown" if amount is None else None
            lines.append(LedgerLine(line_id, kind, amount, CostBasis.FORECAST, leg_id=leg_id,
                                    units=meters, unit="meter", rate_usd=rate, rate_unit="mile", reason=reason))
            if reason and kind == LineKind.VEHICLE:
                missing_lines.append(MissingLine(line_id, ExpenseKind.VEHICLE, reason, leg_id=leg_id))
    return lines, sum(travel_seconds.values()), distance, missing_lines


def _expense_lines(expenses, selected_refs, leg_ids):
    entries: dict[str, dict[CostBasis, Expense]] = defaultdict(dict)
    for expense in expenses:
        prior = entries[expense.expense_id].setdefault(expense.basis, expense)
        if prior != expense:
            raise ValueError(f"Conflicting {expense.basis.value} for expense {expense.expense_id!r}")

    lines = []
    missing = []
    for expense_id, versions in sorted(entries.items()):
        scope = {(e.kind, e.assignment_ref, e.leg_id) for e in versions.values()}
        if len(scope) != 1:
            raise ValueError(f"Expense scope differs across forecast and actual for {expense_id!r}")
        expense = versions.get(CostBasis.ACTUAL) or versions[CostBasis.FORECAST]
        if expense.assignment_ref is not None and expense.assignment_ref not in selected_refs:
            continue
        if expense.leg_id is not None and expense.leg_id not in leg_ids:
            continue
        line_id = "expense:" + expense_id
        details = dict(assignment_ref=expense.assignment_ref, leg_id=expense.leg_id, expense_id=expense_id,
                       units=1, unit="expense", reason=expense.reason, label=expense.label)
        lines.append(LedgerLine(line_id, LineKind(expense.kind.value), expense.amount_cents, expense.basis, **details))
        if expense.amount_cents is None:
            missing.append(MissingLine(line_id, expense.kind, expense.reason, expense.assignment_ref,
                                       expense_id, expense.leg_id))
        if expense.reimbursed:
            reimbursement = {
                ExpenseKind.PARKING: LineKind.PARKING_REIMBURSEMENT,
                ExpenseKind.TOLL: LineKind.TOLL_REIMBURSEMENT,
            }.get(expense.kind, LineKind.EXPENSE_REIMBURSEMENT)
            lines.append(LedgerLine("reimbursement:" + expense_id, reimbursement, expense.amount_cents,
                                    expense.basis, **details))
    return lines, missing


def price(
    timeline: Iterable[Segment],
    profile_snapshot: ProfileSnapshot,
    assignment_states: Iterable[AssignmentState],
    expenses: Iterable[Expense],
) -> Ledger:
    """Price selected segments independently of feasibility. Defer ranking to the full ledger."""
    states: dict[AssignmentRef, AssignmentState] = {}
    for state in assignment_states:
        if states.setdefault(state.assignment_ref, state) != state:
            raise ValueError(f"Conflicting assignment state for {state.assignment_ref!r}")
    segments = []
    work = defaultdict(list)
    leg_ids: set[str] = set()
    for part in timeline:
        if part.kind in WORK:
            state = states.setdefault(part.assignment_ref, AssignmentState(part.assignment_ref))
            if state.status == AssignmentStatus.UNAVAILABLE:
                continue
            work[part.assignment_ref].append(part)
        if part.leg_id is not None:
            leg_ids.add(part.leg_id)
        segments.append(part)

    work_lines, work_billable = _work_lines(work, states, profile_snapshot)
    travel_lines, travel_billable, distance, missing_lines = _travel_lines(segments, profile_snapshot)
    expenses_lines, unknown_expenses = _expense_lines(expenses, work.keys(), leg_ids)
    missing_lines.extend(unknown_expenses)
    lines = work_lines + travel_lines + expenses_lines
    if profile_snapshot.per_diem_cents:
        for day in sorted({part.per_diem_day for part in segments if part.per_diem_day is not None}):
            lines.append(LedgerLine("per_diem:" + day, LineKind.PER_DIEM, profile_snapshot.per_diem_cents,
                                    CostBasis.FORECAST, units=1, unit="day"))

    known = defaultdict(int)
    for line in lines:
        if line.amount_cents is not None:
            known[line.kind] += line.amount_cents
    work_pay, travel_pay, per_diem = known[LineKind.WORK_PAY], known[LineKind.TRAVEL_PAY], known[LineKind.PER_DIEM]
    reimbursement = sum(known[kind] for kind in REIMBURSEMENTS)
    operating, other = known[LineKind.VEHICLE], sum(known[kind] for kind in EXPENSES)
    gross, cost = work_pay + travel_pay + per_diem + reimbursement, operating + other
    net = None if any(line.amount_cents is None for line in lines) else gross - cost
    assumptions = set()
    if any(states[ref].status in PROJECTED_WORK for ref in work):
        assumptions.add("unconfirmed_work_projected")
    if any(line.reason == "work_pay_unconfigured" for line in work_lines):
        assumptions.add("work_pay_unconfigured")
    if any(line.basis == CostBasis.FORECAST for line in expenses_lines):
        assumptions.add("forecast_expenses_used")
    if any(line.basis == CostBasis.ACTUAL for line in expenses_lines):
        assumptions.add("actual_expenses_replace_forecasts")

    status = PricingStatus.KNOWN
    if net is None:
        status = PricingStatus.INCOMPLETE
    elif assumptions & {"unconfirmed_work_projected", "forecast_expenses_used"} or travel_lines or per_diem:
        status = PricingStatus.ESTIMATED
    committed = sum(part.seconds for part in segments if part.kind in WORK | PHYSICAL | profile_snapshot.extra_committed)
    driving = [part for part in segments if part.kind == SegmentKind.DRIVE]
    unpaid_driving = sum(part.seconds for part in driving if not profile_snapshot.travel_hourly_usd
                         or not _travel_time_eligible(part, profile_snapshot))
    hourly = round_cent(Fraction(net * SECOND_PER_HOUR, committed)) if net is not None and committed else None
    return Ledger(
        finance_version=FINANCE_VERSION, profile_id=profile_snapshot.profile_id, profile_version=profile_snapshot.version,
        pricing_status=status, lines=tuple(lines), missing_lines=tuple(missing_lines), assumptions=tuple(sorted(assumptions)),
        work_pay_cents=work_pay, travel_pay_cents=travel_pay, reimbursements_cents=reimbursement,
        per_diem_cents=per_diem, gross_cents=gross, operating_costs_cents=operating, expenses_cents=other,
        costs_cents=cost, net_cents=net, billable_seconds=work_billable + travel_billable,
        committed_seconds=committed, driving_seconds=sum(part.seconds for part in driving),
        unpaid_driving_seconds=unpaid_driving,
        reserved_travel_seconds=sum(part.seconds for part in segments if part.kind in RESERVED),
        distance_meters=distance, net_per_committed_hour_cents=hourly,
    )
