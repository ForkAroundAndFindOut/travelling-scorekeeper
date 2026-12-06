"""Adapters between W0's pinned v1 contract and the finance inputs."""

from collections.abc import Mapping
from dataclasses import dataclass

from contracts.v1 import models as v1
from contracts.v1.planning import MissingLine, MoneyLine

from .models import WORK, AssignmentRef, Ledger, LineKind, Segment, SegmentKind
from .pricing import price
from .repository import FrozenFinance

NAMES = {
    LineKind.WORK_PAY: "Work pay", LineKind.TRAVEL_PAY: "Travel pay", LineKind.PER_DIEM: "Per diem",
    LineKind.MILEAGE_REIMBURSEMENT: "Mileage reimbursement", LineKind.VEHICLE: "Vehicle operating cost",
    LineKind.PARKING_REIMBURSEMENT: "Parking reimbursement", LineKind.TOLL_REIMBURSEMENT: "Toll reimbursement",
    LineKind.EXPENSE_REIMBURSEMENT: "Expense reimbursement", LineKind.PARKING: "Parking", LineKind.TOLL: "Toll",
    LineKind.FARE: "Fare", LineKind.CUSTOM: "Custom expense",
}


@dataclass(frozen=True)
class IntervalPricingDetails:
    """Facts from W5 keyed by index in the pinned Validation.timeline list."""

    work_phase: SegmentKind | None = None
    leg_id: str | None = None
    time_billable: bool | None = None
    mileage_billable: bool = True
    per_diem_day: str | None = None


def _segment(interval, index, details):
    duration = interval.end_utc - interval.start_utc
    if duration.microseconds or duration.days < 0:
        raise ValueError("Finance requires nonnegative timeline intervals with whole-second durations")
    ref = AssignmentRef(interval.ref.event_id, interval.ref.session_id) if interval.ref else None
    if details.work_phase is not None and (interval.kind != "work" or details.work_phase not in WORK):
        raise ValueError("A work phase must name a work segment on a work interval")
    if interval.kind == "work":
        kind = details.work_phase or SegmentKind.GAME
    elif interval.kind == "contingency":
        kind = SegmentKind.BUFFER
    else:
        kind = SegmentKind(interval.kind)
    leg_id = details.leg_id
    if leg_id is None and kind in {SegmentKind.DRIVE, SegmentKind.TRANSIT, SegmentKind.BUFFER, SegmentKind.BREAK}:
        leg_id = f"interval:{index}"
    time_billable = details.time_billable
    if time_billable is None and kind != SegmentKind.DRIVE and interval.billable:
        time_billable = True
    return Segment(kind, duration.days * 86_400 + duration.seconds, ref, leg_id, interval.distance_meters,
                   time_billable, details.mileage_billable, details.per_diem_day)


def segments_from_validation(validation: v1.Validation,
                             details: Mapping[int, IntervalPricingDetails] | None = None) -> tuple[Segment, ...]:
    metadata = details or {}
    if set(metadata) - set(range(len(validation.timeline))):
        raise ValueError("Pricing details refer to a missing timeline interval")
    return tuple(_segment(interval, index, metadata.get(index, IntervalPricingDetails()))
                 for index, interval in enumerate(validation.timeline))


def _ref(value: AssignmentRef | None) -> v1.AssignmentRef | None:
    return v1.AssignmentRef(event_id=value.event_id, session_id=value.session_id) if value else None


def _label(line) -> str:
    name = line.label or NAMES[line.kind]
    if line.work_status is not None:
        status = "projected work" if line.projected else f"{line.work_status.value} work"
        return f"{name} ({status})"
    return name


def to_v1_ledger(ledger: Ledger) -> v1.Ledger:
    return v1.Ledger(
        finance_version=ledger.finance_version, status=ledger.pricing_status.value,
        work_pay_cents=ledger.work_pay_cents, travel_pay_cents=ledger.travel_pay_cents,
        reimbursement_cents=ledger.reimbursements_cents, gross_cents=ledger.gross_cents,
        operating_cost_cents=ledger.operating_costs_cents, known_expense_cents=ledger.expenses_cents,
        net_cents=ledger.net_cents, billable_seconds=ledger.billable_seconds, committed_seconds=ledger.committed_seconds,
        net_per_committed_hour_cents=ledger.net_per_committed_hour_cents,
        lines=[MoneyLine(id=line.line_id, kind=line.kind.value, label=_label(line), amount_cents=line.amount_cents,
                         unit="USD cents", valuation="unknown" if line.amount_cents is None else line.basis.value,
                         ref=_ref(line.assignment_ref)) for line in ledger.lines],
        missing_lines=[MissingLine(expense_line_id=line.line_id, kind=line.expense_kind.value,
                                   reason=line.reason, ref=_ref(line.assignment_ref)) for line in ledger.missing_lines],
        assumptions=list(ledger.assumptions),
    )


def price_validation(validation: v1.Validation, inputs: FrozenFinance,
                     details: Mapping[int, IntervalPricingDetails] | None = None) -> v1.Ledger:
    """Use the same full ledger for feasible and infeasible assessments."""
    timeline = segments_from_validation(validation, details)
    return to_v1_ledger(price(timeline, inputs.profile, inputs.assignment_states, inputs.expenses))
