"""L0 API envelope, pagination, and 7-domain control-plane Pydantic v2 schemas."""

from __future__ import annotations

import datetime
import math
import re
from pathlib import PurePosixPath
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field, field_validator, model_validator

from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import (
    AbArm,
    BenchmarkId,
    RunStatus,
    RuntimeProfile,
    SandboxMode,
    Sha256Hex,
    StrictContractModel,
    TrackId,
    VramScope,
)
from src.contracts.schemas.config import BenchmarkSpec, ModelPricing, TrackScheduleConfig, TrackSpec
from src.contracts.schemas.eval_report import EvalReport, ExperimentRecord
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.external_repo import (
    ExternalRepoInspectionSummary,
    ExternalRepoMountSpec,
    ExternalRepoOnboardingPlan,
    ExternalTrainingMetrics,
    GenerationComparisonResult,
    HardCaseFeedbackItem,
    HardCaseFeedbackSummary,
    PipelineStatus,
)
from src.contracts.schemas.meta_review import FsmStateRecord, MetaDecisionKind

T = TypeVar("T")

JobKind = Literal["knowledge_ingest", "track_baseline", "track_run", "external_repo_run"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
ExportFormat = Literal["native", "onnx", "safetensors", "gguf"]
_API_USER_PROMPT_FORBIDDEN_RE = re.compile(
    r"(?i)(?:\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"
    r"|_truth\.jsonl|eval_readonly)"
)


def _validate_user_prompt(value: str) -> str:
    if "\x00" in value:
        raise ValueError("NUL byte is forbidden in user_prompt")
    stripped = value.strip()
    if not stripped:
        return ""
    hits = contains_sensitive_data(stripped)
    if hits:
        raise ValueError(f"user_prompt contains sensitive data categories: {hits}")
    if _API_USER_PROMPT_FORBIDDEN_RE.search(stripped):
        raise ValueError("user_prompt cannot reference raw sample/truth fields or eval_readonly")
    return stripped


def _validate_iso_calendar_date(value: str, field_name: str = "date") -> str:
    try:
        datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date for {field_name}: {value!r}") from exc
    return value


def _validate_optional_export_subdir(value: str | None) -> str | None:
    if value is None:
        return None
    if "\x00" in value:
        raise ValueError("NUL byte is forbidden in output_subdir")
    stripped = value.strip()
    if not stripped:
        return None
    if "\\" in stripped:
        raise ValueError(f"Backslashes are forbidden in output_subdir: {value!r}")
    if len(stripped) >= 2 and stripped[0].isalpha() and stripped[1] == ":":
        raise ValueError(f"Drive-prefixed path is forbidden in output_subdir: {value!r}")
    posix = PurePosixPath(stripped)
    if posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"output_subdir must be a safe relative path: {value!r}")
    if "eval_readonly" in posix.parts:
        raise ValueError(f"output_subdir cannot reference eval_readonly: {value!r}")
    return posix.as_posix()
JobEventType = Literal[
    "queued",
    "started",
    "progress",
    "log",
    "succeeded",
    "failed",
    "cancelled",
    "heartbeat",
]


