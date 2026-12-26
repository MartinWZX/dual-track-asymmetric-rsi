"""Hypothesis, failure-slice summary, and patch-result schemas (L0)."""

from __future__ import annotations

import re

from pydantic import Field, field_validator

from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import BenchmarkId, StrictContractModel, TrackId

_USER_PROMPT_FORBIDDEN_RE = re.compile(
    r"(?i)(?:\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"
    r"|_truth\.jsonl|eval_readonly)"
)


class FailureSliceSummary(StrictContractModel):
    """Aggregated error-bucket summary safe for cloud planner egress."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    total_samples: int = Field(ge=0)
    error_buckets: dict[str, int]
    avg_primary_score: float
    notes: str = ""
    user_prompt: str = Field(default="", max_length=2000)

    @field_validator("user_prompt")
    @classmethod
    def _validate_user_prompt(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("NUL byte is forbidden in user_prompt")
        stripped = value.strip()
        if not stripped:
            return ""
        hits = contains_sensitive_data(stripped)
        if hits:
            raise ValueError(f"user_prompt contains sensitive data categories: {hits}")
        if _USER_PROMPT_FORBIDDEN_RE.search(stripped):
            raise ValueError(
                "user_prompt cannot reference raw sample/truth fields or eval_readonly"
            )
        return stripped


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
