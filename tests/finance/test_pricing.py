"""Synthetic arithmetic fixtures. All IDs, schedules, rates and expenses are invented."""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest

from backend.finance import FINANCE_VERSION, price
from backend.finance.models import (
    AssignmentRef, AssignmentState, AssignmentStatus, CostBasis, Expense, ExpenseKind,
    LineKind, PricingStatus, ProfileSnapshot, Segment, SegmentKind, WorkTerms,
)


def test_golden_six_assignments_and_nine_driving_hours():
    refs = tuple(AssignmentRef(f"synthetic:event-{n}") for n in range(6))
    work = tuple(Segment(SegmentKind.GAME, 14_400, ref) for ref in refs)
    travel = (Segment(SegmentKind.DRIVE, 32_400, leg_id="synthetic:road", distance_meters=724_205),)
    profile = ProfileSnapshot("synthetic:golden", 1, WorkTerms(hourly_usd=Decimal("60")),
                              Decimal("25"), Decimal("0.55"), Decimal("0.30"))
    states = tuple(AssignmentState(ref, AssignmentStatus.CONFIRMED) for ref in refs)
    costs = (Expense("synthetic:other", ExpenseKind.CUSTOM, CostBasis.FORECAST, 8_000),)

    result = price(work + travel, profile, states, costs)

    assert (result.work_pay_cents, result.travel_pay_cents, result.reimbursements_cents) == (144_000, 22_500, 24_750)
    assert (result.gross_cents, result.operating_costs_cents, result.costs_cents) == (191_250, 13_500, 21_500)
    assert (result.net_cents, result.net_per_committed_hour_cents) == (169_750, 5_144)
    assert result.billable_seconds == result.committed_seconds == 118_800
    assert result.finance_version == FINANCE_VERSION
    with pytest.raises(FrozenInstanceError):
        result.lines[0].amount_cents = 0


def test_fixed_fee_minimum_mixed_time_mileage_and_reserved_time():
    fixed = AssignmentRef("synthetic:tournament", "synthetic:round-one")
    hourly = AssignmentRef("synthetic:event-2")
    unavailable = AssignmentRef("synthetic:event-3")
    profile = ProfileSnapshot(
        "synthetic:profile", 1, WorkTerms(hourly_usd=Decimal("60"), minimum_billable_seconds=3600),
        Decimal("24"), Decimal("0.50"), Decimal("0.25"), per_diem_cents=1_200,
        extra_committed=frozenset({SegmentKind.BUFFER}),
    )
    states = (
        AssignmentState(fixed, AssignmentStatus.CONFIRMED, WorkTerms(fixed_fee_cents=15_000,
                        eligible={SegmentKind.GAME})),
        AssignmentState(hourly, AssignmentStatus.REQUESTED),
        AssignmentState(unavailable, AssignmentStatus.UNAVAILABLE),
    )
    timeline = (
        Segment(SegmentKind.SETUP, 1800, fixed), Segment(SegmentKind.GAME, 3600, fixed),
        Segment(SegmentKind.TEARDOWN, 1200, fixed), Segment(SegmentKind.GAME, 1800, hourly),
        Segment(SegmentKind.GAME, 900, unavailable),
        Segment(SegmentKind.DRIVE, 1800, leg_id="synthetic:road", distance_meters=16_093,
                mileage_billable=False, per_diem_day="2026-12-04"),
        Segment(SegmentKind.BUFFER, 900, leg_id="synthetic:road", per_diem_day="2026-12-04"),
        Segment(SegmentKind.BREAK, 900, leg_id="synthetic:road"),
        Segment(SegmentKind.TRANSIT, 900, leg_id="synthetic:rail", time_billable=True),
        Segment(SegmentKind.WAIT, 900), Segment(SegmentKind.REST, 28_800),
    )
    excluded_cost = Expense("synthetic:excluded-cost", ExpenseKind.PARKING, CostBasis.FORECAST, 1200, unavailable)
    result = price(timeline, profile, states, [excluded_cost])
    by_ref = {line.assignment_ref: line for line in result.lines if line.kind == LineKind.WORK_PAY}
    assert (by_ref[fixed].amount_cents, by_ref[fixed].unit, by_ref[fixed].projected) == (15_000, "assignment", False)
    assert (by_ref[hourly].amount_cents, by_ref[hourly].units, by_ref[hourly].projected) == (6_000, 3600, True)
    assert result.billable_seconds == 9900
    assert result.committed_seconds == 12_000
    assert (result.driving_seconds, result.reserved_travel_seconds) == (1800, 4500)
    assert (result.reimbursements_cents, result.operating_costs_cents, result.expenses_cents) == (0, 250, 0)
    assert (result.travel_pay_cents, result.per_diem_cents, result.net_cents) == (1800, 1200, 23_750)
    assert result.pricing_status == PricingStatus.ESTIMATED