class ApiErrorDetail(StrictContractModel):
    """Structured machine-readable API error payload."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    details: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_finite_details(self) -> ApiErrorDetail:
        _ensure_finite_nested(self.details)
        return self


def _ensure_finite_nested(value: object) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite float (NaN/Inf) is forbidden in API payloads")
    if isinstance(value, BaseModel):
        for field_val in value.__dict__.values():
            _ensure_finite_nested(field_val)
    elif isinstance(value, dict):
        for v in value.values():
            _ensure_finite_nested(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _ensure_finite_nested(v)


class ApiResponse(StrictContractModel, Generic[T]):
    """Canonical immutable API envelope across all HTTP endpoints (R-API-1)."""

    request_id: str = Field(min_length=1)
    ok: bool
    data: T | None = None
    error: ApiErrorDetail | None = None
    timestamp_utc: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_envelope_consistency(self) -> ApiResponse[T]:
        if self.ok and self.error is not None:
            raise ValueError("ApiResponse with ok=True must not set error")
        if not self.ok and self.error is None:
            raise ValueError("ApiResponse with ok=False must include error")
        if not self.ok and self.data is not None:
            raise ValueError("ApiResponse with ok=False must not include data")
        _ensure_finite_nested(self.data)
        return self


class PaginationParams(StrictContractModel):
    """Bounded pagination parameters for read-only collection queries."""

    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class PaginatedResponse(StrictContractModel, Generic[T]):
    """Paginated slice container returned inside ApiResponse.data."""

    items: tuple[T, ...] = ()
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)


# ---------------------------------------------------------------------------
# 1. System Domain
# ---------------------------------------------------------------------------


class HealthResponse(StrictContractModel):
    """Public gateway liveness and non-secret runtime posture summary."""

    status: Literal["ok", "degraded"]
    version: str = Field(min_length=1)
    runtime_profile: RuntimeProfile
    sandbox_mode: SandboxMode
    auth_enabled: bool
    docs_enabled: bool
    web_only_operations: bool = True
    timestamp_utc: str = Field(min_length=1)


class ManifestVerifyRequest(StrictContractModel):
    """Request to verify eval_readonly/integrity_manifest.sha256."""

    check_only: bool = True


class ManifestVerifyResponse(StrictContractModel):
    """Result of M16 verify_eval_manifest integrity verification."""

    verified: bool
    manifest_path: str = Field(min_length=1)
    anchor_sha256: Sha256Hex | None = None
    error_message: str | None = None


class SystemConfigSummaryResponse(StrictContractModel):
    """Redacted effective system, benchmark, and pricing configuration summary."""

    runtime_profile: RuntimeProfile
    sandbox_mode: SandboxMode
    knowledge_cutoff_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    daily_budget_usd: float = Field(gt=0.0)
    run_budget_usd: float | None = Field(default=None, gt=0.0)
    max_cli_calls_per_run: int | None = Field(default=None, ge=1)
    min_trials: int = Field(ge=2)
    max_consecutive_rollbacks: int = Field(ge=1)
    cooldown_cycles: int = Field(ge=1)
    slope_epsilon: float = Field(gt=0.0)
    min_valid_rate_floor: float = Field(gt=0.0, le=1.0)
    eval_seeds: tuple[int, ...]
    fixed_val_subset: bool
    eval_manifest_path: str = Field(min_length=1)
    eval_manifest_anchor_sha256: Sha256Hex | None = None
    tracks: dict[TrackId, TrackSpec]
    benchmarks: dict[str, BenchmarkSpec]
    available_models: dict[str, ModelPricing]
    local_cli_agents: tuple[str, ...] = ()
    outer_coordinator_frozen: bool = True
    web_only_operations: bool = True

    @field_validator("knowledge_cutoff_date")
    @classmethod
    def _check_cutoff_date(cls, value: str) -> str:
        return _validate_iso_calendar_date(value, "knowledge_cutoff_date")


class RuntimeEnvStatusResponse(StrictContractModel):
    """Boolean-only credential and runtime environment status (never exposes raw secrets)."""

    provider: str = Field(min_length=1)
    local_cli_agent: str = Field(min_length=1)
    openai_api_key_configured: bool
    anthropic_api_key_configured: bool
    api_base_url_configured: bool
    api_token_configured: bool
    sandbox_mode: SandboxMode
    runtime_profile: RuntimeProfile
    local_cli_agent_available: dict[str, bool] = Field(default_factory=dict)
    gpu_available: bool = False
    webui_bundled: bool = False


# ---------------------------------------------------------------------------
# 2. Knowledge Domain
# ---------------------------------------------------------------------------


class KnowledgeIngestRequest(StrictContractModel):
    """Request to parse, temporally sanitize (M6), and FTS5-index (M7) seed lineages."""

    seed_files: tuple[str, ...] = ()
    seed_dir: str | None = None
    cutoff_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    drop_post_cutoff: bool = False
    mock_delay_ms: int = Field(default=0, ge=0, le=2000)

    @field_validator("cutoff_date")
    @classmethod
    def _check_cutoff_date(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_iso_calendar_date(value, "cutoff_date")


class KnowledgeIngestResult(StrictContractModel):
    """Summary of sanitized knowledge ingestion."""

    ingested_nodes: int = Field(ge=0)
    ingested_triplets: int = Field(ge=0)
    quarantined_post_cutoff_count: int = Field(ge=0)
    cutoff_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("cutoff_date")
    @classmethod
    def _check_result_cutoff_date(cls, value: str) -> str:
        return _validate_iso_calendar_date(value, "cutoff_date")


class KnowledgeSearchResponse(StrictContractModel):
    """FTS5 strategy search results from M7 KnowledgeRetriever."""

    query: str
    track_id: TrackId | None = None
    triplets: tuple[EvolutionDiffTriplet, ...] = ()
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)


class KnowledgeStatsResponse(StrictContractModel):
    """Read-only summary of indexed SQLite FTS5 knowledge base."""

    db_exists: bool
    total_triplets: int = Field(ge=0)
    triplets_by_track: dict[str, int] = Field(default_factory=dict)
    latest_published_date: str | None = None


# ---------------------------------------------------------------------------
# 3. Tracks Domain
# ---------------------------------------------------------------------------


class TrackDetailResponse(StrictContractModel):
    """Track registry metadata, alternating axis schedule, benchmarks, and FSM state."""

    spec: TrackSpec
    schedule: TrackScheduleConfig
    benchmarks: tuple[BenchmarkSpec, ...] = ()
    fsm_state: FsmStateRecord


class TrackListResponse(StrictContractModel):
    """All registered tracks and their current FSM/schedule state."""

    tracks: tuple[TrackDetailResponse, ...] = ()


class TrackAxisFileResponse(StrictContractModel):
    """White-box source snapshot for a registered evolvable axis target file."""

    track_id: TrackId
    axis_id: str = Field(min_length=1)
    file_path: str = Field(min_length=1)
    source_ref: str = Field(min_length=1)
    content: str
    evolve_block_content: str | None = None
    evolve_start_line: int | None = None
    evolve_end_line: int | None = None


class TrackBaselineRequest(StrictContractModel):
    """Request to execute frozen baseline runner via M16/M17/M18."""

    benchmark_id: BenchmarkId
    mock: bool = True
    confirm_live: bool = False
    run_budget_usd: float = Field(default=0.0, ge=0.0)
    mock_delay_ms: int = Field(default=0, ge=0, le=2000)


class TrackBaselineResult(StrictContractModel):
    """Persisted baseline evaluation outcome."""

    baseline_id: int = Field(ge=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    baseline_name: str = Field(min_length=1)
    report: EvalReport


class TrackRunRequest(StrictContractModel):
    """Request to execute bounded RSI evolution rounds on a track and benchmark."""

    benchmark_id: BenchmarkId
    rounds: int = Field(default=1, ge=1, le=20)
    island_id: str = Field(default="island-0", pattern=r"^[a-zA-Z0-9_-]+$", min_length=1)
    mock: bool = True
    provider: Literal["mock", "openai", "anthropic", "local_cli"] | None = None
    cli_agent: str | None = None
    model: str | None = None
    confirm_live: bool = False
    run_budget_usd: float = Field(default=0.0, ge=0.0)
    mock_delay_ms: int = Field(default=0, ge=0, le=2000)
    user_prompt: str = Field(default="", max_length=2000)

    @field_validator("user_prompt")
    @classmethod
    def _check_user_prompt(cls, value: str) -> str:
        return _validate_user_prompt(value)


class TrackExportRequest(StrictContractModel):
    """Request to directly export the converged frontier model artifacts (no optimization)."""

    benchmark_id: BenchmarkId
    export_format: ExportFormat = "native"
    output_subdir: str | None = None

    @field_validator("output_subdir")
    @classmethod
    def _check_output_subdir(cls, value: str | None) -> str | None:
        return _validate_optional_export_subdir(value)


class TrackExportResponse(StrictContractModel):
    """Outcome of directly exporting converged built-in track artifacts."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    commit_hash: str = Field(min_length=1)
    export_format: ExportFormat
    export_dir: str = Field(min_length=1)
    exported_files: tuple[str, ...] = ()
    manifest_sha256: Sha256Hex
    primary_score: float | None = None
    notes: str = ""


