from __future__ import annotations

import copy
from pathlib import Path
from typing import Protocol

import pytest
from pydantic import ValidationError

from src.contracts import exceptions as exc_mod
from src.contracts.interfaces import (
    ApiRouterProtocol,
    CostStoreProtocol,
    DiffSanitizerProtocol,
    GenealogyParserProtocol,
    HardwareMonitorProtocol,
    HarnessRegistryProtocol,
    IslandRatchetProtocol,
    JudgeAdapterProtocol,
    KnowledgeRetrieverProtocol,
    LedgerProtocol,
    LedgerQueryProtocol,
    MetaEvolverProtocol,
    PatchEngineProtocol,
    PlannerProtocol,
    SandboxRunnerProtocol,
    SchedulerProtocol,
    TrackARunnerProtocol,
    TrackBRunnerProtocol,
)
from src.contracts.redactor import (
    REDACTED_PLACEHOLDER,
    contains_sensitive_data,
    redact_exception_message,
    redact_mapping,
    redact_text,
    redact_url,
)
from src.contracts.schemas.api import (
    ApiCostLedgerEntry,
    ApiErrorDetail,
    ApiResponse,
    BaselineRecord,
    CostSummaryResponse,
    ExperimentDetailRecord,
    HealthResponse,
    JobCreateResponse,
    JobEventRecord,
    JobRecord,
    KnowledgeIngestRequest,
    KnowledgeIngestResult,
    KnowledgeSearchResponse,
    KnowledgeStatsResponse,
    ManifestVerifyRequest,
    ManifestVerifyResponse,
    MetaEvaluateRequest,
    MetaHarnessResponse,
    MetaProposeRequest,
    MetaProposeResponse,
    MetaRevisionRecord,
    MetaStateResponse,
    PaginatedResponse,
    PaginationParams,
    ParetoDashboardResponse,
    ParetoFrontierGroup,
    RuntimeEnvStatusResponse,
    SystemConfigSummaryResponse,
    TrackBaselineRequest,
    TrackBaselineResult,
    TrackDetailResponse,
    TrackListResponse,
    TrackRunRequest,
    TrackRunResult,
    TrackRunRoundSummary,
)
from src.contracts.schemas.common import (
    ApiCostRecord,
    CanonicalTokenUsage,
    ReproQuadruple,
    StrictContractModel,
    TrackId,
)
from src.contracts.schemas.config import (
    EffectiveRunConfig,
    ExtrapolationBenchConfig,
    PricingConfig,
    SystemConfig,
    TrackScheduleConfig,
    load_effective_run_config,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
)
from src.contracts.schemas.eval_report import (
    EvalReport,
    ExperimentRecord,
    HardwareTelemetry,
    JudgeOutput,
    frontier_rank_key,
    is_better_frontier_candidate,
)
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
    SanitizedKnowledgeBatch,
)
from src.contracts.schemas.hypothesis import (
    EvolutionHypothesis,
    FailureSliceSummary,
    FileEditProposal,
    PatchApplyResult,
)
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    HarnessRevisionProposal,
    MetaRevisionDecision,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CONFIGS_DIR = _REPO_ROOT / "configs"
_HEX64_A = "a" * 64
_HEX64_B = "b" * 64


def _make_sample_eval_report(
    *,
    primary_score: float = 0.85,
    effective_fps: float = 24.0,
    peak_vram_mb: float = 1024.0,
    valid: bool = True,
    experiment_id: int | None = 1,
) -> EvalReport:
    return EvalReport(
        experiment_id=experiment_id,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        island_id="island-ci_mock_a-0",
        primary_score=primary_score,
        effective_fps=effective_fps,
        peak_vram_mb=peak_vram_mb,
        vram_scope="cpu_mock_zero",
        valid=valid,
        veto_reasons=() if valid else ("vram_exceeded",),
        error_buckets={"format": 1},
        applied_constraints_sha256=_HEX64_A,
        repro=ReproQuadruple(
            code_commit_hash="c" * 40,
            harness_commit_hash="d" * 40,
            eval_manifest_sha256=_HEX64_A,
            config_sha256=_HEX64_B,
        ),
    )


def test_eleven_domain_exceptions_inherit_from_rsi_base_error() -> None:
    expected_names = (
        "RsiBaseError",
        "PricingNotFoundError",
        "BudgetExceededError",
        "CloudEgressPrivacyError",
        "ReadOnlyViolationError",
        "IntegrityViolationError",
        "TemporalLeakageError",
        "MetaStateTransitionError",
        "MetaCooldownActiveError",
        "PatchValidationError",
        "SandboxExecutionError",
    )
    for name in expected_names:
        cls = getattr(exc_mod, name)
        assert issubclass(cls, exc_mod.RsiBaseError)
        assert issubclass(cls, Exception)
        instance = cls(f"error:{name}")
        assert str(instance) == f"error:{name}"


