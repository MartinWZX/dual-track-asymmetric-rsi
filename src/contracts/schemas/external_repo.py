"""L0 schemas for mounting external GitHub training repositories into Part 2 loops."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import yaml
from pydantic import Field, field_validator, model_validator

from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import StrictContractModel, TrackId
from src.contracts.schemas.config import AxisSpec

_FORBIDDEN_VISION_AXIS_TOKENS: tuple[str, ...] = ("prompt", "harness")
_ALLOWED_CACHE_ENV_KEYS: frozenset[str] = frozenset(
    {
        "HF_HOME",
        "HF_HUB_CACHE",
        "TORCH_HOME",
        "PADDLE_HOME",
        "YOLO_CONFIG_DIR",
        "ULTRALYTICS_CONFIG_DIR",
        "XDG_CACHE_HOME",
        "MPLCONFIGDIR",
    }
)


def _reject_nul(value: str, field_name: str) -> str:
    if "\x00" in value:
        raise ValueError(f"NUL byte is forbidden in {field_name}")
    return value


def _validate_relative_path(raw_path: str, field_name: str) -> str:
    _reject_nul(raw_path, field_name)
    normalized = raw_path.strip()
    if not normalized:
        raise ValueError(f"{field_name} must be non-empty")
    if "\\" in normalized:
        raise ValueError(f"Backslashes are forbidden in {field_name}: {raw_path!r}")
    posix = PurePosixPath(normalized)
    if posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"{field_name} must be a safe relative path: {raw_path!r}")
    if "eval_readonly" in posix.parts:
        raise ValueError(f"{field_name} cannot reference eval_readonly: {raw_path!r}")
    return posix.as_posix()


class ExternalMetricsMapping(StrictContractModel):
    """Maps JSON keys emitted by an external training repo into standardized metrics."""

    primary_score_key: str = Field(default="primary_score", min_length=1)
    train_loss_key: str = Field(default="train_loss", min_length=1)
    val_loss_key: str = Field(default="val_loss", min_length=1)
    effective_fps_key: str | None = "effective_fps"
    peak_vram_mb_key: str | None = "peak_vram_mb"
    error_buckets_key: str = Field(default="error_buckets", min_length=1)
    aux_metric_keys: tuple[str, ...] = ()
    higher_is_better: bool = True


class ExternalRepoMountSpec(StrictContractModel):
    """Declarative mount specification for an external GitHub training repository."""

    repo_id: str = Field(pattern=r"^[a-z0-9_-]+$", min_length=1)
    track_id: TrackId
    display_name: str = Field(min_length=1)
    model_family: str = Field(default="custom", min_length=1)
    github_url: str | None = None
    local_path: str = Field(min_length=1)
    git_ref: str = Field(default="main", min_length=1)
    license_spdx: str = Field(default="Apache-2.0", min_length=1)
    train_entrypoint: tuple[str, ...] = Field(min_length=1)
    eval_entrypoint: tuple[str, ...] | None = None
    metrics_output_path: str = Field(default="metrics.json", min_length=1)
    metrics_mapping: ExternalMetricsMapping = Field(default_factory=ExternalMetricsMapping)
    mutable_axes: tuple[AxisSpec, ...] = Field(min_length=1)
    training_modes: tuple[str, ...] = ("full_ft", "peft_lora")
    learning_paradigms: tuple[str, ...] = ("supervised",)
    train_timeout_sec: float | None = Field(default=None, gt=0.0, le=3600.0)
    shared_cache_subdirs: dict[str, str] = Field(default_factory=dict)
    constraints_hint: str = Field(default="", max_length=1000)
    enabled: bool = False

    @field_validator("github_url")
    @classmethod
    def _validate_github_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        _reject_nul(stripped, "github_url")
        parts = urlsplit(stripped)
        if parts.scheme != "https" or not parts.netloc:
            raise ValueError(f"github_url must use https:// with a valid host: {value!r}")
        if parts.username or parts.password:
            raise ValueError("github_url must not contain embedded credentials")
        if parts.query or parts.fragment:
            raise ValueError("github_url must not contain query or fragment components")
        return stripped

    @field_validator("local_path")
    @classmethod
    def _validate_local_path(cls, value: str) -> str:
        _reject_nul(value, "local_path")
        stripped = value.strip()
        if not stripped:
            raise ValueError("local_path must be non-empty")
        posix_parts = PurePosixPath(stripped.replace("\\", "/")).parts
        if "eval_readonly" in posix_parts:
            raise ValueError(f"local_path cannot reference eval_readonly: {value!r}")
        return stripped

    @field_validator("git_ref")
    @classmethod
    def _validate_git_ref(cls, value: str) -> str:
        _reject_nul(value, "git_ref")
        stripped = value.strip()
        if not stripped or stripped.startswith("-") or ".." in stripped:
            raise ValueError(f"Unsafe git_ref: {value!r}")
        return stripped

    @field_validator("train_entrypoint")
    @classmethod
    def _validate_train_entrypoint(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned: list[str] = []
        for token in value:
            _reject_nul(token, "train_entrypoint")
            if not token.strip():
                raise ValueError("train_entrypoint tokens must be non-empty")
            cleaned.append(token)
        return tuple(cleaned)

    @field_validator("eval_entrypoint")
    @classmethod
    def _validate_eval_entrypoint(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if value is None:
            return None
        if not value:
            return None
        cleaned: list[str] = []
        for token in value:
            _reject_nul(token, "eval_entrypoint")
            if not token.strip():
                raise ValueError("eval_entrypoint tokens must be non-empty")
            cleaned.append(token)
        return tuple(cleaned)

    @field_validator("metrics_output_path")
    @classmethod
    def _validate_metrics_output_path(cls, value: str) -> str:
        return _validate_relative_path(value, "metrics_output_path")

    @field_validator("shared_cache_subdirs")
    @classmethod
    def _validate_shared_cache_subdirs(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for env_key, rel_sub in value.items():
            key_str = env_key.strip()
            if key_str not in _ALLOWED_CACHE_ENV_KEYS:
                raise ValueError(
                    f"Unsupported cache env key {env_key!r}; "
                    f"allowed: {sorted(_ALLOWED_CACHE_ENV_KEYS)}"
                )
            cleaned[key_str] = _validate_relative_path(
                rel_sub, f"shared_cache_subdirs[{key_str}]"
            )
        return cleaned

    @field_validator("constraints_hint")
    @classmethod
    def _validate_constraints_hint(cls, value: str) -> str:
        _reject_nul(value, "constraints_hint")
        hits = contains_sensitive_data(value)
        if hits:
            raise ValueError(f"constraints_hint contains sensitive data categories: {hits}")
        return value.strip()

    @model_validator(mode="after")
    def _validate_asymmetric_layers_and_axes(self) -> ExternalRepoMountSpec:
        seen_axes: set[str] = set()
        for axis in self.mutable_axes:
            if axis.axis_id in seen_axes:
                raise ValueError(
                    f"Duplicate axis_id {axis.axis_id!r} in external repo {self.repo_id!r}"
                )
            seen_axes.add(axis.axis_id)
            for rel_file in axis.mutable_files:
                _validate_relative_path(rel_file, f"mutable_files[{axis.axis_id}]")

        if self.track_id == TrackId.TRACK_B:
            if len(self.mutable_axes) > 2:
                raise ValueError(
                    f"Track B vision repo {self.repo_id!r} supports at most 2 training layers "
                    f"(no prompt/harness layer), got {len(self.mutable_axes)}"
                )
            for axis in self.mutable_axes:
                low_id = axis.axis_id.lower()
                if any(tok in low_id for tok in _FORBIDDEN_VISION_AXIS_TOKENS):
                    raise ValueError(
                        f"Track B vision repo {self.repo_id!r} must not declare a prompt/harness "
                        f"layer: {axis.axis_id!r}"
                    )
        elif len(self.mutable_axes) > 3:
            raise ValueError(
                f"Track A LLM repo {self.repo_id!r} supports at most 3 optimization layers, "
                f"got {len(self.mutable_axes)}"
            )
        return self


class ExternalReposConfig(StrictContractModel):
    """Registry of external GitHub training repository mount specifications."""

    repos: dict[str, ExternalRepoMountSpec] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_repo_keys(self) -> ExternalReposConfig:
        for key, spec in self.repos.items():
            if key != spec.repo_id:
                raise ValueError(
                    f"External repo key {key!r} does not match spec.repo_id {spec.repo_id!r}"
                )
        return self


class ExternalTrainingMetrics(StrictContractModel):
    """Standardized objective training/evaluation metrics from an external repo."""

    primary_score: float
    train_loss: float | None = None
    val_loss: float | None = None
    effective_fps: float = Field(default=0.0, ge=0.0)
    peak_vram_mb: float = Field(default=0.0, ge=0.0)
    error_buckets: dict[str, int] = Field(default_factory=dict)
    aux_metrics: dict[str, float] = Field(default_factory=dict)


class GenerationComparisonResult(StrictContractModel):
    """Objective generational comparison outcome (promote baseline vs rollback)."""

    generation: int = Field(ge=1)
    repo_id: str = Field(min_length=1)
    track_id: TrackId
    axis_id: str = Field(min_length=1)
    baseline_score: float
    candidate_score: float
    score_delta: float
    promoted: bool
    rolled_back: bool
    commit_hash: str = Field(min_length=1)
    metrics: ExternalTrainingMetrics
    reason: str = ""


def load_external_repos_config(path: Path) -> ExternalReposConfig:
    """Load and validate ExternalReposConfig from a YAML file."""
    if not path.is_file():
        return ExternalReposConfig(repos={})
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return ExternalReposConfig(repos={})
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping at {path}")
    return ExternalReposConfig.model_validate({str(k): v for k, v in raw.items()})


__all__ = [
    "ExternalMetricsMapping",
    "ExternalRepoMountSpec",
    "ExternalReposConfig",
    "ExternalTrainingMetrics",
    "GenerationComparisonResult",
    "load_external_repos_config",
]
