"""Meta-evolution FSM state, harness revision, and paired A/B OLS decision schemas (L0)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from src.contracts.schemas.common import BenchmarkId, RunStatus, StrictContractModel, TrackId

MetaDecisionKind = Literal[
    "INSUFFICIENT_TRIALS",
    "ACCEPT_MERGE",
    "REJECT_FLAT",
    "ROLLBACK_REGRESSION",
]


class HarnessRevisionProposal(StrictContractModel):
    """Outer L4 harness revision candidate targeting harnesses/ markdown files."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    file_updates: dict[str, str] = Field(min_length=1)
    rationale: str = Field(min_length=1)


class FsmStateRecord(StrictContractModel):
    """Persisted M18 fsm_state table representation for one track."""

    track_id: TrackId
    status: RunStatus = "IDLE"
    active_harness_commit: str = Field(min_length=1)
    pending_revision_id: int | None = None
    ab_benchmark_id: BenchmarkId | None = None
    base_harness_commit: str | None = None
    cand_harness_commit: str | None = None
    anchor_code_commit: str | None = None
    anchor_frontier: float = 0.0
    consecutive_rollbacks: int = Field(default=0, ge=0)
    cooldown_remaining: int = Field(default=0, ge=0)
    benchmark_axis_cursors: dict[str, int] = Field(default_factory=dict)


class MetaRevisionDecision(StrictContractModel):
    """Zero-intercept OLS A/B adjudication outcome produced by M3 MetaEvolver."""

    revision_id: int = Field(ge=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    decision: MetaDecisionKind
    k_base: float
    k_cand: float
    delta_k: float
    r_valid: float = Field(ge=0.0, le=1.0)
    common_prefix_n: int = Field(ge=0)
    new_status: RunStatus
    new_active_harness_commit: str = Field(min_length=1)
    best_frontier_commit: str | None = None
    consecutive_rollbacks: int = Field(ge=0)
    cooldown_remaining: int = Field(ge=0)


__all__ = [
    "FsmStateRecord",
    "HarnessRevisionProposal",
    "MetaDecisionKind",
    "MetaRevisionDecision",
]