def test_redactor_masks_keys_urls_mappings_paths_and_exceptions() -> None:
    fake_openai_key = "sk-" + "proj-" + ("A1b2C3d4" * 3)
    fake_gh_token = "ghp_" + ("X9y8Z7w6" * 3)
    fake_pem = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----"
    fake_host_path = "/Users/" + "alice/secret/project"
    fake_email = "alice" + "@privatecorp.org"

    raw_text = (
        f"Authorization: Bearer {fake_openai_key} "
        f"token={fake_gh_token} path={fake_host_path} email={fake_email}\n{fake_pem}"
    )
    redacted = redact_text(raw_text)
    assert fake_openai_key not in redacted
    assert fake_gh_token not in redacted
    assert fake_host_path not in redacted
    assert fake_email not in redacted
    assert "PRIVATE KEY" not in redacted
    assert REDACTED_PLACEHOLDER in redacted

    findings = contains_sensitive_data(raw_text)
    assert len(findings) >= 4

    clean_text = "metrics summary: score=0.91 path=/workspace/out contact=bot@example.com"
    assert contains_sensitive_data(clean_text) == []

    secret_url = (
        "https://" + "user:superpass" + "@api.example.org/v1/chat?api_key=" + fake_openai_key
    )
    clean_url = redact_url(secret_url)
    assert "superpass" not in clean_url
    assert fake_openai_key not in clean_url
    assert REDACTED_PLACEHOLDER in clean_url

    nested = {
        "headers": {"Authorization": f"Bearer {fake_openai_key}", "x-api-key": fake_gh_token},
        "payload": {"note": f"at {fake_host_path}"},
        "safe_count": 3,
    }
    redacted_map = redact_mapping(nested)
    assert redacted_map["headers"] == {
        "Authorization": REDACTED_PLACEHOLDER,
        "x-api-key": REDACTED_PLACEHOLDER,
    }
    assert fake_host_path not in str(redacted_map["payload"])
    assert redacted_map["safe_count"] == 3

    err = RuntimeError(f"HTTP failure with key {fake_openai_key} at {secret_url}")
    err_msg = redact_exception_message(err)
    assert fake_openai_key not in err_msg
    assert "superpass" not in err_msg


