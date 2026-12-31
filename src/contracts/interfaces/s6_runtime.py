"""L0 Protocol interfaces for S6 hardware monitor, sandbox, judge adapter, and ledger."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from src.contracts.schemas.api import (
    ApiCostLedgerEntry,
    BaselineRecord,
    ExperimentDetailRecord,
    MetaRevisionRecord,
    ParetoFrontierGroup,
)
from src.contracts.schemas.common import AbArm, ApiCostRecord, ReproQuadruple, TrackId
from src.contracts.schemas.config import BenchmarkSpec
from src.contracts.schemas.eval_report import EvalReport, ExperimentRecord, HardwareTelemetry
from src.contracts.schemas.external_repo import (
    ExternalRepoMountSpec,
    ExternalTrainingMetrics,
    GenerationComparisonResult,
)
from src.contracts.schemas.meta_review import FsmStateRecord, MetaRevisionDecision


@runtime_checkable
class CostStoreProtocol(Protocol):
    """Protocol for atomic SQLite API cost accounting (used by M1 and M18)."""

    def get_daily_cost(self, utc_date: str) -> float: ...

    def record_api_cost(self, record: ApiCostRecord) -> None: ...


@runtime_checkable
class HardwareMonitorProtocol(Protocol):
    """Protocol for M16 cross-platform isolated subprocess & VRAM measurement."""

    def measure_subprocess(
        self,
        cmd: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        timeout_sec: float,
        poll_interval_sec: float,
        sample_count: int,
        use_nvml: bool,
        log_path: Path | None = None,
    ) -> HardwareTelemetry: ...


@runtime_checkable
class SandboxRunnerProtocol(Protocol):
    """Protocol for M16 manifest verification SSOT and two-phase isolated sandbox."""

    def verify_eval_manifest(
        self,
        repo_root: Path,
        manifest_path: Path,
        anchor_sha256: str | None,
    ) -> str: ...

    def run_two_phase(
        self,
        *,
        runner_module: str,
        workspace_worktree: Path,
        run_dir: Path,
        inputs_path: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> tuple[HardwareTelemetry, Path]: ...


@runtime_checkable
class JudgeAdapterProtocol(Protocol):
    """Protocol for M17 pure-stdlib judge invocation and Pareto hard-veto evaluation."""

    def evaluate(
        self,
        *,
        benchmark: BenchmarkSpec,
        predictions_path: Path,
        telemetry: HardwareTelemetry,
        repro: ReproQuadruple,
        island_id: str,
        judge_module: str,
    ) -> EvalReport: ...


@runtime_checkable
class LedgerProtocol(CostStoreProtocol, Protocol):
    """Protocol for M18 5-table SQLite WAL SSOT ledger."""

    def record_experiment(
        self,
        report: EvalReport,
        *,
        axis_id: str,
        created_utc: str | None = None,
    ) -> int: ...

    def record_baseline(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        baseline_name: str,
        report: EvalReport,
    ) -> int: ...

    def get_fsm_state(
        self,
        track_id: TrackId,
        *,
        default_harness_commit: str = "bootstrap",
    ) -> FsmStateRecord: ...

    def upsert_fsm_state(self, state: FsmStateRecord) -> None: ...

    def get_ab_arm_experiments(
        self,
        track_id: TrackId,
        benchmark_id: str,
        meta_revision_id: int,
    ) -> tuple[list[ExperimentRecord], list[ExperimentRecord]]: ...

    def get_latest_island_commit(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_id: str,
    ) -> str | None: ...

    def get_anchor_frontier_score(self, track_id: TrackId, benchmark_id: str) -> float: ...

    def get_best_valid_ab_candidate(
        self,
        track_id: TrackId,
        benchmark_id: str,
        meta_revision_id: int,
    ) -> ExperimentRecord | None: ...

    def commit_meta_decision(
        self,
        decision: MetaRevisionDecision,
        new_state: FsmStateRecord,
    ) -> None: ...

    def prune_non_frontier_artifacts(
        self,
        workspace_root: Path,
        protected_paths: Sequence[Path],
    ) -> list[Path]: ...


@runtime_checkable
class LedgerQueryProtocol(Protocol):
    """Standalone pure read-only paginated query protocol over M18 SQLite ledger (R-API-6)."""

    def query_experiments(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
        valid_only: bool = False,
        ab_arm: AbArm | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ExperimentRecord], int]: ...

    def get_experiment(self, experiment_id: int) -> ExperimentDetailRecord | None: ...

    def query_baselines(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[BaselineRecord], int]: ...

    def query_meta_revisions(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MetaRevisionRecord], int]: ...

    def query_costs(
        self,
        *,
        utc_date: str | None = None,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ApiCostLedgerEntry], int, float]: ...

    def get_pareto_frontier(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
    ) -> list[ParetoFrontierGroup]: ...

    def list_fsm_states(self) -> dict[TrackId, FsmStateRecord]: ...


@runtime_checkable
class ExternalRepoAdapterProtocol(Protocol):
    """Protocol for mounting and iteratively training external GitHub repositories."""

    def validate_mount(
        self,
        spec: ExternalRepoMountSpec,
        repo_root: Path,
    ) -> tuple[bool, bool, tuple[str, ...]]: ...

    def init_or_mirror_repo(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        repo_root: Path,
    ) -> str: ...

    def prepare_generation_worktree(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        generation: int,
        base_commit: str,
    ) -> Path: ...

    def run_training_entrypoint(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        run_dir: Path,
        *,
        mock: bool = False,
    ) -> tuple[HardwareTelemetry, ExternalTrainingMetrics]: ...

    def compare_and_ratchet(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        *,
        generation: int,
        axis_id: str,
        candidate_commit: str,
        candidate_metrics: ExternalTrainingMetrics,
        baseline_metrics: ExternalTrainingMetrics,
        valid: bool,
        failure_summary: str = "",
        recovered_from_error: bool = False,
        smoke_passed: bool | None = None,
        oom_backoff_attempts: int = 0,
        seed_scores: tuple[float, ...] = (),
    ) -> GenerationComparisonResult: ...


__all__ = [
    "CostStoreProtocol",
    "ExternalRepoAdapterProtocol",
    "HardwareMonitorProtocol",
    "JudgeAdapterProtocol",
    "LedgerProtocol",
    "LedgerQueryProtocol",
    "SandboxRunnerProtocol",
]
