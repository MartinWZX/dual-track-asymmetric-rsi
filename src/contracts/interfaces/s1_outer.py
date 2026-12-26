"""L0 Protocol interfaces for S1 outer brain subsystem."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol, runtime_checkable

from src.contracts.schemas.common import TrackId
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import EvolutionHypothesis, FailureSliceSummary
from src.contracts.schemas.meta_review import HarnessRevisionProposal, MetaRevisionDecision


@runtime_checkable
class ProviderProtocol(Protocol):
    """Protocol for M1 completion providers (HTTP API, local CLI, or mock)."""

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int | None = None,
        call_kind: str = "planner",
        json_schema: Mapping[str, object] | None = None,
    ) -> dict[str, object]: ...


@runtime_checkable
class ApiRouterProtocol(Protocol):
    """Protocol for M1 budget-enforcing, redacting cloud/mock REST router."""

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int | None = None,
        call_kind: str = "planner",
        json_schema: Mapping[str, object] | None = None,
    ) -> dict[str, object]: ...

    def get_run_spent_usd(self) -> float: ...


@runtime_checkable
class HarnessRegistryProtocol(Protocol):
    """Protocol for M2 per-track harness sub-Git mirror management."""

    def init_or_open(self, track_id: TrackId) -> str: ...

    def commit_candidate_revision(
        self,
        track_id: TrackId,
        rev_id: int,
        proposal: HarnessRevisionProposal,
    ) -> str: ...

    def load_harness(self, track_id: TrackId, ref: str) -> dict[str, str]: ...

    def sync_active_and_cleanup(
        self,
        track_id: TrackId,
        active_commit: str,
        rev_id: int,
    ) -> None: ...

    def reconcile_active_ref(self, track_id: TrackId, active_commit: str) -> None: ...


@runtime_checkable
class PlannerProtocol(Protocol):
    """Protocol for M4 cloud-egress-filtered single-file hypothesis planner."""

    def propose_edit(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        axis_id: str,
        parent_commit: str,
        allowed_files: Sequence[str],
        file_contents: Mapping[str, str],
        slice_summary: FailureSliceSummary,
        retrieved_triplets: Sequence[EvolutionDiffTriplet],
        harness_files: Mapping[str, str],
    ) -> EvolutionHypothesis: ...


@runtime_checkable
class MetaEvolverProtocol(Protocol):
    """Protocol for M3 paired A/B zero-intercept OLS meta-evolver."""

    def propose_revision(
        self,
        track_id: TrackId,
        benchmark_id: str,
        proposal: HarnessRevisionProposal,
    ) -> int: ...

    def evaluate_pending_revision(
        self,
        track_id: TrackId,
        benchmark_id: str,
    ) -> MetaRevisionDecision: ...


__all__ = [
    "ApiRouterProtocol",
    "HarnessRegistryProtocol",
    "MetaEvolverProtocol",
    "PlannerProtocol",
    "ProviderProtocol",
]