def test_strict_contract_model_forbids_mutation_extras_and_non_finite_floats() -> None:
    class _SampleModel(StrictContractModel):
        value: float

    obj = _SampleModel(value=1.5)
    with pytest.raises(ValidationError):
        obj.value = 2.0
    with pytest.raises(ValidationError):
        _SampleModel(value=1.5, extra_field=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        _SampleModel(value=float("nan"))
    with pytest.raises(ValidationError):
        _SampleModel(value=float("inf"))


def test_common_schemas_validate_tokens_repro_and_cost_record() -> None:
    assert TrackId.TRACK_A.value == "track_a"
    assert TrackId.TRACK_B.value == "track_b"

    usage = CanonicalTokenUsage(
        uncached_input_tokens=100,
        cache_read_tokens=20,
        cache_write_tokens=10,
        output_tokens=50,
    )
    assert usage.uncached_input_tokens == 100

    with pytest.raises(ValidationError):
        CanonicalTokenUsage(uncached_input_tokens=-1, output_tokens=10)

    repro = ReproQuadruple(
        code_commit_hash="1" * 40,
        harness_commit_hash="2" * 40,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
    )
    assert len(repro.eval_manifest_sha256) == 64

    with pytest.raises(ValidationError):
        ReproQuadruple(
            code_commit_hash="1" * 40,
            harness_commit_hash="2" * 40,
            eval_manifest_sha256="NOT_HEX",
            config_sha256=_HEX64_B,
        )

    cost_rec = ApiCostRecord(
        model="mock-reasoning",
        provider="mock",
        utc_date="2026-01-15",
        usage=usage,
        cost_usd=0.012,
        usage_estimated=False,
    )
    assert cost_rec.cost_usd == pytest.approx(0.012)


def test_real_configs_load_and_validate_successfully() -> None:
    system = load_system_config(_CONFIGS_DIR / "system.yaml")
    pricing = load_pricing_config(_CONFIGS_DIR / "pricing.yaml")
    sched_a = load_track_schedule_config(_CONFIGS_DIR / "schedule_track_a.yaml")
    sched_b = load_track_schedule_config(_CONFIGS_DIR / "schedule_track_b.yaml")
    bench = load_extrapolation_bench_config(_CONFIGS_DIR / "extrapolation_bench.yaml")

    assert isinstance(system, SystemConfig)
    assert isinstance(pricing, PricingConfig)
    assert isinstance(sched_a, TrackScheduleConfig)
    assert isinstance(sched_b, TrackScheduleConfig)
    assert isinstance(bench, ExtrapolationBenchConfig)

    assert system.runtime_profile == "ci_mock"
    assert (
        system.eval_manifest_anchor_sha256 is None
        or len(system.eval_manifest_anchor_sha256) == 64
    )
    assert system.api_timeout_sec == pytest.approx(60.0)
    assert system.max_http_retries == 3
    assert system.max_schema_retries == 2
    assert system.default_max_output_tokens == 4096
    assert TrackId.TRACK_A in system.tracks
    assert TrackId.TRACK_B in system.tracks

    mock_r = pricing.get_model_pricing("mock-reasoning")
    mock_c = pricing.get_model_pricing("mock-coding")
    assert mock_r.input_usd_per_1m_tokens > 0.0
    assert mock_r.output_usd_per_1m_tokens > 0.0
    assert mock_c.input_usd_per_1m_tokens > 0.0
    assert mock_c.output_usd_per_1m_tokens > 0.0

    with pytest.raises(exc_mod.PricingNotFoundError):
        pricing.get_model_pricing("unregistered-model-xyz")

    assert sched_a.track_id == TrackId.TRACK_A
    assert sched_b.track_id == TrackId.TRACK_B
    assert len(sched_a.axes) == 3
    assert len(sched_b.axes) == 2
    for ax in sched_b.axes:
        assert "prompt" not in ax.axis_id.lower()
        assert "harness" not in ax.axis_id.lower()

    for bench_id, spec in bench.benchmarks.items():
        assert bench_id == spec.benchmark_id
        assert spec.max_vram_mb > 0.0
        assert spec.min_fps > 0.0


def test_system_config_cross_field_and_boundary_constraints() -> None:
    base_data = load_system_config(_CONFIGS_DIR / "system.yaml").model_dump()

    bad_anchor = copy.deepcopy(base_data)
    bad_anchor["eval_manifest_anchor_sha256"] = "ABCDEF"
    with pytest.raises(ValidationError):
        SystemConfig.model_validate(bad_anchor)

    bad_duration = copy.deepcopy(base_data)
    bad_duration["api_timeout_sec"] = 0.0
    with pytest.raises(ValidationError):
        SystemConfig.model_validate(bad_duration)

    bad_floor = copy.deepcopy(base_data)
    bad_floor["min_valid_rate_floor"] = 0.0
    with pytest.raises(ValidationError):
        SystemConfig.model_validate(bad_floor)

    bad_date = copy.deepcopy(base_data)
    bad_date["knowledge_cutoff_date"] = "2026-99-99"
    with pytest.raises(ValidationError):
        SystemConfig.model_validate(bad_date)

    # live_gpu requires min_trials >= 5 AND (len(eval_seeds) >= 2 or fixed_val_subset is True)
    live_bad_trials = copy.deepcopy(base_data)
    live_bad_trials["runtime_profile"] = "live_gpu"
    live_bad_trials["min_trials"] = 4
    with pytest.raises(ValidationError):
        SystemConfig.model_validate(live_bad_trials)

    live_bad_seeds = copy.deepcopy(base_data)
    live_bad_seeds["runtime_profile"] = "live_gpu"
    live_bad_seeds["min_trials"] = 5
    live_bad_seeds["eval_seeds"] = [42]
    live_bad_seeds["fixed_val_subset"] = False
    with pytest.raises(ValidationError):
        SystemConfig.model_validate(live_bad_seeds)

    live_ok = copy.deepcopy(base_data)
    live_ok["runtime_profile"] = "live_gpu"
    live_ok["min_trials"] = 5
    live_ok["eval_seeds"] = [42]
    live_ok["fixed_val_subset"] = True
    validated = SystemConfig.model_validate(live_ok)
    assert validated.min_trials == 5


def test_effective_run_config_hash_is_canonical_and_excludes_pricing() -> None:
    eff_a1 = load_effective_run_config(_CONFIGS_DIR, TrackId.TRACK_A)
    eff_a2 = load_effective_run_config(_CONFIGS_DIR, TrackId.TRACK_A)
    eff_b = load_effective_run_config(_CONFIGS_DIR, TrackId.TRACK_B)

    sha_a1 = eff_a1.compute_config_sha256()
    sha_a2 = eff_a2.compute_config_sha256()
    sha_b = eff_b.compute_config_sha256()

    assert len(sha_a1) == 64
    assert sha_a1 == sha_a2
    assert sha_a1 != sha_b

    # Mutating system parameter alters config SHA256
    mutated_sys = eff_a1.system.model_copy(update={"slope_epsilon": 0.01})
    eff_mutated = EffectiveRunConfig(
        system=mutated_sys,
        active_track=eff_a1.active_track,
        track_schedule=eff_a1.track_schedule,
        extrapolation_bench=eff_a1.extrapolation_bench,
    )
    assert eff_mutated.compute_config_sha256() != sha_a1

    # Mismatched active_track vs track_schedule must fail validation
    with pytest.raises(ValidationError):
        EffectiveRunConfig(
            system=eff_a1.system,
            active_track=TrackId.TRACK_A,
            track_schedule=eff_b.track_schedule,
            extrapolation_bench=eff_a1.extrapolation_bench,
        )


def test_benchmark_id_pattern_rejects_invalid_characters() -> None:
    bench_cfg = load_extrapolation_bench_config(_CONFIGS_DIR / "extrapolation_bench.yaml")
    bench_data = bench_cfg.model_dump()
    bad_spec = copy.deepcopy(next(iter(bench_data["benchmarks"].values())))
    bad_spec["benchmark_id"] = "Bad-Bench!"
    with pytest.raises(ValidationError):
        ExtrapolationBenchConfig.model_validate({"benchmarks": {"Bad-Bench!": bad_spec}})


def test_eval_report_frontier_rank_key_and_candidate_comparison() -> None:
    r_inc = _make_sample_eval_report(
        primary_score=0.80, effective_fps=20.0, peak_vram_mb=1000.0, valid=True, experiment_id=10
    )
    assert frontier_rank_key(r_inc, 10) == (0.80, 20.0, -1000.0, -10)

    # Higher primary_score wins
    r_better_score = _make_sample_eval_report(
        primary_score=0.81, effective_fps=10.0, peak_vram_mb=2000.0, valid=True, experiment_id=99
    )
    assert is_better_frontier_candidate(r_better_score, 99, r_inc, 10) is True

    # Equal primary_score -> higher FPS wins
    r_better_fps = _make_sample_eval_report(
        primary_score=0.80, effective_fps=25.0, peak_vram_mb=1500.0, valid=True, experiment_id=99
    )
    assert is_better_frontier_candidate(r_better_fps, 99, r_inc, 10) is True

    # Equal score & FPS -> lower VRAM wins
    r_lower_vram = _make_sample_eval_report(
        primary_score=0.80, effective_fps=20.0, peak_vram_mb=900.0, valid=True, experiment_id=99
    )
    assert is_better_frontier_candidate(r_lower_vram, 99, r_inc, 10) is True

    # Equal score, FPS, VRAM -> smaller experiment_id wins
    r_earlier_id = _make_sample_eval_report(
        primary_score=0.80, effective_fps=20.0, peak_vram_mb=1000.0, valid=True, experiment_id=5
    )
    assert is_better_frontier_candidate(r_earlier_id, 5, r_inc, 10) is True
    assert is_better_frontier_candidate(r_inc, 15, r_inc, 10) is False

    # Invalid candidate never beats valid incumbent; valid candidate beats invalid incumbent
    r_invalid = _make_sample_eval_report(
        primary_score=0.99, effective_fps=99.0, peak_vram_mb=1.0, valid=False, experiment_id=1
    )
    assert is_better_frontier_candidate(r_invalid, 1, r_inc, 10) is False
    assert is_better_frontier_candidate(r_inc, 10, r_invalid, 1) is True
    assert is_better_frontier_candidate(r_invalid, 1, r_invalid, 2) is False


def test_knowledge_hypothesis_and_meta_review_schemas() -> None:
    node = PaperGenealogyNode(
        node_id="node_1",
        title="Sparse Attention Tuning",
        published_date=None,
        track_id=TrackId.TRACK_A,
        architecture_dim="grouped-query attention",
        objective_dim="token-level cross entropy",
        data_dim="hard-case replay",
        training_dim="cosine lr warmup",
        inference_dim="int8 kv cache",
        failure_modes_addressed=("json_format_error",),
    )
    assert node.published_date is None

    triplet = EvolutionDiffTriplet(
        triplet_id="trip_1",
        parent_node_id="node_0",
        child_node_id="node_1",
        track_id=TrackId.TRACK_A,
        axis_hint="infra",
        problem_slice="long_context_timeout",
        mechanism_delta="quantize kv cache to int8",
        expected_tradeoff="+fps, minimal score drop",
        published_date="2025-06-01",
    )
    batch = SanitizedKnowledgeBatch(
        nodes=(node,),
        triplets=(triplet,),
        cutoff_date="2026-01-01",
        quarantined_post_cutoff_count=1,
    )
    assert batch.quarantined_post_cutoff_count == 1

    slice_summary = FailureSliceSummary(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        total_samples=20,
        error_buckets={"schema_mismatch": 4},
        avg_primary_score=0.75,
    )
    hyp = EvolutionHypothesis(
        hypothesis_id="hyp_1",
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        axis_id="infra",
        parent_commit="e" * 40,
        summary="Enable int8 kv cache",
        expected_primary_delta=0.02,
        edit=FileEditProposal(
            target_file="tracks/track_a_llm/infra_config.py",
            evolve_block_content="QUANT_BITS = 8\n",
            rationale="Reduce memory bandwidth pressure",
        ),
        cited_triplet_ids=("trip_1",),
    )
    patch_res = PatchApplyResult(
        applied=True,
        target_file=hyp.edit.target_file,
        new_commit_hash="f" * 40,
    )
    assert slice_summary.total_samples == 20
    assert patch_res.applied is True

    telemetry = HardwareTelemetry(
        peak_vram_mb=512.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.25,
        effective_fps=40.0,
        exit_code=0,
        sample_count=10,
    )
    judge_out = JudgeOutput(
        primary_score=0.9,
        sample_count=10,
        error_buckets={"none": 10},
        applied_constraints_sha256=_HEX64_A,
        sample_ids=("s1", "s2"),
    )
    exp_rec = ExperimentRecord(
        experiment_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        island_id="island-ci_mock_a-0",
        axis_id="infra",
        code_commit_hash="a" * 40,
        harness_commit_hash="b" * 40,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
        primary_score=0.9,
        effective_fps=40.0,
        peak_vram_mb=512.0,
        vram_scope="cpu_mock_zero",
        valid=True,
        ab_arm="none",
        created_utc="2026-01-15T00:00:00Z",
    )
    assert telemetry.sample_count == judge_out.sample_count == 10
    assert exp_rec.valid is True

    fsm = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="IDLE",
        active_harness_commit="a" * 40,
        benchmark_axis_cursors={"ci_mock_a": 0},
    )
    proposal = HarnessRevisionProposal(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        file_updates={"harnesses/track_a_llm/system_prompt.md": "Updated prompt"},
        rationale="Improve error analysis focus",
    )
    decision = MetaRevisionDecision(
        revision_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        decision="ACCEPT_MERGE",
        k_base=0.01,
        k_cand=0.03,
        delta_k=0.02,
        r_valid=1.0,
        common_prefix_n=2,
        new_status="IDLE",
        new_active_harness_commit="b" * 40,
        consecutive_rollbacks=0,
        cooldown_remaining=0,
    )
    assert fsm.status == "IDLE"
    assert proposal.track_id == TrackId.TRACK_A
    assert decision.decision == "ACCEPT_MERGE"