class TrackRunRoundSummary(StrictContractModel):
    """Per-round execution summary for built-in track evolution runs."""

    round: int = Field(ge=1)
    experiment_id: int = Field(ge=1)
    valid: bool
    primary_score: float
    effective_fps: float = Field(ge=0.0)
    peak_vram_mb: float = Field(ge=0.0)
    code_commit_hash: str = Field(min_length=1)
    axis_id: str = ""
    baseline_score: float = 0.0
    score_delta: float = 0.0
    promoted: bool = False
    rolled_back: bool = False

    @model_validator(mode="after")
    def _validate_outcome_exclusivity(self) -> TrackRunRoundSummary:
        if self.promoted and self.rolled_back:
            raise ValueError("promoted and rolled_back cannot both be True")
        return self


class TrackRunResult(StrictContractModel):
    """Completed evolution run summary across all requested rounds."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    island_id: str = Field(min_length=1)
    rounds: tuple[TrackRunRoundSummary, ...] = ()


# ---------------------------------------------------------------------------
# 4. Ledger Domain
# ---------------------------------------------------------------------------


class ExperimentDetailRecord(StrictContractModel):
    """Full persisted M18 experiment row with veto reasons, error buckets, and frontier flag."""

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
    veto_reasons: tuple[str, ...] = ()
    error_buckets: dict[str, int] = Field(default_factory=dict)
    applied_constraints_sha256: Sha256Hex
    ab_arm: AbArm = "none"
    meta_revision_id: int | None = None
    created_utc: str = Field(min_length=1)
    is_frontier: bool = False


class BaselineRecord(StrictContractModel):
    """Persisted row representation from M18 baselines table."""

    baseline_id: int = Field(ge=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    baseline_name: str = Field(min_length=1)
    code_commit_hash: str = Field(min_length=1)
    harness_commit_hash: str = Field(min_length=1)
    eval_manifest_sha256: Sha256Hex
    config_sha256: Sha256Hex
    primary_score: float
    effective_fps: float = Field(ge=0.0)
    peak_vram_mb: float = Field(ge=0.0)
    vram_scope: VramScope
    valid: bool
    veto_reasons: tuple[str, ...] = ()
    error_buckets: dict[str, int] = Field(default_factory=dict)
    applied_constraints_sha256: Sha256Hex
    created_utc: str = Field(min_length=1)


class MetaRevisionRecord(StrictContractModel):
    """Persisted row representation from M18 meta_revisions table."""

    revision_id: int = Field(ge=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    decision: MetaDecisionKind
    k_base: float
    k_cand: float
    delta_k: float
    r_valid: float = Field(ge=0.0, le=1.0)
    common_prefix_n: int = Field(ge=0)
    new_status: RunStatus
    new_active_harness_commit: str = Field(min_length=1)
    best_frontier_commit: str | None = None
    consecutive_rollbacks: int = Field(ge=0)
    cooldown_remaining: int = Field(ge=0)
    created_utc: str = Field(min_length=1)


class ApiCostLedgerEntry(StrictContractModel):
    """Persisted row representation from M18 api_cost_ledger table."""

    id: int = Field(ge=1)
    model: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    utc_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    uncached_input_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(ge=0)
    cache_write_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    usage_estimated: bool
    call_kind: str = Field(min_length=1)
    created_utc: str = Field(min_length=1)

    @field_validator("utc_date")
    @classmethod
    def _check_utc_date(cls, value: str) -> str:
        return _validate_iso_calendar_date(value, "utc_date")


class ParetoFrontierGroup(StrictContractModel):
    """Pareto non-dominated experiment set for a single (track_id, benchmark_id) pair."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    frontier_experiments: tuple[ExperimentRecord, ...] = ()
    total_experiments: int = Field(ge=0)
    valid_experiments: int = Field(ge=0)


