"""Synthetic W6/W8 consumer fixtures built with W0's pinned boundary models."""

import csv
import io
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from contracts.v1 import models as v1

from backend.finance.assessment import assess_finances, export_finances
from backend.finance.models import (
    AssignmentRef, AssignmentState, AssignmentStatus, CostBasis, Expense, ExpenseKind, ProfileSnapshot,
    SegmentKind, WorkTerms,
)
from backend.finance.repository import FrozenFinance
from backend.finance.v1 import IntervalPricingDetails, price_validation, segments_from_validation, to_v1_ledger


def interval(kind, start_at, seconds, **kwargs):
    start = datetime(2026, 12, 4, 16, tzinfo=timezone.utc) + timedelta(seconds=start_at)
    return v1.TimelineInterval(kind=kind, start_utc=start, end_utc=start + timedelta(seconds=seconds),
                               display_zone="UTC", provenance="synthetic:timing", **kwargs)


def validation(timeline, status="feasible"):
    return v1.Validation(status=status, validator_version="synthetic:w5", timeline=timeline, leg_estimates=[],
                         assignment_windows=[], minimum_slack_seconds=None, metrics={}, violations=[], warnings=[])


def test_shared_unknown_parking_can_be_repriced_with_same_identity_and_export_totals():
    fixture_path = Path(__file__).resolve().parents[2] / "contracts" / "v1" / "fixtures.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert data["synthetic"]
    example = next(case for case in data["cases"] if case["name"] == "incomplete-ledger")
    seed = v1.Ledger.model_validate(example["data"]).missing_lines[0]
    ref = AssignmentRef(seed.ref.event_id, seed.ref.session_id)
    parking = Expense(seed.expense_line_id, ExpenseKind(seed.kind), CostBasis.FORECAST, None, ref, reason=seed.reason)
    inputs = FrozenFinance(ProfileSnapshot("synthetic:golden", 1, WorkTerms(hourly_usd=Decimal("60"))),
                           (AssignmentState(ref, AssignmentStatus.REQUESTED),), (parking,), ((ref, 1),),
                           ((parking.expense_id, 0),))
    timeline = [interval("work", 0, 7200, ref=seed.ref)]
    feasible = validation(timeline)
    provider = validation(timeline, "infeasible")
    originally_ranker = price_validation(feasible, inputs)
    originally_editor = price_validation(provider, inputs)
    assert originally_ranker == originally_editor
    assert provider.status == "infeasible"
    assert originally_editor.gross_cents == 12000 and originally_editor.net_cents is None
    assert originally_editor.status == "incomplete"
    assert originally_editor.missing_lines[0].ref == seed.ref
    assert originally_editor.missing_lines[0].expense_line_id == originally_editor.lines[-1].id
    assert originally_editor.lines[0].label == "Work pay (projected work)"

    amended = replace(inputs, expenses=(replace(parking, amount_cents=1000, reason=None),),
                      expense_revisions=((parking.expense_id, 1),))
    current_ranker = price_validation(feasible, amended)
    current_editor = assess_finances(segments_from_validation(provider), amended, provider.status)
    assert current_editor.validation_status == "infeasible"
    assert current_ranker == to_v1_ledger(current_editor.ledger)
    assert export_finances(current_ranker) == export_finances(to_v1_ledger(current_editor.ledger))
    assert current_ranker.lines[-1].id == originally_editor.missing_lines[0].expense_line_id
    assert current_ranker.net_cents == 11000 and originally_editor.net_cents is None

    selected = export_finances(originally_editor)
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["id", "amountCents", "unit", "valuation"], extrasaction="ignore")
    writer.writeheader()
    writer.writerows(selected["lines"])
    output.seek(0)
    lines = list(csv.DictReader(output))
    assert [(line["amountCents"], line["unit"], line["valuation"]) for line in lines] == [
        ("12000", "USD cents", "forecast"), ("", "USD cents", "unknown"),
    ]
    assert selected["netCents"] is None


def test_v1_annotations_preserve_work_phase_and_billable_road_from_split_intervals():
    ref = AssignmentRef("synthetic:event")
    boundary_ref = v1.AssignmentRef(event_id=ref.event_id)
    timeline = validation([
        interval("drive", 0, 1200, distance_meters=32_187),
        interval("break", 1200, 900),
        interval("drive", 2100, 1200),
        interval("work", 3300, 1800, ref=boundary_ref),
        interval("work", 5100, 3600, ref=boundary_ref),
        interval("work", 8700, 900, ref=boundary_ref),
    ])
    profile = ProfileSnapshot("synthetic:profile", 1, WorkTerms(hourly_usd=Decimal("60"),
                              eligible={SegmentKind.GAME}), Decimal("30"), Decimal("0.55"), Decimal("0.30"))
    inputs = FrozenFinance(profile, (), (), (), ())
    timing = {
        0: IntervalPricingDetails(leg_id="synthetic:road"), 1: IntervalPricingDetails(leg_id="synthetic:road"),
        2: IntervalPricingDetails(leg_id="synthetic:road"), 3: IntervalPricingDetails(work_phase=SegmentKind.SETUP),
        4: IntervalPricingDetails(work_phase=SegmentKind.GAME), 5: IntervalPricingDetails(work_phase=SegmentKind.TEARDOWN),
    }
    ledger = price_validation(timeline, inputs, timing)
    replay = v1.Validation.model_validate_json(timeline.model_dump_json(by_alias=True))
    assert price_validation(replay, inputs, timing) == ledger
    assert (ledger.work_pay_cents, ledger.travel_pay_cents, ledger.reimbursement_cents) == (6000, 2000, 1100)
    assert ledger.operating_cost_cents == 600
    assert (ledger.billable_seconds, ledger.committed_seconds) == (6000, 8700)
    assert ledger.net_cents == 8500

    unpaid_timing = {**timing, 2: replace(timing[2], time_billable=False)}
    native = assess_finances(segments_from_validation(timeline, unpaid_timing), inputs, timeline.status).ledger
    assert native.unpaid_driving_seconds == 1200
    assert native.travel_pay_cents == 1000 and native.reimbursements_cents == 1100