def test_l0_protocols_are_protocol_subclasses() -> None:
    protocols = (
        ApiRouterProtocol,
        HarnessRegistryProtocol,
        PlannerProtocol,
        MetaEvolverProtocol,
        GenealogyParserProtocol,
        DiffSanitizerProtocol,
        KnowledgeRetrieverProtocol,
        PatchEngineProtocol,
        IslandRatchetProtocol,
        SchedulerProtocol,
        TrackARunnerProtocol,
        TrackBRunnerProtocol,
        CostStoreProtocol,
        HardwareMonitorProtocol,
        SandboxRunnerProtocol,
        JudgeAdapterProtocol,
        LedgerProtocol,
        LedgerQueryProtocol,
    )
    for proto in protocols:
        assert issubclass(proto, Protocol)


def test_l0_api_contracts_envelope_domains_and_validation() -> None:
    err_detail = ApiErrorDetail(
        code="BAD_REQUEST",
        message="Invalid parameter",
        details={"field": "limit"},
    )
    ok_resp = ApiResponse[HealthResponse](
        request_id="req-1",
        ok=True,
        data=HealthResponse(
            status="ok",
            version="0.1.0",
            runtime_profile="ci_mock",
            sandbox_mode="subprocess_pgroup",
            auth_enabled=False,
            docs_enabled=False,
            timestamp_utc="2026-01-15T00:00:00Z",
        ),
        error=None,
        timestamp_utc="2026-01-15T00:00:00Z",
    )
    assert ok_resp.ok is True
    assert ok_resp.data is not None and ok_resp.data.status == "ok"
    with pytest.raises(ValidationError):
        ok_resp.ok = False
    with pytest.raises(ValidationError):
        ApiResponse[dict[str, object]](
            request_id="req-2",
            ok=True,
            data={"x": float("nan")},
            error=None,
            timestamp_utc="2026-01-15T00:00:00Z",
        )
    with pytest.raises(ValidationError):
        ApiResponse[HealthResponse](
            request_id="req-3",
            ok=False,
            data=None,
            error=None,
            timestamp_utc="2026-01-15T00:00:00Z",
        )
    err_resp = ApiResponse[HealthResponse](
        request_id="req-4",
        ok=False,
        data=None,
        error=err_detail,
        timestamp_utc="2026-01-15T00:00:00Z",
    )
    assert err_resp.error is not None and err_resp.error.code == "BAD_REQUEST"

    # Pagination bounds (limit 1..200, offset >= 0)
    pg = PaginationParams()
    assert pg.limit == 50 and pg.offset == 0
    with pytest.raises(ValidationError):
        PaginationParams(limit=0)
    with pytest.raises(ValidationError):
        PaginationParams(limit=201)
    with pytest.raises(ValidationError):
        PaginationParams(offset=-1)

    paged = PaginatedResponse[int](items=(1, 2), total=2, limit=50, offset=0)
    assert paged.total == 2

    # mock_delay_ms (0..2000), confirm_live, run_budget_usd
    ingest_req = KnowledgeIngestRequest(drop_post_cutoff=True, mock_delay_ms=250)
    assert ingest_req.mock_delay_ms == 250
    with pytest.raises(ValidationError):
        KnowledgeIngestRequest(mock_delay_ms=2001)

    base_req = TrackBaselineRequest(
        benchmark_id="ci_mock_a",
        mock=False,
        confirm_live=True,
        run_budget_usd=1.5,
        mock_delay_ms=100,
    )
    assert base_req.confirm_live is True and base_req.run_budget_usd == 1.5
    with pytest.raises(ValidationError):
        TrackBaselineRequest(benchmark_id="ci_mock_a", run_budget_usd=-0.1)
    with pytest.raises(ValidationError):
        TrackBaselineRequest(benchmark_id="ci_mock_a", mock_delay_ms=2500)

    run_req = TrackRunRequest(
        benchmark_id="ci_mock_a",
        rounds=2,
        mock=True,
        confirm_live=False,
        run_budget_usd=0.0,
        mock_delay_ms=2000,
    )
    assert run_req.rounds == 2
    with pytest.raises(ValidationError):
        TrackRunRequest(benchmark_id="ci_mock_a", mock_delay_ms=-1)

    # Smoke-construct remaining domain models
    sys_cfg = load_system_config(_CONFIGS_DIR / "system.yaml")
    pricing_cfg = load_pricing_config(_CONFIGS_DIR / "pricing.yaml")
    sched_a = load_track_schedule_config(_CONFIGS_DIR / "schedule_track_a.yaml")
    bench_cfg = load_extrapolation_bench_config(_CONFIGS_DIR / "extrapolation_bench.yaml")

    cfg_summary = SystemConfigSummaryResponse(
        runtime_profile=sys_cfg.runtime_profile,
        sandbox_mode=sys_cfg.sandbox_mode,
        knowledge_cutoff_date=sys_cfg.knowledge_cutoff_date,
        daily_budget_usd=sys_cfg.daily_budget_usd,
        run_budget_usd=sys_cfg.run_budget_usd,
        max_cli_calls_per_run=sys_cfg.max_cli_calls_per_run,
        min_trials=sys_cfg.min_trials,
        max_consecutive_rollbacks=sys_cfg.max_consecutive_rollbacks,
        cooldown_cycles=sys_cfg.cooldown_cycles,
        slope_epsilon=sys_cfg.slope_epsilon,
        min_valid_rate_floor=sys_cfg.min_valid_rate_floor,
        eval_seeds=sys_cfg.eval_seeds,
        fixed_val_subset=sys_cfg.fixed_val_subset,
        eval_manifest_path=sys_cfg.eval_manifest_path,
        eval_manifest_anchor_sha256=sys_cfg.eval_manifest_anchor_sha256,
        tracks=sys_cfg.tracks,
        benchmarks=bench_cfg.benchmarks,
        available_models=pricing_cfg.models,
        local_cli_agents=tuple(sys_cfg.local_cli_agents.keys()),
    )
    assert TrackId.TRACK_A in cfg_summary.tracks

    env_status = RuntimeEnvStatusResponse(
        provider="mock",
        local_cli_agent="agy",
        openai_api_key_configured=False,
        anthropic_api_key_configured=False,
        api_base_url_configured=False,
        api_token_configured=False,
        sandbox_mode="subprocess_pgroup",
        runtime_profile="ci_mock",
    )
    assert env_status.provider == "mock"

    m_req = ManifestVerifyRequest(check_only=True)
    m_res = ManifestVerifyResponse(
        verified=True,
        manifest_path=sys_cfg.eval_manifest_path,
        anchor_sha256=sys_cfg.eval_manifest_anchor_sha256,
    )
    assert m_req.check_only and m_res.verified

    k_res = KnowledgeIngestResult(
        ingested_nodes=1,
        ingested_triplets=1,
        quarantined_post_cutoff_count=0,
        cutoff_date="2026-01-01",
    )
    k_search = KnowledgeSearchResponse(query="lora", triplets=(), total=0, limit=50, offset=0)
    k_stats = KnowledgeStatsResponse(db_exists=True, total_triplets=1)
    assert k_res.ingested_nodes == 1 and k_search.limit == 50 and k_stats.db_exists

    fsm = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="IDLE",
        active_harness_commit="a" * 40,
    )
    t_detail = TrackDetailResponse(
        spec=sys_cfg.tracks[TrackId.TRACK_A],
        schedule=sched_a,
        benchmarks=(bench_cfg.benchmarks["ci_mock_a"],),
        fsm_state=fsm,
    )
    t_list = TrackListResponse(tracks=(t_detail,))
    sample_rep = _make_sample_eval_report()
    b_res = TrackBaselineResult(
        baseline_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="llm_baseline_runner",
        report=sample_rep,
    )
    r_res = TrackRunResult(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        island_id="island-0",
        rounds=(
            TrackRunRoundSummary(
                round=1,
                experiment_id=1,
                valid=True,
                primary_score=0.9,
                effective_fps=20.0,
                peak_vram_mb=512.0,
                code_commit_hash="c" * 40,
            ),
        ),
    )
    assert len(t_list.tracks) == 1 and b_res.baseline_id == 1 and len(r_res.rounds) == 1

    exp_detail = ExperimentDetailRecord(
        experiment_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        island_id="island-0",
        axis_id="infra",
        code_commit_hash="a" * 40,
        harness_commit_hash="b" * 40,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
        primary_score=0.9,
        effective_fps=20.0,
        peak_vram_mb=512.0,
        vram_scope="cpu_mock_zero",
        valid=True,
        applied_constraints_sha256=_HEX64_A,
        created_utc="2026-01-15T00:00:00Z",
        is_frontier=True,
    )
    base_rec = BaselineRecord(
        baseline_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="llm_baseline_runner",
        code_commit_hash="a" * 40,
        harness_commit_hash="b" * 40,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
        primary_score=0.7,
        effective_fps=15.0,
        peak_vram_mb=512.0,
        vram_scope="cpu_mock_zero",
        valid=True,
        applied_constraints_sha256=_HEX64_A,
        created_utc="2026-01-15T00:00:00Z",
    )
    meta_rec = MetaRevisionRecord(
        revision_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        decision="ACCEPT_MERGE",
        k_base=0.01,
        k_cand=0.03,
        delta_k=0.02,
        r_valid=1.0,
        common_prefix_n=2,
        new_status="IDLE",
        new_active_harness_commit="b" * 40,
        consecutive_rollbacks=0,
        cooldown_remaining=0,
        created_utc="2026-01-15T00:00:00Z",
    )
    cost_entry = ApiCostLedgerEntry(
        id=1,
        model="mock-coding",
        provider="mock",
        utc_date="2026-01-15",
        uncached_input_tokens=100,
        cache_read_tokens=0,
        cache_write_tokens=0,
        output_tokens=50,
        cost_usd=0.001,
        usage_estimated=False,
        call_kind="planner",
        created_utc="2026-01-15T00:00:00Z",
    )
    pareto_dash = ParetoDashboardResponse(
        groups=(
            ParetoFrontierGroup(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                frontier_experiments=(),
                total_experiments=1,
                valid_experiments=1,
            ),
        ),
        markdown="# Pareto Frontier Dashboard",
    )
    cost_sum = CostSummaryResponse(
        total_cost_usd=0.001,
        today_utc="2026-01-15",
        today_cost_usd=0.001,
        daily_budget_usd=10.0,
        entries=(cost_entry,),
        total=1,
        limit=50,
        offset=0,
    )
    assert exp_detail.is_frontier and base_rec.baseline_id == 1 and meta_rec.revision_id == 1
    assert len(pareto_dash.groups) == 1 and cost_sum.total == 1

    m_state = MetaStateResponse(states={TrackId.TRACK_A: fsm})
    m_prop = MetaProposeRequest(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        file_updates={"harnesses/track_a_llm/system_prompt.md": "Updated"},
        rationale="Refine prompt",
    )
    m_prop_res = MetaProposeResponse(
        revision_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        fsm_state=fsm,
    )
    m_eval = MetaEvaluateRequest(track_id=TrackId.TRACK_A, benchmark_id="ci_mock_a")
    m_harn = MetaHarnessResponse(
        track_id=TrackId.TRACK_A,
        ref="active",
        files={"harnesses/track_a_llm/system_prompt.md": "Prompt"},
    )
    assert TrackId.TRACK_A in m_state.states and m_prop.track_id == TrackId.TRACK_A
    assert m_prop_res.revision_id == 1 and m_eval.benchmark_id == "ci_mock_a"
    assert m_harn.ref == "active"

    j_create = JobCreateResponse(
        job_id="job-1",
        kind="track_run",
        status="queued",
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        created_utc="2026-01-15T00:00:00Z",
    )
    j_rec = JobRecord(
        job_id="job-1",
        kind="track_run",
        status="succeeded",
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        progress=1.0,
        created_utc="2026-01-15T00:00:00Z",
    )
    j_evt = JobEventRecord(
        event_id=1,
        job_id="job-1",
        event_type="succeeded",
        payload={"experiment_id": 1},
        created_utc="2026-01-15T00:00:00Z",
    )
    assert j_create.status == "queued" and j_rec.progress == 1.0 and j_evt.event_id == 1