class ParetoDashboardResponse(StrictContractModel):
    """Structured Pareto groups plus M18 SSOT Markdown dashboard text."""

    groups: tuple[ParetoFrontierGroup, ...] = ()
    markdown: str


class CostSummaryResponse(StrictContractModel):
    """Aggregated API cost summary plus paginated cost ledger entries."""

    total_cost_usd: float = Field(ge=0.0)
    today_utc: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    today_cost_usd: float = Field(ge=0.0)
    daily_budget_usd: float = Field(gt=0.0)
    entries: tuple[ApiCostLedgerEntry, ...] = ()
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)


# ---------------------------------------------------------------------------
# 5. Meta Domain
# ---------------------------------------------------------------------------


class MetaStateResponse(StrictContractModel):
    """Current M3/M18 FSM state keyed by TrackId."""

    states: dict[TrackId, FsmStateRecord]
    outer_coordinator_frozen: bool = True


class MetaProposeRequest(StrictContractModel):
    """Request to propose an outer harness revision (enters PENDING_AB_EVAL)."""

    track_id: TrackId
    benchmark_id: BenchmarkId
    file_updates: dict[str, str] = Field(min_length=1)
    rationale: str = Field(min_length=1)


class MetaProposeResponse(StrictContractModel):
    """Created candidate harness revision metadata and updated FSM state."""

    revision_id: int = Field(ge=1)
    track_id: TrackId
    benchmark_id: BenchmarkId
    fsm_state: FsmStateRecord


