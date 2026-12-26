"""L0 Protocol interfaces for S3 orchestrator, patch engine, and island ratchet."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from src.contracts.schemas.common import AbArm, TrackId
from src.contracts.schemas.eval_report import EvalReport
from src.contracts.schemas.hypothesis import FileEditProposal, PatchApplyResult


@runtime_checkable
class PatchEngineProtocol(Protocol):
    """Protocol for M9 AST-whitelisted and EVOLVE-BLOCK bounded patch engine."""

    def apply_patch(
        self,
        island_root: Path,
        edit: FileEditProposal,
        allowed_files: Sequence[str],
    ) -> PatchApplyResult: ...


@runtime_checkable
class IslandRatchetProtocol(Protocol):
    """Protocol for M10 conflict-free per-benchmark track_repo island ratchet."""

    def init_or_open(self, track_id: TrackId, benchmark_ids: Sequence[str]) -> str: ...

    def get_frontier_commit(self, track_id: TrackId, benchmark_id: str) -> str: ...

    def advance_frontier(
        self,
        track_id: TrackId,
        benchmark_id: str,
        commit_hash: str,
    ) -> None: ...

    def prepare_island(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_id: str,
        target_commit: str,
    ) -> Path: ...

    def prepare_ab_worktrees(
        self,
        track_id: TrackId,
        rev_id: int,
        anchor_commit: str,
    ) -> tuple[Path, Path]: ...

    def cleanup_ab_worktrees(self, track_id: TrackId, rev_id: int) -> None: ...

    def reconcile_islands(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_targets: dict[str, str],
    ) -> None: ...


@runtime_checkable
class SchedulerProtocol(Protocol):
    """Protocol for M8 explicit FSM axis scheduler and crash self-healer."""

    def reconcile_on_startup(self, track_id: TrackId, benchmark_id: str) -> None: ...

    def run_cycle(
        self,
        track_id: TrackId,
        benchmark_id: str,
        *,
        island_id: str = "island-0",
        ab_arm: AbArm = "none",
        meta_revision_id: int | None = None,
        user_prompt: str = "",
    ) -> EvalReport: ...


__all__ = [
    "IslandRatchetProtocol",
    "PatchEngineProtocol",
    "SchedulerProtocol",
]
