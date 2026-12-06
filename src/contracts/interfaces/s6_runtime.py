"""L0 Protocol interfaces for S6 hardware monitor, sandbox, judge adapter, and ledger."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from src.contracts.schemas.common import ApiCostRecord, ReproQuadruple, TrackId
from src.contracts.schemas.config import BenchmarkSpec
from src.contracts.schemas.eval_report import EvalReport, ExperimentRecord, HardwareTelemetry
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
        default_harness_commit: str = "",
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


__all__ = [
    "CostStoreProtocol",
    "HardwareMonitorProtocol",
    "JudgeAdapterProtocol",
    "LedgerProtocol",
    "SandboxRunnerProtocol",
]
