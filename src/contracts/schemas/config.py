"""Global configuration schemas, cross-field validators, and EffectiveRunConfig (L0)."""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, field_validator, model_validator

from src.contracts.exceptions import PricingNotFoundError
from src.contracts.schemas.common import (
    BenchmarkId,
    RuntimeProfile,
    SandboxMode,
    Sha256Hex,
    StrictContractModel,
    TrackId,
)


class TrackSpec(StrictContractModel):
    """Declarative registry entry mapping track directories, modules, and schedule."""

    track_id: TrackId
    track_dir: str = Field(min_length=1)
    runner_module: str = Field(min_length=1)
    harness_dir: str = Field(min_length=1)
    judge_module: str = Field(min_length=1)
    baseline_runner_module: str = Field(min_length=1)
    schedule_path: str = Field(min_length=1)


class SystemConfig(StrictContractModel):
    """Global system configuration loaded from configs/system.yaml."""

    runtime_profile: RuntimeProfile = "ci_mock"
    sandbox_mode: SandboxMode = "subprocess_pgroup"
    workspace_root: str = Field(default="workspace", min_length=1)
    ledger_db_path: str = Field(default="workspace/ledger.sqlite", min_length=1)
    eval_manifest_path: str = Field(
        default="eval_readonly/integrity_manifest.sha256",
        min_length=1,
    )
    eval_manifest_anchor_sha256: Sha256Hex | None = None

    api_timeout_sec: float = Field(default=60.0, gt=0.0)
    max_http_retries: int = Field(default=3, ge=0)
    max_schema_retries: int = Field(default=2, ge=0)
    default_max_output_tokens: int = Field(default=4096, gt=0)
    daily_budget_usd: float = Field(default=10.0, gt=0.0)
    run_budget_usd: float | None = Field(default=2.0, gt=0.0)

    judge_timeout_sec: float = Field(default=30.0, gt=0.0)
    sandbox_train_timeout_sec: float = Field(default=120.0, gt=0.0)
    sandbox_infer_timeout_sec: float = Field(default=60.0, gt=0.0)
    hardware_poll_interval_sec: float = Field(default=0.1, gt=0.0)
    max_predictions_bytes: int = Field(default=20 * 1024 * 1024, gt=0)

    min_trials: int = Field(default=2, ge=2)
    max_consecutive_rollbacks: int = Field(default=3, ge=1)
    cooldown_cycles: int = Field(default=2, ge=1)
    slope_epsilon: float = Field(default=0.005, gt=0.0)
    min_valid_rate_floor: float = Field(default=0.6, gt=0.0, le=1.0)
    eval_seeds: tuple[int, ...] = (42, 1337)
    fixed_val_subset: bool = True
    knowledge_cutoff_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

    tracks: dict[TrackId, TrackSpec]

    @field_validator("knowledge_cutoff_date")
    @classmethod
    def _validate_iso_date(cls, value: str) -> str:
        datetime.date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> SystemConfig:
        for track_key, spec in self.tracks.items():
            if track_key != spec.track_id:
                raise ValueError(
                    f"Track key {track_key!r} does not match TrackSpec.track_id {spec.track_id!r}"
                )
        for required_track in (TrackId.TRACK_A, TrackId.TRACK_B):
            if required_track not in self.tracks:
                raise ValueError(f"SystemConfig.tracks missing required entry {required_track!r}")
        if self.runtime_profile == "live_gpu":
            if self.min_trials < 5:
                raise ValueError("live_gpu profile requires min_trials >= 5")
            if len(self.eval_seeds) < 2 and not self.fixed_val_subset:
                raise ValueError(
                    "live_gpu profile requires len(eval_seeds) >= 2 or fixed_val_subset=True"
                )
        return self


class ModelPricing(StrictContractModel):
    """Per-model token pricing (USD per 1M tokens)."""

    provider: Literal["openai", "anthropic", "mock"]
    input_usd_per_1m_tokens: float = Field(gt=0.0)
    cache_read_usd_per_1m_tokens: float = Field(ge=0.0)
    cache_write_usd_per_1m_tokens: float = Field(ge=0.0)
    output_usd_per_1m_tokens: float = Field(gt=0.0)


class PricingConfig(StrictContractModel):
    """Model pricing registry loaded from configs/pricing.yaml."""

    models: dict[str, ModelPricing]

    def get_model_pricing(self, model: str) -> ModelPricing:
        """Return ModelPricing for model or fail closed with PricingNotFoundError."""
        if model not in self.models:
            raise PricingNotFoundError(f"Model {model!r} is not registered in pricing.yaml")
        return self.models[model]


class AxisSpec(StrictContractModel):
    """Single optimization axis with its exclusive mutable file whitelist."""

    axis_id: str = Field(pattern=r"^[a-z0-9_]+$", min_length=1)
    mutable_files: tuple[str, ...] = Field(min_length=1)
    description: str = ""


