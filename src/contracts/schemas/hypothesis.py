"""Hypothesis, failure-slice summary, and patch-result schemas (L0)."""

from __future__ import annotations

from pydantic import Field

from src.contracts.schemas.common import BenchmarkId, StrictContractModel, TrackId


class FailureSliceSummary(StrictContractModel):
    """Aggregated error-bucket summary safe for cloud planner egress."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    total_samples: int = Field(ge=0)
    error_buckets: dict[str, int]
    avg_primary_score: float
    notes: str = ""


class FileEditProposal(StrictContractModel):
    """Single-file EVOLVE-BLOCK edit proposal produced by M4 planner."""

    target_file: str = Field(min_length=1)
    evolve_block_content: str
    rationale: str = Field(min_length=1)


class EvolutionHypothesis(StrictContractModel):
    """Structured single-axis hypothesis emitted by M4 and consumed by M8/M9."""

    hypothesis_id: str = Field(min_length=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    axis_id: str = Field(min_length=1)
    parent_commit: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    expected_primary_delta: float
    expected_fps_delta: float = 0.0
    expected_vram_delta_mb: float = 0.0
    edit: FileEditProposal
    cited_triplet_ids: tuple[str, ...] = ()


class PatchApplyResult(StrictContractModel):
    """Result of M9 AST/boundary validation and island worktree patch commit."""

    applied: bool
    target_file: str = Field(min_length=1)
    new_commit_hash: str | None = None
    error_message: str | None = None


__all__ = [
    "EvolutionHypothesis",
    "FailureSliceSummary",
    "FileEditProposal",
    "PatchApplyResult",
]