class MetaEvaluateRequest(StrictContractModel):
    """Request to adjudicate a pending paired A/B harness revision via OLS."""

    track_id: TrackId
    benchmark_id: BenchmarkId


class MetaHarnessResponse(StrictContractModel):
    """Pinned read-only harness files loaded from M2 HarnessRegistry."""

    track_id: TrackId
    ref: str = Field(min_length=1)
    files: dict[str, str]
    skills: tuple[str, ...] = ()
    output_schema_name: str = "EvolutionHypothesis"
    output_json_schema: dict[str, object] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 6. Jobs Domain
# ---------------------------------------------------------------------------


class JobCreateResponse(StrictContractModel):
    """HTTP 202 acknowledgement returned when an async background job is enqueued."""

    job_id: str = Field(min_length=1)
    kind: JobKind
    status: JobStatus
    track_id: TrackId | None = None
    benchmark_id: str | None = None
    created_utc: str = Field(min_length=1)


class JobRecord(StrictContractModel):
    """Persisted background job state stored in SQLite WAL."""

    job_id: str = Field(min_length=1)
    kind: JobKind
    status: JobStatus
    track_id: TrackId | None = None
    benchmark_id: str | None = None
    request_payload: dict[str, object] = Field(default_factory=dict)
    result_payload: dict[str, object] | None = None
    error: ApiErrorDetail | None = None
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    progress_message: str = ""
    cancel_requested: bool = False
    created_utc: str = Field(min_length=1)
    started_utc: str | None = None
    finished_utc: str | None = None

    @model_validator(mode="after")
    def _validate_finite_payloads(self) -> JobRecord:
        _ensure_finite_nested(self.request_payload)
        _ensure_finite_nested(self.result_payload)
        return self


class JobEventRecord(StrictContractModel):
    """Persisted SSE event record for resumable Last-Event-ID streaming."""

    event_id: int = Field(ge=1)
    job_id: str = Field(min_length=1)
    event_type: JobEventType
    payload: dict[str, object] = Field(default_factory=dict)
    created_utc: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_finite_payload(self) -> JobEventRecord:
        _ensure_finite_nested(self.payload)
        return self


