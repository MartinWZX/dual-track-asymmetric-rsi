"""L0 schemas for mounting external GitHub training repositories into Part 2 loops."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import Field, field_validator, model_validator

from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import StrictContractModel, TrackId
from src.contracts.schemas.config import AxisSpec

_FORBIDDEN_VISION_AXIS_TOKENS: tuple[str, ...] = ("prompt", "harness")
PipelineStatus = Literal["draft", "analyzed", "codified_locked"]
OutputParserFormat = Literal["json", "jsonl_last", "csv_last_row", "yaml", "regex_log"]
OutputSource = Literal["file", "train_log", "eval_log", "combined_logs"]
RegexAggregation = Literal["last", "max", "min"]
_ALLOWED_CACHE_ENV_KEYS: frozenset[str] = frozenset(
    {
        "HF_HOME",
        "HF_HUB_CACHE",
        "TORCH_HOME",
        "PADDLE_HOME",
        "YOLO_CONFIG_DIR",
        "XDG_CACHE_HOME",
        "MPLCONFIGDIR",
    }
)
_FORBIDDEN_COPYLEFT_LICENSE_RE = re.compile(
    r"(?i)(?:^|\b)(?:a?gpl|lgpl|sspl|busl)(?:\b|[-_\d])"
)
_FORBIDDEN_COPYLEFT_URL_RE = re.compile(r"(?i)\bultralytics\b")
_ALLOWED_TRAINING_ENV_KEYS: frozenset[str] = frozenset(
    {
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "TORCH_NUM_THREADS",
        "TOKENIZERS_PARALLELISM",
        "FLAGS_use_mkldnn",
        "FLAGS_allocator_strategy",
        "CUDA_VISIBLE_DEVICES",
        "HYDRA_FULL_ERROR",
        "WANDB_DISABLED",
        "WANDB_MODE",
        "HF_HUB_OFFLINE",
        "TRANSFORMERS_OFFLINE",
        "PYTHONUNBUFFERED",
    }
)
_NESTED_QUANTIFIER_RE = re.compile(
    r"\((?:[^()]|\([^()]*\))*(?:[+*]|\{\d+,\d*\})(?:[^()]|\([^()]*\))*\)(?:[+*]|\{\d+,\d*\})"
)
_UNSAFE_GIT_REF_RE = re.compile(r"[\s~^:?*\[\]\\]|@\{")
_PLACEHOLDER_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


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
    if len(normalized) >= 2 and normalized[0].isalpha() and normalized[1] == ":":
        raise ValueError(f"Drive-prefixed path is forbidden in {field_name}: {raw_path!r}")
    posix = PurePosixPath(normalized)
    if posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"{field_name} must be a safe relative path: {raw_path!r}")
    if "eval_readonly" in posix.parts:
        raise ValueError(f"{field_name} cannot reference eval_readonly: {raw_path!r}")
    return posix.as_posix()


class HardCaseFeedbackItem(StrictContractModel):
    """Aggregated error-bucket recommendation for human active-learning annotation."""

    bucket: str = Field(min_length=1)
    count: int = Field(ge=0)
    share: float = Field(ge=0.0, le=1.0)
    recommendation: str = Field(min_length=1)


class HardCaseFeedbackSummary(StrictContractModel):
    """Privacy-safe hard-case feedback exported for targeted human data collection."""

    total_errors: int = Field(ge=0)
    top_buckets: tuple[HardCaseFeedbackItem, ...] = ()
    export_path: str | None = None
    notes: str = ""


class ExternalResourceConstraints(StrictContractModel):
    """Hard local compute/memory/quality constraints participating in promotion gates."""

    max_vram_mb: float | None = Field(default=None, gt=0.0)
    max_train_time_sec: float | None = Field(default=None, gt=0.0)
    min_effective_fps: float | None = Field(default=None, gt=0.0)
    max_hallucination_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    min_format_compliance_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    min_general_retention_score: float | None = Field(default=None, ge=0.0, le=1.0)
    target_primary_score: float | None = None
    min_promotion_delta: float = Field(default=0.0, ge=0.0)
    max_oom_retries: int = Field(default=2, ge=0, le=5)
    confirm_seeds: tuple[int, ...] = ()

    @field_validator("confirm_seeds")
    @classmethod
    def _validate_confirm_seeds(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if len(value) > 5:
            raise ValueError("confirm_seeds accepts at most 5 seeds")
        for seed in value:
            if seed < 0:
                raise ValueError(f"confirm_seeds values must be non-negative, got {seed}")
        return value


class ExternalMetricsMapping(StrictContractModel):
    """Maps parsed metric keys emitted by an external training repo into standardized metrics."""

    primary_score_key: str = Field(default="primary_score", min_length=1)
    train_loss_key: str = Field(default="train_loss", min_length=1)
    val_loss_key: str = Field(default="val_loss", min_length=1)
    effective_fps_key: str | None = "effective_fps"
    peak_vram_mb_key: str | None = "peak_vram_mb"
    error_buckets_key: str = Field(default="error_buckets", min_length=1)
    aux_metric_keys: tuple[str, ...] = ()
    format_compliance_key: str | None = None
    hallucination_rate_key: str | None = None
    general_retention_key: str | None = None
    grounding_acc_metric: str | None = None
    concept_presence_acc_metric: str | None = None
    retrieval_recall_at_k_metric: str | None = None
    map50_key: str | None = None
    map50_95_key: str | None = None
    miou_key: str | None = None
    dice_key: str | None = None
    top1_acc_key: str | None = None
    top5_acc_key: str | None = None
    higher_is_better: bool = True


class ExternalInputContract(StrictContractModel):
    """Declarative input/environment contract for a heterogeneous external training framework."""

    dataset_dir: str | None = None
    config_path: str | None = None
    working_subdir: str | None = None
    extra_placeholders: dict[str, str] = Field(default_factory=dict)
    env_overrides: dict[str, str] = Field(default_factory=dict)

    @field_validator("dataset_dir")
    @classmethod
    def _validate_dataset_dir(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_nul(value, "dataset_dir")
        stripped = value.strip()
        if not stripped:
            return None
        if "\\" in stripped:
            raise ValueError(f"Backslashes are forbidden in dataset_dir: {value!r}")
        posix = PurePosixPath(stripped)
        if ".." in posix.parts:
            raise ValueError(f"Parent traversal is forbidden in dataset_dir: {value!r}")
        if "eval_readonly" in posix.parts:
            raise ValueError(f"dataset_dir cannot reference eval_readonly: {value!r}")
        hits = contains_sensitive_data(stripped)
        if hits:
            raise ValueError(f"dataset_dir contains sensitive data categories: {hits}")
        return posix.as_posix()

    @field_validator("config_path")
    @classmethod
    def _validate_config_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        return _validate_relative_path(stripped, "config_path")

    @field_validator("working_subdir")
    @classmethod
    def _validate_working_subdir(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        return _validate_relative_path(stripped, "working_subdir")

    @field_validator("extra_placeholders")
    @classmethod
    def _validate_extra_placeholders(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for raw_key, raw_val in value.items():
            key = raw_key.strip()
            if not _PLACEHOLDER_KEY_RE.match(key):
                raise ValueError(
                    f"Invalid placeholder key {raw_key!r}; must match {_PLACEHOLDER_KEY_RE.pattern}"
                )
            _reject_nul(raw_val, f"extra_placeholders[{key}]")
            if len(raw_val) > 256:
                raise ValueError(f"extra_placeholders[{key}] exceeds 256 characters")
            if "eval_readonly" in raw_val:
                raise ValueError(f"extra_placeholders[{key}] cannot reference eval_readonly")
            hits = contains_sensitive_data(raw_val)
            if hits:
                raise ValueError(
                    f"extra_placeholders[{key}] contains sensitive data categories: {hits}"
                )
            cleaned[key] = raw_val
        return cleaned

    @field_validator("env_overrides")
    @classmethod
    def _validate_env_overrides(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for raw_key, raw_val in value.items():
            key = raw_key.strip()
            if key not in _ALLOWED_TRAINING_ENV_KEYS:
                raise ValueError(
                    f"Unsupported training env key {raw_key!r}; "
                    f"allowed: {sorted(_ALLOWED_TRAINING_ENV_KEYS)}"
                )
            _reject_nul(raw_val, f"env_overrides[{key}]")
            if len(raw_val) > 128:
                raise ValueError(f"env_overrides[{key}] exceeds 128 characters")
            hits = contains_sensitive_data(raw_val)
            if hits:
                raise ValueError(
                    f"env_overrides[{key}] contains sensitive data categories: {hits}"
                )
            cleaned[key] = raw_val
        return cleaned


class ExternalOutputParserSpec(StrictContractModel):
    """Declarative parser specification for native training framework metric outputs."""

    format: OutputParserFormat = "json"
    source: OutputSource = "file"
    regex_patterns: dict[str, str] = Field(default_factory=dict)
    aggregation: RegexAggregation = "last"
    csv_delimiter: str = Field(default=",", min_length=1, max_length=1)

    @field_validator("regex_patterns")
    @classmethod
    def _validate_regex_patterns(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for raw_key, raw_pat in value.items():
            key = raw_key.strip()
            if not key or len(key) > 64:
                raise ValueError(f"Invalid regex metric key {raw_key!r} (must be 1..64 chars)")
            _reject_nul(raw_pat, f"regex_patterns[{key}]")
            if not raw_pat or len(raw_pat) > 256:
                raise ValueError(
                    f"regex_patterns[{key}] length must be between 1 and 256 characters"
                )
            hits = contains_sensitive_data(raw_pat)
            if hits:
                raise ValueError(
                    f"regex_patterns[{key}] contains sensitive data categories: {hits}"
                )
            if _NESTED_QUANTIFIER_RE.search(raw_pat):
                raise ValueError(
                    f"regex_patterns[{key}] rejected for nested quantifier (ReDoS guard)"
                )
            try:
                compiled = re.compile(raw_pat)
            except re.error as exc:
                raise ValueError(f"regex_patterns[{key}] failed to compile: {exc}") from exc
            if compiled.groups < 1:
                raise ValueError(
                    f"regex_patterns[{key}] must define at least one numeric capture group"
                )
            cleaned[key] = raw_pat
        return cleaned

    @model_validator(mode="after")
    def _validate_regex_requirement(self) -> ExternalOutputParserSpec:
        if self.format == "regex_log" and not self.regex_patterns:
            raise ValueError(
                "regex_patterns must be non-empty when output_parser.format='regex_log'"
            )
        return self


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
    smoke_entrypoint: tuple[str, ...] | None = None
    smoke_timeout_sec: float | None = Field(default=None, gt=0.0, le=600.0)
    eval_entrypoint: tuple[str, ...] | None = None
    eval_script_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    sealed_holdout_entrypoint: tuple[str, ...] | None = None
    export_entrypoint: tuple[str, ...] | None = None
    export_output_subdir: str = Field(default="exported_model", min_length=1)
    resource_constraints: ExternalResourceConstraints = Field(
        default_factory=ExternalResourceConstraints
    )
    metrics_output_path: str = Field(default="metrics.json", min_length=1)
    metrics_mapping: ExternalMetricsMapping = Field(default_factory=ExternalMetricsMapping)
    input_contract: ExternalInputContract = Field(default_factory=ExternalInputContract)
    output_parser: ExternalOutputParserSpec = Field(default_factory=ExternalOutputParserSpec)
    mutable_axes: tuple[AxisSpec, ...] = Field(min_length=1)
    training_modes: tuple[str, ...] = ("full_ft", "peft_lora")
    learning_paradigms: tuple[str, ...] = ("supervised",)
    train_timeout_sec: float | None = Field(default=None, gt=0.0, le=86400.0)
    shared_cache_subdirs: dict[str, str] = Field(default_factory=dict)
    constraints_hint: str = Field(default="", max_length=1000)
    pipeline_status: PipelineStatus = "draft"
    codified_profile_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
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
        if _FORBIDDEN_COPYLEFT_URL_RE.search(stripped):
            raise ValueError("github_url referencing forbidden package 'ultralytics' is blocked")
        return stripped

    @field_validator("license_spdx")
    @classmethod
    def _validate_license_spdx(cls, value: str) -> str:
        _reject_nul(value, "license_spdx")
        stripped = value.strip()
        if not stripped:
            raise ValueError("license_spdx must be non-empty")
        if _FORBIDDEN_COPYLEFT_LICENSE_RE.search(stripped):
            raise ValueError(
                "Copyleft licenses (AGPL/GPL/LGPL/SSPL/BUSL) are forbidden by repository policy"
            )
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
        if (
            not stripped
            or stripped.startswith("-")
            or ".." in stripped
            or _UNSAFE_GIT_REF_RE.search(stripped)
        ):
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

    @field_validator(
        "smoke_entrypoint",
        "eval_entrypoint",
        "sealed_holdout_entrypoint",
        "export_entrypoint",
    )
    @classmethod
    def _validate_optional_entrypoint(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if value is None:
            return None
        if not value:
            return None
        cleaned: list[str] = []
        for token in value:
            _reject_nul(token, "entrypoint")
            if not token.strip():
                raise ValueError("entrypoint tokens must be non-empty")
            cleaned.append(token)
        return tuple(cleaned)

    @field_validator("export_output_subdir")
    @classmethod
    def _validate_export_output_subdir(cls, value: str) -> str:
        return _validate_relative_path(value, "export_output_subdir")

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
                for rel_file in axis.mutable_files:
                    low_file = rel_file.lower()
                    if any(tok in low_file for tok in _FORBIDDEN_VISION_AXIS_TOKENS):
                        raise ValueError(
                            f"Track B vision repo {self.repo_id!r} must not target prompt/harness "
                            f"file: {rel_file!r}"
                        )
        elif len(self.mutable_axes) > 3:
            raise ValueError(
                f"Track A LLM repo {self.repo_id!r} supports at most 3 optimization layers, "
                f"got {len(self.mutable_axes)}"
            )
        if (
            self.output_parser.format == "regex_log"
            and self.metrics_mapping.primary_score_key not in self.output_parser.regex_patterns
        ):
            raise ValueError(
                f"output_parser.regex_patterns must include primary_score_key "
                f"{self.metrics_mapping.primary_score_key!r} when format='regex_log'"
            )
        return self

    def compute_profile_sha256(self) -> str:
        """Compute deterministic SHA-256 fingerprint of the codified pipeline specification."""
        payload = {
            "repo_id": self.repo_id,
            "track_id": self.track_id.value,
            "local_path": self.local_path,
            "git_ref": self.git_ref,
            "license_spdx": self.license_spdx,
            "model_family": self.model_family,
            "train_entrypoint": list(self.train_entrypoint),
            "smoke_entrypoint": list(self.smoke_entrypoint) if self.smoke_entrypoint else None,
            "smoke_timeout_sec": self.smoke_timeout_sec,
            "eval_entrypoint": list(self.eval_entrypoint) if self.eval_entrypoint else None,
            "eval_script_sha256": self.eval_script_sha256,
            "sealed_holdout_entrypoint": (
                list(self.sealed_holdout_entrypoint) if self.sealed_holdout_entrypoint else None
            ),
            "export_entrypoint": list(self.export_entrypoint) if self.export_entrypoint else None,
            "export_output_subdir": self.export_output_subdir,
            "resource_constraints": self.resource_constraints.model_dump(mode="json"),
            "metrics_output_path": self.metrics_output_path,
            "metrics_mapping": self.metrics_mapping.model_dump(mode="json"),
            "input_contract": self.input_contract.model_dump(mode="json"),
            "output_parser": self.output_parser.model_dump(mode="json"),
            "mutable_axes": [ax.model_dump(mode="json") for ax in self.mutable_axes],
            "training_modes": list(self.training_modes),
            "learning_paradigms": list(self.learning_paradigms),
            "train_timeout_sec": self.train_timeout_sec,
            "shared_cache_subdirs": dict(sorted(self.shared_cache_subdirs.items())),
            "constraints_hint": self.constraints_hint,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ExternalRepoInspectionSummary(StrictContractModel):
    """Privacy-safe structural metadata extracted from a mounted training repository."""

    repo_id_hint: str = Field(min_length=1)
    local_path: str = Field(min_length=1)
    github_url: str | None = None
    top_level_entries: tuple[str, ...] = ()
    cli_entry_points: tuple[str, ...] = ()
    training_candidates: tuple[str, ...] = ()
    config_candidates: tuple[str, ...] = ()
    entry_script_excerpts: dict[str, str] = Field(default_factory=dict)
    config_excerpts: dict[str, str] = Field(default_factory=dict)
    dependency_hints: tuple[str, ...] = ()
    detected_license: str = "Unknown"
    readme_excerpt: str = ""
    existing_recipe_files: tuple[str, ...] = ()


class ExternalRepoOnboardingPlan(StrictContractModel):
    """Schema-verified Part 1 analysis plan routing a repo into Track A or Track B."""

    recommended_track: TrackId
    model_family: str = Field(min_length=1)
    detected_framework: str = Field(min_length=1)
    license_spdx: str = Field(min_length=1)
    suggested_spec: ExternalRepoMountSpec
    analysis_rationale: str = Field(min_length=1)
    verification_checklist: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_track_alignment(self) -> ExternalRepoOnboardingPlan:
        if self.suggested_spec.track_id != self.recommended_track:
            raise ValueError(
                f"suggested_spec.track_id ({self.suggested_spec.track_id.value!r}) must match "
                f"recommended_track ({self.recommended_track.value!r})"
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
    elapsed_sec: float = Field(default=0.0, ge=0.0)
    format_compliance_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    hallucination_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    general_retention_score: float | None = Field(default=None, ge=0.0, le=1.0)
    visual_grounding_acc: float | None = Field(default=None, ge=0.0, le=1.0)
    concept_presence_acc: float | None = Field(default=None, ge=0.0, le=1.0)
    retrieval_recall_at_k: float | None = Field(default=None, ge=0.0, le=1.0)
    map_50: float | None = Field(default=None, ge=0.0, le=1.0)
    map_50_95: float | None = Field(default=None, ge=0.0, le=1.0)
    miou: float | None = Field(default=None, ge=0.0, le=1.0)
    dice: float | None = Field(default=None, ge=0.0, le=1.0)
    top1_accuracy: float | None = Field(default=None, ge=0.0, le=1.0)
    top5_accuracy: float | None = Field(default=None, ge=0.0, le=1.0)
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
    veto_reasons: tuple[str, ...] = ()
    target_reached: bool = False
    recovered_from_error: bool = False
    smoke_passed: bool | None = None
    oom_backoff_attempts: int = Field(default=0, ge=0)
    seed_scores: tuple[float, ...] = ()

    @model_validator(mode="after")
    def _validate_outcome_exclusivity(self) -> GenerationComparisonResult:
        if self.promoted and self.rolled_back:
            raise ValueError("promoted and rolled_back cannot both be True")
        return self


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
    "ExternalInputContract",
    "ExternalMetricsMapping",
    "ExternalOutputParserSpec",
    "ExternalRepoInspectionSummary",
    "ExternalRepoMountSpec",
    "ExternalRepoOnboardingPlan",
    "ExternalReposConfig",
    "ExternalResourceConstraints",
    "ExternalTrainingMetrics",
    "GenerationComparisonResult",
    "HardCaseFeedbackItem",
    "HardCaseFeedbackSummary",
    "OutputParserFormat",
    "OutputSource",
    "PipelineStatus",
    "RegexAggregation",
    "load_external_repos_config",
]
