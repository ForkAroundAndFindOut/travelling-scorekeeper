"""Shared W6/W8 pricing entry point and selected-ledger export mapping."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from contracts.v1.models import Ledger as V1Ledger

from .models import Ledger, Segment
from .pricing import price
from .repository import FrozenFinance

ValidationStatus = Literal["feasible", "infeasible", "indeterminate"]


@dataclass(frozen=True)
class PricedAssessment:
    validation_status: ValidationStatus
    ledger: Ledger


def assess_finances(timeline: Iterable[Segment], inputs: FrozenFinance,
                    validation_status: ValidationStatus) -> PricedAssessment:
    return PricedAssessment(validation_status, price(timeline, inputs.profile, inputs.assignment_states, inputs.expenses))


def export_finances(ledger: V1Ledger) -> dict:
    """Give private CSV/HTML serializers the selected immutable ledger's wire values."""
    return ledger.model_dump(mode="json", by_alias=True)
