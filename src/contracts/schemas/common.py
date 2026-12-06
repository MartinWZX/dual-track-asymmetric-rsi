"""Common value types, enums, and strict Pydantic base models (L0)."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

BENCHMARK_ID_PATTERN: str = r"^[a-z0-9_]+$"
SHA256_HEX_PATTERN: str = r"^[0-9a-f]{64}$"

BenchmarkId = Annotated[str, StringConstraints(pattern=BENCHMARK_ID_PATTERN, min_length=1)]
Sha256Hex = Annotated[str, StringConstraints(pattern=SHA256_HEX_PATTERN)]


class TrackId(StrEnum):
    """Canonical track identifiers for the dual-track architecture."""

    TRACK_A = "track_a"
    TRACK_B = "track_b"


VramScope = Literal["process_nvml", "device_fallback", "cpu_mock_zero"]
RuntimeProfile = Literal["ci_mock", "live_gpu"]
SandboxMode = Literal["subprocess_pgroup", "docker"]
RunStatus = Literal["IDLE", "PENDING_AB_EVAL", "COOLDOWN"]
AbArm = Literal["none", "base", "cand"]


class StrictContractModel(BaseModel):
    """Immutable, extra-forbidding, NaN/Inf-rejecting contract base model."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class ReproQuadruple(StrictContractModel):
    """Reproducibility quadruple binding code, harness, eval manifest, and config hashes."""

    code_commit_hash: str = Field(min_length=1)
    harness_commit_hash: str = Field(min_length=1)
    eval_manifest_sha256: Sha256Hex
    config_sha256: Sha256Hex


class CanonicalTokenUsage(StrictContractModel):
    """Provider-normalized token usage counters."""

    uncached_input_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(ge=0)


class ApiCostRecord(StrictContractModel):
    """Atomic API billing record written to api_cost_ledger."""

    model: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    utc_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    usage: CanonicalTokenUsage
    cost_usd: float = Field(ge=0.0)
    usage_estimated: bool = False
    call_kind: str = Field(default="planner", min_length=1)


__all__ = [
    "AbArm",
    "ApiCostRecord",
    "BENCHMARK_ID_PATTERN",
    "BenchmarkId",
    "CanonicalTokenUsage",
    "ReproQuadruple",
    "RunStatus",
    "RuntimeProfile",
    "SHA256_HEX_PATTERN",
    "SandboxMode",
    "Sha256Hex",
    "StrictContractModel",
    "TrackId",
    "VramScope",
]