# ---------------------------------------------------------------------------
# 7. External GitHub Training Repository Adapter Domain
# ---------------------------------------------------------------------------


class ExternalRepoStatusItem(StrictContractModel):
    """Registered external GitHub training repository plus live mount validation status."""

    spec: ExternalRepoMountSpec
    mounted: bool
    valid: bool
    issues: tuple[str, ...] = ()
    is_builtin: bool = False


class ExternalRepoDeleteResponse(StrictContractModel):
    """Outcome of deleting a user-registered external training repository."""

    repo_id: str = Field(min_length=1)
    deleted: bool
    restored_builtin: bool = False


class ExternalRepoListResponse(StrictContractModel):
    """All configured and user-registered external training repositories."""

    repos: tuple[ExternalRepoStatusItem, ...] = ()


class ExternalRepoValidateRequest(StrictContractModel):
    """Request to validate or register an external training repo mount spec."""

    spec: ExternalRepoMountSpec
    unlock_codified: bool = False


class ExternalRepoAnalyzeRequest(StrictContractModel):
    """Request for Part 1 Skill+CLI+Schema analysis of a mounted training repository."""

    local_path: str = Field(min_length=1)
    github_url: str | None = None
    repo_id: str | None = Field(default=None, pattern=r"^[a-z0-9_-]+$")
    mock: bool = True
    provider: Literal["mock", "openai", "anthropic", "local_cli"] | None = None
    cli_agent: str | None = None
    model: str | None = None
    confirm_live: bool = False
    run_budget_usd: float = Field(default=0.0, ge=0.0)
    user_prompt: str = Field(default="", max_length=2000)

    @field_validator("user_prompt")
    @classmethod
    def _check_user_prompt(cls, value: str) -> str:
        return _validate_user_prompt(value)


class ExternalRepoAnalyzeResponse(StrictContractModel):
    """Result of Part 1 repository analysis routing the repo to Track A or Track B."""

    inspection: ExternalRepoInspectionSummary
    plan: ExternalRepoOnboardingPlan
    already_codified: bool = False
    codified_profile_sha256: str | None = None


class ExternalRepoCodifyRequest(StrictContractModel):
    """Request to scaffold missing EVOLVE-BLOCK recipes and lock a verified repo pipeline."""

    scaffold_missing_recipes: bool = True
    force_recodify: bool = False


class ExternalRepoCodifyResponse(StrictContractModel):
    """Result of codifying and locking an external repo training pipeline."""

    repo_id: str = Field(min_length=1)
    pipeline_status: PipelineStatus
    codified_profile_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_files: tuple[str, ...] = ()
    spec: ExternalRepoMountSpec


class ExternalRepoValidateResponse(StrictContractModel):
    """Result of validating an external training repo mount specification."""

    repo_id: str = Field(min_length=1)
    mounted: bool
    valid: bool
    issues: tuple[str, ...] = ()


class ExternalRepoRunRequest(StrictContractModel):
    """Request to execute bounded generational training rounds on an external repo."""

    rounds: int = Field(default=1, ge=1, le=20)
    mock: bool = True
    provider: Literal["mock", "openai", "anthropic", "local_cli"] | None = None
    cli_agent: str | None = None
    model: str | None = None
    confirm_live: bool = False
    run_budget_usd: float = Field(default=0.0, ge=0.0)
    mock_delay_ms: int = Field(default=0, ge=0, le=2000)
    user_prompt: str = Field(default="", max_length=2000)
    stop_on_target: bool = True

    @field_validator("user_prompt")
    @classmethod
    def _check_user_prompt(cls, value: str) -> str:
        return _validate_user_prompt(value)


