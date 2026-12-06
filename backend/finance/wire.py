"""Lane wire adapter. Rate strings preserve decimal precision at JSON boundaries."""

from dataclasses import fields, is_dataclass
from decimal import Decimal
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool
from pydantic.alias_generators import to_camel

from .models import (
    AssignmentRef, AssignmentState, AssignmentStatus, CostBasis, Expense, ExpenseKind,
    ProfileSnapshot, SegmentKind, WorkTerms,
)

NonnegativeInt = Annotated[int, Field(strict=True, ge=0, le=9_007_199_254_740_991)]
Identifier = Annotated[str, Field(min_length=1, max_length=256, pattern=r"\S")]
RateString = Annotated[str, Field(pattern=r"^[0-9]{1,9}(\.[0-9]{1,12})?$")]


def to_wire(value):
    """Return JSON-ready field values without floats or unordered collections."""
    if is_dataclass(value):
        return {to_camel(field.name): to_wire(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (tuple, list)):
        return [to_wire(item) for item in value]
    if isinstance(value, frozenset):
        return sorted(to_wire(item) for item in value)
    return value


class WireInput(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid")


class AssignmentRefInput(WireInput):
    event_id: Identifier
    session_id: Identifier | None = None

    def to_domain(self) -> AssignmentRef:
        return AssignmentRef(self.event_id, self.session_id)


class WorkTermsInput(WireInput):
    hourly_usd: RateString | None = None
    fixed_fee_cents: NonnegativeInt | None = None
    minimum_billable_seconds: NonnegativeInt = 0
    eligible: frozenset[SegmentKind] = WorkTerms().eligible

    def to_domain(self) -> WorkTerms:
        return WorkTerms(
            hourly_usd=Decimal(self.hourly_usd) if self.hourly_usd is not None else None,
            fixed_fee_cents=self.fixed_fee_cents,
            minimum_billable_seconds=self.minimum_billable_seconds,
            eligible=self.eligible,
        )


class ProfileTermsInput(WireInput):
    work: WorkTermsInput = Field(default_factory=WorkTermsInput)
    travel_hourly_usd: RateString = "0"
    mileage_usd_per_mile: RateString = "0"
    vehicle_usd_per_mile: RateString = "0"
    per_diem_cents: NonnegativeInt = 0
    paid_travel: frozenset[SegmentKind] = frozenset({SegmentKind.DRIVE})
    extra_committed: frozenset[SegmentKind] = frozenset()
    flag_missing_work_pay: StrictBool = True

    def to_domain(self, profile_id: str, version: int) -> ProfileSnapshot:
        return ProfileSnapshot(
            profile_id=profile_id, version=version, work=self.work.to_domain(),
            travel_hourly_usd=Decimal(self.travel_hourly_usd), mileage_usd_per_mile=Decimal(self.mileage_usd_per_mile),
            vehicle_usd_per_mile=Decimal(self.vehicle_usd_per_mile), per_diem_cents=self.per_diem_cents,
            paid_travel=self.paid_travel, extra_committed=self.extra_committed,
            flag_missing_work_pay=self.flag_missing_work_pay,
        )


class AssignmentTermsInput(WireInput):
    status: AssignmentStatus = AssignmentStatus.UNASSESSED
    work_override: WorkTermsInput | None = None

    def to_domain(self, ref: AssignmentRef) -> AssignmentState:
        return AssignmentState(ref, self.status, self.work_override.to_domain() if self.work_override else None)


class ExpenseTermsInput(WireInput):
    kind: ExpenseKind
    amount_cents: NonnegativeInt | None
    assignment_ref: AssignmentRefInput | None = None
    reimbursed: StrictBool = False
    reason: Annotated[str, Field(min_length=1, max_length=128, pattern=r"\S")] | None = None
    label: Annotated[str, Field(max_length=256)] | None = None
    leg_id: Identifier | None = None

    def to_domain(self, expense_id: str, basis: CostBasis) -> Expense:
        return Expense(
            expense_id=expense_id, basis=basis, kind=self.kind, amount_cents=self.amount_cents,
            assignment_ref=self.assignment_ref.to_domain() if self.assignment_ref else None,
            reimbursed=self.reimbursed, reason=self.reason, label=self.label, leg_id=self.leg_id,
        )


class FrozenProfileInput(ProfileTermsInput):
    profile_id: Identifier
    version: NonnegativeInt


class FrozenAssignmentInput(AssignmentTermsInput):
    assignment_ref: AssignmentRefInput


class FrozenExpenseInput(ExpenseTermsInput):
    expense_id: Identifier
    basis: CostBasis


class FrozenFinanceInput(WireInput):
    profile: FrozenProfileInput
    assignment_states: tuple[FrozenAssignmentInput, ...]
    expenses: tuple[FrozenExpenseInput, ...]
    assignment_revisions: tuple[tuple[AssignmentRefInput, NonnegativeInt], ...]
    expense_revisions: tuple[tuple[Identifier, NonnegativeInt], ...]
    finance_version: Identifier
