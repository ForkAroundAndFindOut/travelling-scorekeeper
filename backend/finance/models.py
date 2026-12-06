"""Immutable inputs and outputs for the pricing port."""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum


class Token(str, Enum):
    pass


class AssignmentStatus(Token):
    UNASSESSED = "unassessed"
    AVAILABLE = "available"
    REQUESTED = "requested"
    CONFIRMED = "confirmed"
    UNAVAILABLE = "unavailable"
    COMPLETED = "completed"


class SegmentKind(Token):
    SETUP = "setup"
    GAME = "game"
    TEARDOWN = "teardown"
    OVERRUN = "overrun"
    DRIVE = "drive"
    TRANSIT = "transit"
    BUFFER = "buffer"
    BREAK = "break"
    WAIT = "wait"
    REST = "rest"


WORK = frozenset({SegmentKind.SETUP, SegmentKind.GAME, SegmentKind.TEARDOWN, SegmentKind.OVERRUN})
TRAVEL = frozenset({SegmentKind.DRIVE, SegmentKind.TRANSIT, SegmentKind.BUFFER, SegmentKind.BREAK,
                    SegmentKind.WAIT, SegmentKind.REST})


class CostBasis(Token):
    FORECAST = "forecast"
    ACTUAL = "actual"


class ExpenseKind(Token):
    PARKING = "parking"
    TOLL = "toll"
    FARE = "fare"
    VEHICLE = "vehicle_operating"
    CUSTOM = "custom"


class LineKind(Token):
    WORK_PAY = "work_pay"
    TRAVEL_PAY = "travel_pay"
    MILEAGE_REIMBURSEMENT = "mileage_reimbursement"
    PARKING_REIMBURSEMENT = "parking_reimbursement"
    TOLL_REIMBURSEMENT = "toll_reimbursement"
    EXPENSE_REIMBURSEMENT = "expense_reimbursement"
    PER_DIEM = "per_diem"
    VEHICLE = "vehicle_operating"
    PARKING = "parking"
    TOLL = "toll"
    FARE = "fare"
    CUSTOM = "custom"


class PricingStatus(Token):
    KNOWN = "known"
    ESTIMATED = "estimated"
    INCOMPLETE = "incomplete"