class TrackScheduleConfig(StrictContractModel):
    """Alternating axis-freeze schedule for one track."""

    track_id: TrackId
    axes: tuple[AxisSpec, ...] = Field(min_length=1)
    max_cycles_per_axis: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _validate_unique_axes(self) -> TrackScheduleConfig:
        seen: set[str] = set()
        for axis in self.axes:
            if axis.axis_id in seen:
                raise ValueError(f"Duplicate axis_id {axis.axis_id!r} in TrackScheduleConfig")
            seen.add(axis.axis_id)
        return self


class BenchmarkSpec(StrictContractModel):
    """Extrapolation benchmark specification and hard Pareto veto thresholds."""

    benchmark_id: BenchmarkId
    track_id: TrackId
    tier: Literal["ci_mock", "layer_a_lineage", "layer_b_ood"]
    inputs_path: str = Field(min_length=1)
    truth_path: str = Field(min_length=1)
    max_vram_mb: float = Field(gt=0.0)
    min_fps: float = Field(gt=0.0)
    description: str = ""


class ExtrapolationBenchConfig(StrictContractModel):
    """Benchmark registry loaded from configs/extrapolation_bench.yaml."""

    benchmarks: dict[str, BenchmarkSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_benchmark_keys(self) -> ExtrapolationBenchConfig:
        for key, spec in self.benchmarks.items():
            if key != spec.benchmark_id:
                raise ValueError(
                    f"Benchmark key {key!r} does not match benchmark_id {spec.benchmark_id!r}"
                )
        return self


class EffectiveRunConfig(StrictContractModel):
    """Canonical config snapshot for reproducibility hashing (excludes pricing.yaml)."""

    system: SystemConfig
    active_track: TrackId
    track_schedule: TrackScheduleConfig
    extrapolation_bench: ExtrapolationBenchConfig

    @model_validator(mode="after")
    def _validate_track_alignment(self) -> EffectiveRunConfig:
        if self.track_schedule.track_id != self.active_track:
            raise ValueError(
                f"track_schedule.track_id {self.track_schedule.track_id!r} "
                f"does not match active_track {self.active_track!r}"
            )
        if self.active_track not in self.system.tracks:
            raise ValueError(f"active_track {self.active_track!r} missing from system.tracks")
        return self

    def compute_config_sha256(self) -> str:
        """Compute canonical JSON SHA256 excluding pricing.yaml."""
        payload = self.model_dump(mode="json")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_yaml_dict(path: Path) -> dict[str, object]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping at {path}")
    return {str(k): v for k, v in raw.items()}


def load_system_config(path: Path) -> SystemConfig:
    """Load and validate SystemConfig from a YAML file."""
    return SystemConfig.model_validate(_load_yaml_dict(path))


def load_pricing_config(path: Path) -> PricingConfig:
    """Load and validate PricingConfig from a YAML file."""
    return PricingConfig.model_validate(_load_yaml_dict(path))


def load_track_schedule_config(path: Path) -> TrackScheduleConfig:
    """Load and validate TrackScheduleConfig from a YAML file."""
    return TrackScheduleConfig.model_validate(_load_yaml_dict(path))


def load_extrapolation_bench_config(path: Path) -> ExtrapolationBenchConfig:
    """Load and validate ExtrapolationBenchConfig from a YAML file."""
    return ExtrapolationBenchConfig.model_validate(_load_yaml_dict(path))


def load_effective_run_config(configs_dir: Path, active_track: TrackId) -> EffectiveRunConfig:
    """Load system, active track schedule, and benchmark configs into EffectiveRunConfig."""
    system = load_system_config(configs_dir / "system.yaml")
    track_spec = system.tracks[active_track]
    schedule_path = Path(track_spec.schedule_path)
    if not schedule_path.is_absolute():
        candidate = configs_dir.parent / schedule_path
        schedule_path = candidate if candidate.exists() else configs_dir / schedule_path.name
    track_schedule = load_track_schedule_config(schedule_path)
    extrapolation_bench = load_extrapolation_bench_config(configs_dir / "extrapolation_bench.yaml")
    return EffectiveRunConfig(
        system=system,
        active_track=active_track,
        track_schedule=track_schedule,
        extrapolation_bench=extrapolation_bench,
    )


__all__ = [
    "AxisSpec",
    "BenchmarkSpec",
    "EffectiveRunConfig",
    "ExtrapolationBenchConfig",
    "ModelPricing",
    "PricingConfig",
    "SystemConfig",
    "TrackScheduleConfig",
    "TrackSpec",
    "load_effective_run_config",
    "load_extrapolation_bench_config",
    "load_pricing_config",
    "load_system_config",
    "load_track_schedule_config",
]