def test_batch1_l0_hardening_nan_dotenv_dates_redos_and_exclusivity(tmp_path: Path) -> None:
    """Verify Batch 1 L0 hardening: DEF-030, DEF-034, DEF-041."""
    from src.contracts.schemas.config import AxisSpec, parse_dotenv_file
    from src.contracts.schemas.external_repo import (
        ExternalOutputParserSpec,
        ExternalRepoMountSpec,
        ExternalTrainingMetrics,
        GenerationComparisonResult,
    )

    # DEF-030: nested BaseModel untyped dicts must reject NaN/Inf
    with pytest.raises(ValidationError):
        JobRecord(
            job_id="job-nan",
            kind="track_run",
            status="succeeded",
            result_payload={"score": float("nan")},
            created_utc="2026-01-15T00:00:00Z",
        )
    with pytest.raises(ValidationError):
        JobEventRecord(
            event_id=2,
            job_id="job-inf",
            event_type="progress",
            payload={"nested": [float("inf")]},
            created_utc="2026-01-15T00:00:00Z",
        )

    # DEF-034: parse_dotenv_file handles quoted values with inline comments and export\t
    env_file = tmp_path / ".env"
    env_file.write_text(
        'RSI_SANDBOX_MODE="subprocess_pgroup" # inline comment\n'
        "export\tRSI_RUNTIME_PROFILE='ci_mock' # single quote\n"
        "PLAIN_VAL=hello # trailing\n",
        encoding="utf-8",
    )
    parsed_env = parse_dotenv_file(env_file)
    assert parsed_env["RSI_SANDBOX_MODE"] == "subprocess_pgroup"
    assert parsed_env["RSI_RUNTIME_PROFILE"] == "ci_mock"
    assert parsed_env["PLAIN_VAL"] == "hello"

    # DEF-041: invalid calendar dates rejected
    with pytest.raises(ValidationError):
        KnowledgeIngestRequest(cutoff_date="2025-02-30")
    with pytest.raises(ValidationError):
        ApiCostLedgerEntry(
            id=1,
            model="mock-reasoning",
            provider="mock",
            utc_date="2026-02-31",
            uncached_input_tokens=1,
            cache_read_tokens=0,
            cache_write_tokens=0,
            output_tokens=1,
            cost_usd=0.0,
            usage_estimated=False,
            call_kind="planner",
            created_utc="2026-01-01T00:00:00Z",
        )

    # DEF-041: ReDoS nested {m,n} and nested groups rejected
    with pytest.raises(ValidationError):
        ExternalOutputParserSpec(
            format="regex_log",
            source="train_log",
            regex_patterns={"primary_score": r"(a+){1,100}(\d+)"},
        )
    with pytest.raises(ValidationError):
        ExternalOutputParserSpec(
            format="regex_log",
            source="train_log",
            regex_patterns={"primary_score": r"((a)+)+(\d+)"},
        )

    # DEF-041: unsafe git_ref, drive-prefixed path, Track B prompt file, and promoted+rolled_back
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_ref",
            track_id=TrackId.TRACK_B,
            display_name="Bad Ref",
            local_path="workspace/r",
            git_ref="main~1",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(axis_id="data_and_training", description="d", mutable_files=("t.py",)),
            ),
        )
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_track_b_file",
            track_id=TrackId.TRACK_B,
            display_name="Bad File",
            local_path="workspace/r",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(
                    axis_id="data_and_training",
                    description="d",
                    mutable_files=("prompts/system_prompt.md",),
                ),
            ),
        )
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_drive",
            track_id=TrackId.TRACK_B,
            display_name="Bad Drive",
            local_path="workspace/r",
            export_output_subdir="C:out",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(axis_id="data_and_training", description="d", mutable_files=("t.py",)),
            ),
        )
    with pytest.raises(ValidationError):
        TrackRunRoundSummary(
            round=1,
            experiment_id=1,
            valid=True,
            primary_score=0.8,
            effective_fps=10.0,
            peak_vram_mb=100.0,
            code_commit_hash="a" * 40,
            promoted=True,
            rolled_back=True,
        )
    with pytest.raises(ValidationError):
        GenerationComparisonResult(
            generation=1,
            repo_id="r",
            track_id=TrackId.TRACK_B,
            axis_id="data_and_training",
            baseline_score=0.5,
            candidate_score=0.6,
            score_delta=0.1,
            promoted=True,
            rolled_back=True,
            commit_hash="a" * 40,
            metrics=ExternalTrainingMetrics(primary_score=0.6),
        )