def identity(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Identity must be a nonempty string")


def whole(value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError("Expected a nonnegative integer")


def rate(value: Decimal | None) -> None:
    if value is not None and (not isinstance(value, Decimal) or not value.is_finite() or value < 0):
        raise ValueError("Expected a finite nonnegative decimal rate in USD")


@dataclass(frozen=True)
class AssignmentRef:
    event_id: str
    session_id: str | None = None

    def __post_init__(self) -> None:
        identity(self.event_id)
        if self.session_id is not None:
            identity(self.session_id)


@dataclass(frozen=True)
class WorkTerms:
    hourly_usd: Decimal | None = None
    fixed_fee_cents: int | None = None
    minimum_billable_seconds: int = 0
    eligible: frozenset[SegmentKind] = frozenset({SegmentKind.SETUP, SegmentKind.GAME, SegmentKind.TEARDOWN})

    def __post_init__(self) -> None:
        rate(self.hourly_usd)
        whole(self.minimum_billable_seconds)
        object.__setattr__(self, "eligible", frozenset(SegmentKind(kind) for kind in self.eligible))
        if not self.eligible <= WORK:
            raise ValueError("Work eligibility must name work segments")
        if self.fixed_fee_cents is not None:
            whole(self.fixed_fee_cents)
            if self.hourly_usd is not None or self.minimum_billable_seconds:
                raise ValueError("A fixed fee cannot be combined with an hourly rate or minimum")


@dataclass(frozen=True)
class ProfileSnapshot:
    profile_id: str
    version: int
    work: WorkTerms = field(default_factory=WorkTerms)
    travel_hourly_usd: Decimal = Decimal("0")
    mileage_usd_per_mile: Decimal = Decimal("0")
    vehicle_usd_per_mile: Decimal = Decimal("0")
    per_diem_cents: int = 0
    paid_travel: frozenset[SegmentKind] = frozenset({SegmentKind.DRIVE})
    extra_committed: frozenset[SegmentKind] = frozenset()
    flag_missing_work_pay: bool = True

    def __post_init__(self) -> None:
        identity(self.profile_id)
        whole(self.version)
        if self.version == 0:
            raise ValueError("Profile version starts at one")
        for value in (self.travel_hourly_usd, self.mileage_usd_per_mile, self.vehicle_usd_per_mile):
            if value is None:
                raise ValueError("Travel and vehicle rates must be specified")
            rate(value)
        whole(self.per_diem_cents)
        object.__setattr__(self, "paid_travel", frozenset(SegmentKind(kind) for kind in self.paid_travel))
        object.__setattr__(self, "extra_committed", frozenset(SegmentKind(kind) for kind in self.extra_committed))
        if not self.paid_travel <= TRAVEL or not self.extra_committed <= TRAVEL:
            raise ValueError("Travel and committed time must name travel or reserved segments")


@dataclass(frozen=True)
class Segment:
    """A duration from W5. Use one meter observation per physical leg."""

    kind: SegmentKind
    seconds: int
    assignment_ref: AssignmentRef | None = None
    leg_id: str | None = None
    distance_meters: int | None = None
    time_billable: bool | None = None
    mileage_billable: bool = True
    per_diem_day: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", SegmentKind(self.kind))
        whole(self.seconds)
        if self.kind in WORK and self.assignment_ref is None:
            raise ValueError("Work segments require an assignment reference")
        if self.kind in TRAVEL and self.kind not in {SegmentKind.WAIT, SegmentKind.REST} and self.leg_id is None:
            raise ValueError("Travel segments require a stable leg ID")
        if self.leg_id is not None:
            identity(self.leg_id)
        if self.distance_meters is not None:
            whole(self.distance_meters)
            if self.kind != SegmentKind.DRIVE:
                raise ValueError("Road distance belongs to a baseline driving segment")
        if self.per_diem_day is not None:
            identity(self.per_diem_day)


@dataclass(frozen=True)
class AssignmentState:
    assignment_ref: AssignmentRef
    status: AssignmentStatus = AssignmentStatus.UNASSESSED
    work_override: WorkTerms | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", AssignmentStatus(self.status))


@dataclass(frozen=True)
class Expense:
    expense_id: str
    kind: ExpenseKind
    basis: CostBasis
    amount_cents: int | None
    assignment_ref: AssignmentRef | None = None
    reimbursed: bool = False
    reason: str | None = None
    label: str | None = None
    leg_id: str | None = None

    def __post_init__(self) -> None:
        identity(self.expense_id)
        object.__setattr__(self, "kind", ExpenseKind(self.kind))
        object.__setattr__(self, "basis", CostBasis(self.basis))
        if self.leg_id is not None:
            identity(self.leg_id)
        if self.amount_cents is None:
            identity(self.reason)
        else:
            whole(self.amount_cents)


@dataclass(frozen=True)
class LedgerLine:
    line_id: str
    kind: LineKind
    amount_cents: int | None
    basis: CostBasis
    assignment_ref: AssignmentRef | None = None
    leg_id: str | None = None
    expense_id: str | None = None
    units: int | None = None
    unit: str | None = None
    rate_usd: Decimal | None = None
    rate_unit: str | None = None
    work_status: AssignmentStatus | None = None
    projected: bool = False
    reason: str | None = None
    label: str | None = None


@dataclass(frozen=True)
class MissingLine:
    line_id: str
    expense_kind: ExpenseKind
    reason: str
    assignment_ref: AssignmentRef | None = None
    expense_id: str | None = None
    leg_id: str | None = None


@dataclass(frozen=True)
class Ledger:
    finance_version: str
    profile_id: str
    profile_version: int
    pricing_status: PricingStatus
    lines: tuple[LedgerLine, ...]
    missing_lines: tuple[MissingLine, ...]
    assumptions: tuple[str, ...]
    work_pay_cents: int
    travel_pay_cents: int
    reimbursements_cents: int
    per_diem_cents: int
    gross_cents: int
    operating_costs_cents: int
    expenses_cents: int
    costs_cents: int
    net_cents: int | None
    billable_seconds: int
    committed_seconds: int
    driving_seconds: int
    unpaid_driving_seconds: int
    reserved_travel_seconds: int
    distance_meters: int | None
    net_per_committed_hour_cents: int | None

    @property
    def comparable(self) -> bool:
        return self.net_cents is not None
