"""L0 Protocol interface for S5 Track B (Vision) two-phase runner contract."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from src.contracts.schemas.common import TrackId


@runtime_checkable
class TrackBRunnerProtocol(Protocol):
    """Protocol describing the Two-Phase Runner CLI contract for Track B Vision."""

    @property
    def track_id(self) -> TrackId: ...

    def build_train_command(
        self,
        *,
        expected_root: Path,
        artifact_out: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> list[str]: ...

    def build_infer_command(
        self,
        *,
        expected_root: Path,
        artifact_in: Path,
        inputs_path: Path,
        output_path: Path,
        mock: bool = False,
    ) -> list[str]: ...


__all__ = ["TrackBRunnerProtocol"]