def test_incomplete_parking_clear_restore_and_actual_preserve_earlier_ledger():
    ref = AssignmentRef("synthetic:greenville", "synthetic:shift")
    profile = ProfileSnapshot("synthetic:profile", 1, WorkTerms(fixed_fee_cents=4_550))
    timeline = [Segment(SegmentKind.GAME, 3600, ref)]
    states = [AssignmentState(ref, AssignmentStatus.CONFIRMED)]
    missing = Expense("synthetic:greenville-parking", ExpenseKind.PARKING, CostBasis.FORECAST, None, ref,
                      reason="parking_unknown")
    ten_dollars = replace(missing, amount_cents=1000, reason=None)
    twenty_dollars = replace(ten_dollars, amount_cents=2000)
    actual = replace(twenty_dollars, basis=CostBasis.ACTUAL, amount_cents=1800)
    shared = Expense("synthetic:shared-toll", ExpenseKind.TOLL, CostBasis.FORECAST, 610, reimbursed=True)

    original = price(timeline, profile, states, [shared, missing, shared])
    priced_ten = price(timeline, profile, states, [shared, ten_dollars, shared])
    cleared = price(timeline, profile, states, [shared, missing])
    priced_twenty = price(timeline, profile, states, [shared, twenty_dollars])
    applied = price(timeline, profile, states, [actual, shared, actual, twenty_dollars])

    assert original == cleared
    assert original.pricing_status == PricingStatus.INCOMPLETE and not original.comparable
    assert (original.gross_cents, original.costs_cents, original.net_cents) == (5160, 610, None)
    missing_line, = original.missing_lines
    assert (missing_line.line_id, missing_line.expense_kind, missing_line.reason, missing_line.assignment_ref) == (
        "expense:synthetic:greenville-parking", ExpenseKind.PARKING, "parking_unknown", ref,
    )
    assert (priced_ten.net_cents, priced_twenty.net_cents, applied.net_cents) == (3550, 2550, 2750)
    parking, = (line for line in applied.lines if line.kind == LineKind.PARKING)
    assert (parking.basis, parking.line_id, parking.amount_cents) == (CostBasis.ACTUAL, missing_line.line_id, 1800)
    assert priced_ten.comparable and applied.comparable and original.net_cents is None


def test_round_each_line_half_up_and_keep_zero_or_negative_net():
    refs = [AssignmentRef(f"synthetic:{n}") for n in range(2)]
    timeline = [Segment(SegmentKind.GAME, 1800, ref) for ref in refs]
    profile = ProfileSnapshot("synthetic:profile", 1, WorkTerms(hourly_usd=Decimal("0.01")))
    assert price(timeline, profile, [], []).net_cents == 2
    cost = Expense("synthetic:fare", ExpenseKind.FARE, CostBasis.ACTUAL, 3)
    assert price(timeline, profile, [], [replace(cost, amount_cents=2)]).net_cents == 0
    assert price(timeline, profile, [], [cost]).net_per_committed_hour_cents == -1
    assert price([], profile, [], [cost]).net_cents == -3
    assert price([], profile, [], [cost]).net_per_committed_hour_cents is None
