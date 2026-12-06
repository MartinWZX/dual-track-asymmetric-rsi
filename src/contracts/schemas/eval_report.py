"""Evaluation telemetry, judge output, Pareto ranking, and ledger record schemas (L0)."""

from __future__ import annotations

from pydantic import Field

from src.contracts.schemas.common import (
    AbArm,
    BenchmarkId,
    ReproQuadruple,
    Sha256Hex,
    StrictContractModel,
    TrackId,
    VramScope,
)


class HardwareTelemetry(StrictContractModel):
    """Host-measured resource and wall-clock telemetry from M16."""

    peak_vram_mb: float = Field(ge=0.0)
    vram_scope: VramScope
    elapsed_sec: float = Field(gt=0.0)
    effective_fps: float = Field(ge=0.0)
    exit_code: int
    timed_out: bool = False
    oom: bool = False
    sample_count: int = Field(ge=0)


class JudgeOutput(StrictContractModel):
    """Pure-stdlib judge JSON output parsed by M17 JudgeAdapter."""

    primary_score: float
    sample_count: int = Field(ge=0)
    error_buckets: dict[str, int]
    applied_constraints_sha256: Sha256Hex
    sample_ids: tuple[str, ...]
    details: dict[str, float] = Field(default_factory=dict)


class EvalReport(StrictContractModel):
    """Combined M16 telemetry + M17 judge evaluation report with Pareto veto status."""

    experiment_id: int | None = None
    track_id: TrackId
    benchmark_id: BenchmarkId
    island_id: str = Field(min_length=1)
    primary_score: float
    effective_fps: float = Field(ge=0.0)
    peak_vram_mb: float = Field(ge=0.0)
    vram_scope: VramScope
    valid: bool
    veto_reasons: tuple[str, ...] = ()
    error_buckets: dict[str, int] = Field(default_factory=dict)
    applied_constraints_sha256: Sha256Hex
    repro: ReproQuadruple
    ab_arm: AbArm = "none"
    meta_revision_id: int | None = None


class ExperimentRecord(StrictContractModel):
    """Persisted row representation from M18 experiments table."""

    experiment_id: int = Field(ge=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    island_id: str = Field(min_length=1)
    axis_id: str = Field(min_length=1)
    code_commit_hash: str = Field(min_length=1)
    harness_commit_hash: str = Field(min_length=1)
    eval_manifest_sha256: Sha256Hex
    config_sha256: Sha256Hex
    primary_score: float
    effective_fps: float = Field(ge=0.0)
    peak_vram_mb: float = Field(ge=0.0)
    vram_scope: VramScope
    valid: bool
    ab_arm: AbArm = "none"
    meta_revision_id: int | None = None
    created_utc: str = Field(min_length=1)


def frontier_rank_key(
    report: EvalReport,
    experiment_id: int,
) -> tuple[float, float, float, int]:
    """Total order key for Pareto frontier ranking: score desc, fps desc, vram asc, id asc."""
    return (report.primary_score, report.effective_fps, -report.peak_vram_mb, -experiment_id)


def is_better_frontier_candidate(
    cand_report: EvalReport,
    cand_experiment_id: int,
    inc_report: EvalReport,
    inc_experiment_id: int,
) -> bool:
    """Return True iff valid candidate strictly beats incumbent under frontier_rank_key."""
    if not cand_report.valid:
        return False
    if not inc_report.valid:
        return True
    return frontier_rank_key(cand_report, cand_experiment_id) > frontier_rank_key(
        inc_report, inc_experiment_id
    )


__all__ = [
    "EvalReport",
    "ExperimentRecord",
    "HardwareTelemetry",
    "JudgeOutput",
    "frontier_rank_key",
    "is_better_frontier_candidate",
]
