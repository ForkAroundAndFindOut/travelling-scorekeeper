"""Adapters supplied by W0 for the owning workstreams."""

from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from .models import (
    Candidate, Eligibility, FixedCommitment, Ledger, Location, Manifest, Plan, Reason,
    Ref, Road, SearchRequest, SnapshotInputs, Validation,
)


State = TypeVar("State")
Anchor = Candidate | FixedCommitment


class CandidateSource(Protocol):
    def capture(self, principal_id: str, request: SearchRequest, explicit_refs: tuple[Ref, ...]) -> SnapshotInputs:
        """Read the complete scoped catalog as of one clock, resolving explicit refs separately."""
        ...


class RoadSource(Protocol):
    def freeze(self, pairs: tuple[tuple[Location, Location], ...], network_version: str) -> tuple[Road, ...]:
        """Return explicit per-direction estimates and any permitted version-matched geometry."""
        ...


@dataclass(frozen=True)
class Transition(Generic[State]):
    successors: tuple[State, ...] = ()
    reasons: tuple[Reason, ...] = ()
    indeterminate: bool = False


class Feasibility(Protocol[State]):
    def evaluate(self, ref: Ref, candidate: Candidate | None, plan: Plan, inputs: SnapshotInputs) -> Eligibility:
        ...

    def initial(self, manifest: Manifest) -> State:
        ...

    def advance(self, state: State, anchor: Anchor, road: Road, manifest: Manifest) -> Transition[State]:
        ...

    def validate(self, anchors: tuple[Anchor, ...], manifest: Manifest) -> Validation:
        ...


class Pricing(Protocol):
    def price(self, validation: Validation, anchors: tuple[Anchor, ...], manifest: Manifest) -> Ledger:
        ...