class ExternalRepoExportRequest(StrictContractModel):
    """Request to directly export the converged external repository baseline model."""

    export_format: ExportFormat = "native"
    mock: bool = True
    confirm_live: bool = False
    output_subdir: str | None = None

    @field_validator("output_subdir")
    @classmethod
    def _check_output_subdir(cls, value: str | None) -> str | None:
        return _validate_optional_export_subdir(value)


class ExternalRepoExportResponse(StrictContractModel):
    """Outcome of directly exporting converged external repository model artifacts."""

    repo_id: str = Field(min_length=1)
    track_id: TrackId
    commit_hash: str = Field(min_length=1)
    export_format: ExportFormat
    export_dir: str = Field(min_length=1)
    exported_files: tuple[str, ...] = ()
    manifest_sha256: Sha256Hex
    mock: bool
    notes: str = ""


class ExternalRepoHoldoutRequest(StrictContractModel):
    """Request to run isolated sealed holdout evaluation outside the optimization loop."""

    mock: bool = True
    confirm_live: bool = False


class ExternalRepoHoldoutResponse(StrictContractModel):
    """Outcome of isolated sealed holdout verification on the converged baseline model."""

    repo_id: str = Field(min_length=1)
    track_id: TrackId
    commit_hash: str = Field(min_length=1)
    metrics: ExternalTrainingMetrics
    veto_reasons: tuple[str, ...] = ()
    passed: bool
    report_path: str = Field(min_length=1)
    mock: bool
    notes: str = ""


class ExternalRepoRunResult(StrictContractModel):
    """Completed generational comparison loop result for an external training repo."""

    repo_id: str = Field(min_length=1)
    track_id: TrackId
    generations: tuple[GenerationComparisonResult, ...] = ()
    final_baseline_score: float
    final_baseline_commit: str = Field(min_length=1)
    target_reached: bool = False
    higher_is_better: bool = True
    hard_case_feedback: HardCaseFeedbackSummary | None = None


__all__ = [
    "ApiCostLedgerEntry",
    "ApiErrorDetail",
    "ApiResponse",
    "BaselineRecord",
    "CostSummaryResponse",
    "ExperimentDetailRecord",
    "ExportFormat",
    "ExternalRepoAnalyzeRequest",
    "ExternalRepoAnalyzeResponse",
    "ExternalRepoCodifyRequest",
    "ExternalRepoCodifyResponse",
    "ExternalRepoDeleteResponse",
    "ExternalRepoExportRequest",
    "ExternalRepoExportResponse",
    "ExternalRepoHoldoutRequest",
    "ExternalRepoHoldoutResponse",
    "ExternalRepoListResponse",
    "ExternalRepoRunRequest",
    "ExternalRepoRunResult",
    "ExternalRepoStatusItem",
    "ExternalRepoValidateRequest",
    "ExternalRepoValidateResponse",
    "HardCaseFeedbackItem",
    "HardCaseFeedbackSummary",
    "HealthResponse",
    "JobCreateResponse",
    "JobEventRecord",
    "JobEventType",
    "JobKind",
    "JobRecord",
    "JobStatus",
    "KnowledgeIngestRequest",
    "KnowledgeIngestResult",
    "KnowledgeSearchResponse",
    "KnowledgeStatsResponse",
    "ManifestVerifyRequest",
    "ManifestVerifyResponse",
    "MetaEvaluateRequest",
    "MetaHarnessResponse",
    "MetaProposeRequest",
    "MetaProposeResponse",
    "MetaRevisionRecord",
    "MetaStateResponse",
    "PaginatedResponse",
    "PaginationParams",
    "ParetoDashboardResponse",
    "ParetoFrontierGroup",
    "RuntimeEnvStatusResponse",
    "SystemConfigSummaryResponse",
    "TrackBaselineRequest",
    "TrackBaselineResult",
    "TrackAxisFileResponse",
    "TrackDetailResponse",
    "TrackExportRequest",
    "TrackExportResponse",
    "TrackListResponse",
    "TrackRunRequest",
    "TrackRunResult",
    "TrackRunRoundSummary",
]
