"""Comprehensive M1-M18 boundary, failure-mode, and config-sensitivity test matrix."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest

from src.contracts.exceptions import (
    BudgetExceededError,
    CloudEgressPrivacyError,
    IntegrityViolationError,
    MetaCooldownActiveError,
    MetaStateTransitionError,
    PatchValidationError,
    ReadOnlyViolationError,
    RsiBaseError,
    TemporalLeakageError,
)
from src.contracts.schemas.common import ApiCostRecord, ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    BenchmarkSpec,
    EffectiveRunConfig,
    ExtrapolationBenchConfig,
    ModelPricing,
    PricingConfig,
    SystemConfig,
    TrackScheduleConfig,
    TrackSpec,
    load_effective_run_config,
    load_pricing_config,
    load_track_schedule_config,
)
from src.contracts.schemas.eval_report import (
    EvalReport,
    ExperimentRecord,
    HardwareTelemetry,
    frontier_rank_key,
    is_better_frontier_candidate,
)
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet, PaperGenealogyNode
from src.contracts.schemas.hypothesis import FailureSliceSummary, FileEditProposal
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    HarnessRevisionProposal,
    MetaRevisionDecision,
)
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.retriever import KnowledgeRetriever
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import PatchEngine
from src.orchestrator.scheduler import OrchestratorScheduler
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.outer.planner import CloudPlanner
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import (
    SandboxRunner,
    compute_eval_manifest,
    verify_eval_manifest,
    write_eval_manifest,
)

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
CONFIGS_DIR: Path = REPO_ROOT / "configs"
SHA_ZERO: str = "0" * 64
SHA_ONE: str = "1" * 64


# ---------------------------------------------------------------------------
# Shared test helpers (pure test fixtures, no literal secrets or host paths)
# ---------------------------------------------------------------------------


def _make_system_config(**overrides: Any) -> SystemConfig:
    tracks: dict[TrackId, TrackSpec] = {
        TrackId.TRACK_A: TrackSpec(
            track_id=TrackId.TRACK_A,
            track_dir="tracks/track_a_llm",
            runner_module="tracks.track_a_llm.runner",
            harness_dir="harnesses/track_a_llm",
            judge_module="eval_readonly.judges.track_a_judge",
            baseline_runner_module="eval_readonly.baselines.llm_baseline_runner",
            schedule_path="configs/schedule_track_a.yaml",
        ),
        TrackId.TRACK_B: TrackSpec(
            track_id=TrackId.TRACK_B,
            track_dir="tracks/track_b_vision",
            runner_module="tracks.track_b_vision.runner",
            harness_dir="harnesses/track_b_vision",
            judge_module="eval_readonly.judges.track_b_judge",
            baseline_runner_module="eval_readonly.baselines.vision_baseline_runner",
            schedule_path="configs/schedule_track_b.yaml",
        ),
    }
    base: dict[str, Any] = {
        "runtime_profile": "ci_mock",
        "sandbox_mode": "subprocess_pgroup",
        "workspace_root": "workspace",
        "ledger_db_path": "workspace/ledger.sqlite",
        "eval_manifest_path": "eval_readonly/integrity_manifest.sha256",
        "eval_manifest_anchor_sha256": None,
        "api_timeout_sec": 10.0,
        "max_http_retries": 2,
        "max_schema_retries": 1,
        "default_max_output_tokens": 100,
        "daily_budget_usd": 10.0,
        "run_budget_usd": 2.0,
        "judge_timeout_sec": 30.0,
        "sandbox_train_timeout_sec": 60.0,
        "sandbox_infer_timeout_sec": 60.0,
        "hardware_poll_interval_sec": 0.05,
        "max_predictions_bytes": 20 * 1024 * 1024,
        "min_trials": 2,
        "max_consecutive_rollbacks": 3,
        "cooldown_cycles": 2,
        "slope_epsilon": 0.005,
        "min_valid_rate_floor": 0.6,
        "eval_seeds": (42, 1337),
        "fixed_val_subset": True,
        "knowledge_cutoff_date": "2026-01-01",
        "tracks": tracks,
    }
    base.update(overrides)
    return SystemConfig(**base)


def _make_pricing_config() -> PricingConfig:
    return PricingConfig(
        models={
            "test-openai": ModelPricing(
                provider="openai",
                input_usd_per_1m_tokens=1_000.0,
                cache_read_usd_per_1m_tokens=100.0,
                cache_write_usd_per_1m_tokens=1_000.0,
                output_usd_per_1m_tokens=2_000.0,
            ),
            "mock-coding": ModelPricing(
                provider="mock",
                input_usd_per_1m_tokens=0.30,
                cache_read_usd_per_1m_tokens=0.03,
                cache_write_usd_per_1m_tokens=0.375,
                output_usd_per_1m_tokens=1.20,
            ),
        }
    )


class _RecordingCostStore:
    def __init__(self, initial_daily: float = 0.0, bump_on_record: float = 0.0) -> None:
        self.daily_total: float = initial_daily
        self.bump_on_record: float = bump_on_record
        self.records: list[ApiCostRecord] = []
        self.daily_queries: int = 0

    def get_daily_cost(self, utc_date: str) -> float:
        assert len(utc_date) == 10
        self.daily_queries += 1
        return self.daily_total

    def record_api_cost(self, record: ApiCostRecord) -> None:
        self.records.append(record)
        self.daily_total += record.cost_usd + self.bump_on_record


def _init_git_repo(repo_dir: Path) -> str:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "config", "user.name", "rsi-qa"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "rsi-qa@users.noreply.github.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "commit", "--allow-empty", "-m", "initial"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _create_source_harness_repo(root: Path) -> None:
    (root / "harnesses" / "shared").mkdir(parents=True, exist_ok=True)
    (root / "harnesses" / "track_a_llm" / "skills").mkdir(parents=True, exist_ok=True)
    (root / "harnesses" / "track_b_vision" / "skills").mkdir(parents=True, exist_ok=True)
    (root / "harnesses" / "shared" / "constitution.md").write_text(
        "Follow strict schema.\n", encoding="utf-8", newline="\n"
    )
    (root / "harnesses" / "track_a_llm" / "system_prompt.md").write_text(
        "Track A base prompt.\n", encoding="utf-8", newline="\n"
    )
    (root / "harnesses" / "track_b_vision" / "system_prompt.md").write_text(
        "Track B base prompt.\n", encoding="utf-8", newline="\n"
    )


def _create_source_track_repo(root: Path) -> None:
    (root / "tracks" / "track_a_llm").mkdir(parents=True, exist_ok=True)
    (root / "tracks" / "track_b_vision").mkdir(parents=True, exist_ok=True)
    (root / "tracks" / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (root / "tracks" / "track_a_llm" / "__init__.py").write_text(
        "", encoding="utf-8", newline="\n"
    )
    (root / "tracks" / "track_a_llm" / "infra_config.py").write_text(
        "# Track A\n# EVOLVE-BLOCK-START\nALPHA = 1\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / "tracks" / "track_b_vision" / "__init__.py").write_text(
        "", encoding="utf-8", newline="\n"
    )
    (root / "tracks" / "track_b_vision" / "data_augment.py").write_text(
        "# Track B\n# EVOLVE-BLOCK-START\nBETA = 1\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
        newline="\n",
    )


def _make_eval_report(
    *,
    track_id: TrackId = TrackId.TRACK_A,
    benchmark_id: str = "ci_mock_a",
    island_id: str = "island-0",
    primary_score: float = 0.5,
    effective_fps: float = 20.0,
    peak_vram_mb: float = 128.0,
    valid: bool = True,
    ab_arm: str = "none",
    meta_revision_id: int | None = None,
    code_commit_hash: str = "c" * 40,
    harness_commit_hash: str = "h" * 40,
) -> EvalReport:
    return EvalReport(
        track_id=track_id,
        benchmark_id=benchmark_id,
        island_id=island_id,
        primary_score=primary_score,
        effective_fps=effective_fps,
        peak_vram_mb=peak_vram_mb,
        vram_scope="cpu_mock_zero",
        valid=valid,
        veto_reasons=() if valid else ("vram_exceeded",),
        error_buckets={"other": 1},
        applied_constraints_sha256=SHA_ZERO,
        repro=ReproQuadruple(
            code_commit_hash=code_commit_hash,
            harness_commit_hash=harness_commit_hash,
            eval_manifest_sha256=SHA_ONE,
            config_sha256=SHA_ZERO,
        ),
        ab_arm=ab_arm,  # type: ignore[arg-type]
        meta_revision_id=meta_revision_id,
    )


def _build_dynamic_privacy_samples() -> list[tuple[str, str]]:
    """Construct all privacy & truth counterexample classes dynamically at runtime."""
    openai_key = "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUvWx"
    github_tok = "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2"
    aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
    pem_line = "-----BEGIN " + "RSA PRIVATE KEY-----"
    private_ip = ".".join(["192", "168", "10", "42"])
    rfc10_ip = ".".join(["10", "20", "30", "40"])
    loopback_proxy = "http://" + ".".join(["127", "0", "0", "1"]) + ":8080"
    unix_home = "/home/" + "alice/secret_notes.txt"
    sep = chr(92)
    win_path = "C:" + sep + sep.join(["Users", "alice", "secret.txt"])
    personal_email = "alice.dev" + "@" + "privatecorp.org"
    cn_phone = "138" + "1234" + "5678"
    wx_id = "wxid_" + "abcd1234ef"
    return [
        ("api_key_openai", openai_key),
        ("api_key_gh", github_tok),
        ("api_key_aws", aws_key),
        ("pem_key", pem_line),
        ("private_ip_192", f"endpoint={private_ip}"),
        ("private_ip_10", f"endpoint={rfc10_ip}"),
        ("loopback_proxy", f"proxy={loopback_proxy}"),
        ("host_path_unix", f"file={unix_home}"),
        ("host_path_win", f"file={win_path}"),
        ("non_whitelisted_email", f"contact {personal_email}"),
        ("cn_mobile", f"tel={cn_phone}"),
        ("wechat_id", f"acct={wx_id}"),
        ("raw_ground_truth", "leak ground_" + "truth field"),
        ("truth_jsonl", "read ood_" + "truth.jsonl"),
        ("readonly_dataset_path", "eval_readonly/" + "datasets/ci_mock_inputs.jsonl"),
        ("image_binary_uri", "data:image/png;base64," + "AAAA"),
        ("nul_byte", "bad\x00data"),
    ]


# ===========================================================================
# 1. R-M1-COST (M1: ApiRouter)
# ===========================================================================


def test_m1_preflight_formula_and_schema_retry_fuse() -> None:
    """Pre-flight fuse uses (len(bytes)+1)//2 + max_output_tokens on schema retries."""
    pricing = _make_pricing_config()
    model_p = pricing.get_model_pricing("test-openai")
    captured_len: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_len.append(len(request.content))
        # Valid JSON outer envelope, invalid inner text triggers schema retry after billing
        return httpx.Response(
            200,
            content=b'{"choices":[{"message":{"content":"not-json"}}]}',
        )

    transport = httpx.MockTransport(handler)
    # Probe payload length with generous budget first to compute exact boundary
    probe_cfg = _make_system_config(
        max_http_retries=0,
        max_schema_retries=1,
        daily_budget_usd=100.0,
        run_budget_usd=100.0,
    )
    probe_router = ApiRouter(
        probe_cfg,
        pricing,
        _RecordingCostStore(),
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=transport,
    )
    with pytest.raises(RsiBaseError):
        probe_router.complete_json(
            model="test-openai",
            system_prompt="sys",
            user_prompt="usr",
            max_output_tokens=50,
        )
    assert len(captured_len) == 2
    req_len = captured_len[0]
    est_in = max(1, (req_len + 1) // 2)
    upper_est_usd = (
        est_in * model_p.input_usd_per_1m_tokens + 50 * model_p.output_usd_per_1m_tokens
    ) / 1_000_000.0
    resp_len = len(b'{"choices":[{"message":{"content":"not-json"}}]}')
    actual_est_bill = (
        est_in * model_p.input_usd_per_1m_tokens
        + ((resp_len + 1) // 2) * model_p.output_usd_per_1m_tokens
    ) / 1_000_000.0

    # Set run_budget_usd so 1st pre-flight passes, 1st 200 bills actual_est_bill,
    # and 2nd pre-flight (actual_est_bill + upper_est_usd) trips BudgetExceededError.
    tight_run_budget = max(upper_est_usd, actual_est_bill) + 0.5 * min(
        upper_est_usd, actual_est_bill
    )
    assert upper_est_usd <= tight_run_budget
    assert actual_est_bill + upper_est_usd > tight_run_budget

    captured_len.clear()
    cost_store = _RecordingCostStore()
    tight_cfg = _make_system_config(
        max_http_retries=0,
        max_schema_retries=2,
        daily_budget_usd=100.0,
        run_budget_usd=tight_run_budget,
    )
    tight_router = ApiRouter(
        tight_cfg,
        pricing,
        cost_store,
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=transport,
    )
    with pytest.raises(BudgetExceededError):
        tight_router.complete_json(
            model="test-openai",
            system_prompt="sys",
            user_prompt="usr",
            max_output_tokens=50,
        )
    # Second HTTP request MUST NOT be sent because pre-flight tripped before attempt 2
    assert len(captured_len) == 1
    assert len(cost_store.records) == 1
    assert cost_store.records[0].usage_estimated is True
    assert cost_store.records[0].cost_usd == pytest.approx(actual_est_bill)


@pytest.mark.parametrize("status_code", [429, 502, 503])
def test_m1_preflight_checked_on_every_http_429_and_5xx_retry(status_code: int) -> None:
    """Every HTTP 429/5xx retry re-runs pre-flight daily_budget_usd check before sending."""
    pricing = _make_pricing_config()
    attempts: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        # Simulate external concurrent spend pushing daily cost past budget before retry
        cost_store.daily_total += 9.95
        return httpx.Response(status_code, text="rate/server error")

    cost_store = _RecordingCostStore(initial_daily=0.0)
    cfg = _make_system_config(
        max_http_retries=3,
        max_schema_retries=0,
        daily_budget_usd=10.0,
        run_budget_usd=10.0,
    )
    router = ApiRouter(
        cfg,
        pricing,
        cost_store,
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(BudgetExceededError):
        router.complete_json(
            model="test-openai",
            system_prompt="s",
            user_prompt="u",
            max_output_tokens=64,
        )
    assert len(attempts) == 1
    assert cost_store.daily_queries == 2


@pytest.mark.parametrize("raw_body", [b"", b"<html>not-json</html>"])
def test_m1_empty_and_non_json_200_bills_estimated_cost_before_schema_decision(
    raw_body: bytes,
) -> None:
    """Empty or non-JSON HTTP 200 bills estimated cost (>0, usage_estimated=True) immediately."""
    pricing = _make_pricing_config()
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, content=raw_body)
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                "choices": [{"message": {"content": '{"status":"ok"}'}}],
            },
        )

    # First check max_schema_retries=0: fails immediately, STILL bills attempt 1!
    store_zero = _RecordingCostStore()
    cfg_zero = _make_system_config(max_http_retries=0, max_schema_retries=0)
    router_zero = ApiRouter(
        cfg_zero,
        pricing,
        store_zero,
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RsiBaseError):
        router_zero.complete_json(
            model="test-openai",
            system_prompt="sys",
            user_prompt="usr",
            max_output_tokens=32,
        )
    assert calls == 1
    assert len(store_zero.records) == 1
    assert store_zero.records[0].usage_estimated is True
    assert store_zero.records[0].cost_usd > 0.0
    assert store_zero.records[0].usage.output_tokens == (len(raw_body) + 1) // 2

    # Now reset calls and check max_schema_retries=1: bills both attempts accurately
    calls = 0
    store_retry = _RecordingCostStore()
    cfg_retry = _make_system_config(max_http_retries=0, max_schema_retries=1)
    router_retry = ApiRouter(
        cfg_retry,
        pricing,
        store_retry,
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=httpx.MockTransport(handler),
    )
    out = router_retry.complete_json(
        model="test-openai",
        system_prompt="sys",
        user_prompt="usr",
        max_output_tokens=32,
    )
    assert out == {"status": "ok"}
    assert calls == 2
    assert len(store_retry.records) == 2
    assert store_retry.records[0].usage_estimated is True
    assert store_retry.records[0].cost_usd > 0.0
    assert store_retry.records[1].usage_estimated is False
    assert router_retry.get_run_spent_usd() == pytest.approx(
        store_retry.records[0].cost_usd + store_retry.records[1].cost_usd
    )


def test_m1_retry_count_zero_config_sensitivity() -> None:
    """max_http_retries=0 and max_schema_retries=0 strictly disable retries."""
    pricing = _make_pricing_config()

    # HTTP 429 sensitivity
    http_attempts = 0

    def http_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal http_attempts
        http_attempts += 1
        if http_attempts == 1:
            return httpx.Response(429, text="throttled")
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                "choices": [{"message": {"content": '{"ok":true}'}}],
            },
        )

    router_no_http = ApiRouter(
        _make_system_config(max_http_retries=0, max_schema_retries=0),
        pricing,
        _RecordingCostStore(),
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=httpx.MockTransport(http_handler),
    )
    with pytest.raises(RsiBaseError):
        router_no_http.complete_json(
            model="test-openai", system_prompt="s", user_prompt="u", max_output_tokens=16
        )
    assert http_attempts == 1

    http_attempts = 0
    router_one_http = ApiRouter(
        _make_system_config(max_http_retries=1, max_schema_retries=0),
        pricing,
        _RecordingCostStore(),
        api_keys={"openai": "test-" + "dummy-tok-123456"},
        transport=httpx.MockTransport(http_handler),
    )
    assert (
        router_one_http.complete_json(
            model="test-openai", system_prompt="s", user_prompt="u", max_output_tokens=16
        )
        == {"ok": True}
    )
    assert http_attempts == 2


# ===========================================================================
# 2. R-M2-HARNESS (M2: HarnessRegistry)
# ===========================================================================


def test_m2_candidate_revision_leaves_active_untouched_and_loads_via_git_show(
    tmp_path: Path,
) -> None:
    """cand-r<rev_id> never moves refs/heads/active; load_harness reads pinned ref via git show."""
    src_root = tmp_path / "src_repo"
    ws_root = tmp_path / "workspace"
    _create_source_harness_repo(src_root)
    registry = HarnessRegistry(ws_root, src_root)

    active_sha = registry.init_or_open(TrackId.TRACK_A)
    proposal = HarnessRevisionProposal(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        file_updates={"harnesses/track_a_llm/system_prompt.md": "Candidate v5 prompt.\n"},
        rationale="test cand-r5",
    )
    cand_sha = registry.commit_candidate_revision(TrackId.TRACK_A, 5, proposal)
    assert cand_sha != active_sha

    harness_repo = ws_root / "track_a" / "harness_repo"
    head_active = subprocess.run(
        ["git", "rev-parse", "refs/heads/active"],
        cwd=harness_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    head_cand = subprocess.run(
        ["git", "rev-parse", "refs/heads/cand-r5"],
        cwd=harness_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert head_active == active_sha
    assert head_cand == cand_sha

    # Dirty the working tree to prove load_harness uses git show <ref>:<path>
    (harness_repo / "harnesses" / "track_a_llm" / "system_prompt.md").write_text(
        "DIRTY WORKTREE OVERRIDE\n", encoding="utf-8"
    )
    active_files = registry.load_harness(TrackId.TRACK_A, "refs/heads/active")
    cand_files = registry.load_harness(TrackId.TRACK_A, "cand-r5")
    assert active_files["harnesses/track_a_llm/system_prompt.md"] == "Track A base prompt.\n"
    assert cand_files["harnesses/track_a_llm/system_prompt.md"] == "Candidate v5 prompt.\n"


def test_m2_sync_active_and_cleanup_and_reconcile_orphan_cands(tmp_path: Path) -> None:
    """sync_active_and_cleanup removes cand-r<id>; reconcile_active_ref removes all cand-r*."""
    src_root = tmp_path / "src_repo"
    ws_root = tmp_path / "workspace"
    _create_source_harness_repo(src_root)
    registry = HarnessRegistry(ws_root, src_root)
    init_sha = registry.init_or_open(TrackId.TRACK_A)

    cand3 = registry.commit_candidate_revision(
        TrackId.TRACK_A,
        3,
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Cand 3\n"},
            rationale="r3",
        ),
    )
    registry.commit_candidate_revision(
        TrackId.TRACK_A,
        4,
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Cand 4\n"},
            rationale="r4",
        ),
    )

    registry.sync_active_and_cleanup(TrackId.TRACK_A, cand3, 3)
    harness_repo = ws_root / "track_a" / "harness_repo"
    refs_after_sync = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/heads/"],
        cwd=harness_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "refs/heads/active" in refs_after_sync
    assert "refs/heads/cand-r3" not in refs_after_sync
    assert "refs/heads/cand-r4" in refs_after_sync

    # Create extra orphan cand ref and drift active ref, then reconcile
    subprocess.run(
        ["git", "update-ref", "refs/heads/cand-r99", cand3],
        cwd=harness_repo,
        check=True,
        capture_output=True,
        text=True,
    )
    registry.reconcile_active_ref(TrackId.TRACK_A, init_sha)
    refs_after_heal = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/heads/"],
        cwd=harness_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert refs_after_heal == ["refs/heads/active"]
    healed_sha = subprocess.run(
        ["git", "rev-parse", "refs/heads/active"],
        cwd=harness_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert healed_sha == init_sha


# ===========================================================================
# 3. R-M3-OLS (M3: MetaEvolver & M18 anchor s_0)
# ===========================================================================


def _setup_meta_env(tmp_path: Path, **sys_overrides: Any) -> tuple[
    SystemConfig,
    SqliteLedger,
    HarnessRegistry,
    IslandRatchet,
    MetaEvolver,
]:
    src_root = tmp_path / "src_repo"
    ws_root = tmp_path / "workspace"
    _create_source_harness_repo(src_root)
    _create_source_track_repo(src_root)
    cfg = _make_system_config(workspace_root=str(ws_root), **sys_overrides)
    ledger = SqliteLedger(ws_root / "ledger.sqlite")
    registry = HarnessRegistry(ws_root, src_root)
    ratchet = IslandRatchet(ws_root, src_root)
    ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a"])
    evolver = MetaEvolver(cfg, ledger, registry, ratchet)
    return cfg, ledger, registry, ratchet, evolver


def test_m3_cold_start_s0_fallback_chain(tmp_path: Path) -> None:
    """s_0 follows: experiments max valid -> baselines latest valid -> 0.0."""
    _cfg, ledger, _reg, _ratchet, evolver = _setup_meta_env(tmp_path)

    # 1. No valid baselines or experiments (even if invalid rows exist) -> 0.0
    ledger.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="invalid_base",
        report=_make_eval_report(primary_score=0.95, valid=False),
    )
    ledger.record_experiment(
        _make_eval_report(primary_score=0.99, valid=False),
        axis_id="infra",
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == 0.0

    # 2. Valid baselines exist (0.41 then 0.58, followed by invalid 0.91) -> latest valid 0.58
    ledger.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="b1",
        report=_make_eval_report(primary_score=0.41, valid=True),
    )
    ledger.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="b2",
        report=_make_eval_report(primary_score=0.58, valid=True),
    )
    ledger.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="b3_invalid",
        report=_make_eval_report(primary_score=0.91, valid=False),
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.58)

    # 3. Valid experiments exist (0.72 then 0.65) -> max valid 0.72 overrides baseline
    ledger.record_experiment(
        _make_eval_report(primary_score=0.72, valid=True),
        axis_id="infra",
    )
    ledger.record_experiment(
        _make_eval_report(primary_score=0.65, valid=True),
        axis_id="infra",
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.72)

    rev_id = evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Updated\n"},
            rationale="s0 lock test",
        ),
    )
    assert rev_id == 1
    fsm = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm.anchor_frontier == pytest.approx(0.72)


def test_m3_ols_early_vs_late_breakthrough_unbiasedness_and_prefix(tmp_path: Path) -> None:
    """Early breakthrough yields strictly higher zero-intercept OLS slope than late breakthrough."""
    # Subtest A: Early breakthrough on cand [0.7, 0.7, 0.7, 0.7] vs base [0.5, 0.5, 0.5, 0.5]
    # Plus extra 5th cand record (0.99) truncated by common_n = min(4, 5) = 4
    ws_a = tmp_path / "early"
    _cfg_a, ledger_a, _reg_a, rat_a, evolver_a = _setup_meta_env(ws_a, min_trials=2)
    sha_a = rat_a.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    ledger_a.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="seed",
        report=_make_eval_report(primary_score=0.5, valid=True, code_commit_hash=sha_a),
    )
    rev_early = evolver_a.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Early\n"},
            rationale="early",
        ),
    )
    for score in (0.5, 0.5, 0.5, 0.5):
        ledger_a.record_experiment(
            _make_eval_report(
                primary_score=score,
                ab_arm="base",
                meta_revision_id=rev_early,
                code_commit_hash=sha_a,
            ),
            axis_id="infra",
        )
    for score in (0.7, 0.7, 0.7, 0.7, 0.99):
        ledger_a.record_experiment(
            _make_eval_report(
                primary_score=score,
                ab_arm="cand",
                meta_revision_id=rev_early,
                code_commit_hash=sha_a,
            ),
            axis_id="infra",
        )
    dec_early = evolver_a.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    expected_k_early = 6.0 * (1 * 0.2 + 2 * 0.2 + 3 * 0.2 + 4 * 0.2) / (4 * 5 * 9)
    assert dec_early.common_prefix_n == 4
    assert dec_early.k_base == pytest.approx(0.0)
    assert dec_early.k_cand == pytest.approx(expected_k_early)

    # Subtest B: Late breakthrough on cand [0.5, 0.5, 0.5, 0.7]
    ws_b = tmp_path / "late"
    _cfg_b, ledger_b, _reg_b, rat_b, evolver_b = _setup_meta_env(ws_b, min_trials=2)
    sha_b = rat_b.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    ledger_b.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="seed",
        report=_make_eval_report(primary_score=0.5, valid=True, code_commit_hash=sha_b),
    )
    rev_late = evolver_b.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Late\n"},
            rationale="late",
        ),
    )
    for score in (0.5, 0.5, 0.5, 0.5):
        ledger_b.record_experiment(
            _make_eval_report(
                primary_score=score,
                ab_arm="base",
                meta_revision_id=rev_late,
                code_commit_hash=sha_b,
            ),
            axis_id="infra",
        )
    for score in (0.5, 0.5, 0.5, 0.7):
        ledger_b.record_experiment(
            _make_eval_report(
                primary_score=score,
                ab_arm="cand",
                meta_revision_id=rev_late,
                code_commit_hash=sha_b,
            ),
            axis_id="infra",
        )
    dec_late = evolver_b.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    expected_k_late = 6.0 * (4 * 0.2) / (4 * 5 * 9)
    assert dec_late.k_cand == pytest.approx(expected_k_late)
    assert dec_early.k_cand > dec_late.k_cand > 0.0


@pytest.mark.parametrize(
    ("slope_epsilon", "min_valid_rate_floor", "expected_decision"),
    [
        (0.01, 0.60, "ACCEPT_MERGE"),
        (0.05, 0.60, "REJECT_FLAT"),
        (0.01, 0.80, "ROLLBACK_REGRESSION"),
    ],
)
def test_m3_slope_epsilon_and_valid_rate_floor_config_sensitivity(
    tmp_path: Path,
    slope_epsilon: float,
    min_valid_rate_floor: float,
    expected_decision: str,
) -> None:
    """Identical A/B arm outcomes map to ACCEPT_MERGE / REJECT_FLAT / ROLLBACK via thresholds."""
    _cfg, ledger, _reg, ratchet, evolver = _setup_meta_env(
        tmp_path,
        min_trials=2,
        slope_epsilon=slope_epsilon,
        min_valid_rate_floor=min_valid_rate_floor,
    )
    real_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    rev_id = evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Config sens\n"},
            rationale="thresholds",
        ),
    )
    # 4 trials per arm; cand has 3 valid + 1 invalid (r_valid = 0.75) and delta_k = 0.02
    for _ in range(4):
        ledger.record_experiment(
            _make_eval_report(
                primary_score=0.0,
                valid=True,
                ab_arm="base",
                meta_revision_id=rev_id,
                code_commit_hash=real_sha,
            ),
            axis_id="infra",
        )
    cand_trials = [(0.06, True), (0.06, True), (0.06, True), (0.99, False)]
    for score, is_valid in cand_trials:
        ledger.record_experiment(
            _make_eval_report(
                primary_score=score,
                valid=is_valid,
                ab_arm="cand",
                meta_revision_id=rev_id,
                code_commit_hash=real_sha,
            ),
            axis_id="infra",
        )
    # Verify running frontier yields k_cand = 6*(1*0.06+2*0.06+3*0.06+4*0.06)/180 = 0.02
    decision = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert decision.r_valid == pytest.approx(0.75)
    assert decision.delta_k == pytest.approx(0.02)
    assert decision.decision == expected_decision


def test_m3_reject_flat_preserves_consecutive_rollbacks_and_cooldown_transition(
    tmp_path: Path,
) -> None:
    """REJECT_FLAT preserves consecutive_rollbacks without entering COOLDOWN."""
    _cfg, ledger, reg, ratchet, evolver = _setup_meta_env(
        tmp_path,
        min_trials=2,
        max_consecutive_rollbacks=3,
        cooldown_cycles=2,
        slope_epsilon=0.005,
    )
    real_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    init_sha = reg.init_or_open(TrackId.TRACK_A)
    ledger.upsert_fsm_state(
        FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="IDLE",
            active_harness_commit=init_sha,
            consecutive_rollbacks=2,
        )
    )

    rev1 = evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Flat cand\n"},
            rationale="flat",
        ),
    )
    for arm in ("base", "base", "cand", "cand"):
        ledger.record_experiment(
            _make_eval_report(
                primary_score=0.5,
                valid=True,
                ab_arm=arm,
                meta_revision_id=rev1,
                code_commit_hash=real_sha,
            ),
            axis_id="infra",
        )
    dec_flat = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert dec_flat.decision == "REJECT_FLAT"
    assert dec_flat.new_status == "IDLE"
    assert dec_flat.consecutive_rollbacks == 2
    assert dec_flat.new_active_harness_commit == init_sha

    # Subsequent regression increments 2 -> 3 and triggers COOLDOWN (2 cycles)
    rev2 = evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Bad cand\n"},
            rationale="regress",
        ),
    )
    for _ in range(2):
        ledger.record_experiment(
            _make_eval_report(primary_score=0.5, valid=True, ab_arm="base", meta_revision_id=rev2),
            axis_id="infra",
        )
        ledger.record_experiment(
            _make_eval_report(primary_score=0.1, valid=False, ab_arm="cand", meta_revision_id=rev2),
            axis_id="infra",
        )
    dec_reg = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert dec_reg.decision == "ROLLBACK_REGRESSION"
    assert dec_reg.consecutive_rollbacks == 3
    assert dec_reg.new_status == "COOLDOWN"
    assert dec_reg.cooldown_remaining == 2

    # Cooldown ticks down 2 -> 1 -> 0 (back to IDLE), raising MetaCooldownActiveError each time
    with pytest.raises(MetaCooldownActiveError):
        evolver.propose_revision(
            TrackId.TRACK_A,
            "ci_mock_a",
            HarnessRevisionProposal(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                file_updates={"harnesses/track_a_llm/system_prompt.md": "Blocked\n"},
                rationale="blocked",
            ),
        )
    assert ledger.get_fsm_state(TrackId.TRACK_A).cooldown_remaining == 1
    with pytest.raises(MetaCooldownActiveError):
        evolver.propose_revision(
            TrackId.TRACK_A,
            "ci_mock_a",
            HarnessRevisionProposal(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                file_updates={"harnesses/track_a_llm/system_prompt.md": "Blocked 2\n"},
                rationale="blocked 2",
            ),
        )
    final_fsm = ledger.get_fsm_state(TrackId.TRACK_A)
    assert final_fsm.status == "IDLE"
    assert final_fsm.consecutive_rollbacks == 0
    assert final_fsm.cooldown_remaining == 0

    # Evaluating when IDLE raises MetaStateTransitionError
    with pytest.raises(MetaStateTransitionError):
        evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")


def test_m3_strict_3_step_exit_write_order_and_crash_guard(tmp_path: Path) -> None:
    """Exit order must be advance_frontier -> commit_meta_decision -> sync/cleanup."""
    cfg, ledger, reg, ratchet, _evolver = _setup_meta_env(tmp_path, min_trials=2)
    call_log: list[str] = []

    class _SpyRatchet(IslandRatchet):
        def advance_frontier(self, track_id: TrackId, benchmark_id: str, commit_hash: str) -> None:
            call_log.append("advance_frontier")
            super().advance_frontier(track_id, benchmark_id, commit_hash)

        def cleanup_ab_worktrees(self, track_id: TrackId, rev_id: int) -> None:
            call_log.append("cleanup_ab_worktrees")
            super().cleanup_ab_worktrees(track_id, rev_id)

    class _SpyLedger(SqliteLedger):
        def __init__(self, db_path: Path, fail_on_commit: bool = False) -> None:
            super().__init__(db_path)
            self._fail_on_commit = fail_on_commit

        def commit_meta_decision(
            self,
            decision: MetaRevisionDecision,
            new_state: FsmStateRecord,
        ) -> None:
            call_log.append("commit_meta_decision")
            if self._fail_on_commit:
                raise RuntimeError("simulated SQLite crash")
            super().commit_meta_decision(decision, new_state)

    class _SpyRegistry(HarnessRegistry):
        def sync_active_and_cleanup(
            self, track_id: TrackId, active_commit: str, rev_id: int
        ) -> None:
            call_log.append("sync_active_and_cleanup")
            super().sync_active_and_cleanup(track_id, active_commit, rev_id)

    ws_root = tmp_path / "workspace"
    src_root = tmp_path / "src_repo"
    spy_ratchet = _SpyRatchet(ws_root, src_root)
    spy_reg = _SpyRegistry(ws_root, src_root)
    spy_ledger = _SpyLedger(ws_root / "ledger.sqlite", fail_on_commit=False)
    evolver = MetaEvolver(cfg, spy_ledger, spy_reg, spy_ratchet)

    # Create a real commit in track_repo so advance_frontier can verify it
    bootstrap_sha = spy_ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a"])
    island_dir = spy_ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    (island_dir / "tracks" / "track_a_llm" / "infra_config.py").write_text(
        "# Track A\n# EVOLVE-BLOCK-START\nALPHA = 9\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "-A"], cwd=island_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "improved cand"],
        cwd=island_dir,
        check=True,
        capture_output=True,
    )
    improved_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=island_dir,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    rev_id = evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Order test\n"},
            rationale="order",
        ),
    )
    for _ in range(2):
        spy_ledger.record_experiment(
            _make_eval_report(
                primary_score=0.3,
                valid=True,
                ab_arm="base",
                meta_revision_id=rev_id,
                code_commit_hash=bootstrap_sha,
            ),
            axis_id="infra",
        )
        spy_ledger.record_experiment(
            _make_eval_report(
                primary_score=0.9,
                valid=True,
                ab_arm="cand",
                meta_revision_id=rev_id,
                code_commit_hash=improved_sha,
            ),
            axis_id="infra",
        )

    call_log.clear()
    evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert call_log == [
        "advance_frontier",
        "commit_meta_decision",
        "sync_active_and_cleanup",
        "cleanup_ab_worktrees",
    ]

    # Crash injection at step 2: step 3 must NOT execute
    crash_ledger = _SpyLedger(ws_root / "ledger_crash.sqlite", fail_on_commit=True)
    crash_evolver = MetaEvolver(cfg, crash_ledger, spy_reg, spy_ratchet)
    rev2 = crash_evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Crash test\n"},
            rationale="crash",
        ),
    )
    for _ in range(2):
        crash_ledger.record_experiment(
            _make_eval_report(
                primary_score=0.3,
                valid=True,
                ab_arm="base",
                meta_revision_id=rev2,
                code_commit_hash=bootstrap_sha,
            ),
            axis_id="infra",
        )
        crash_ledger.record_experiment(
            _make_eval_report(
                primary_score=0.9,
                valid=True,
                ab_arm="cand",
                meta_revision_id=rev2,
                code_commit_hash=improved_sha,
            ),
            axis_id="infra",
        )
    call_log.clear()
    with pytest.raises(RuntimeError, match="simulated SQLite crash"):
        crash_evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert call_log == ["advance_frontier", "commit_meta_decision"]
    assert reg.init_or_open(TrackId.TRACK_A) is not None


# ===========================================================================
# 4. R-M4-EGRESS (M4: CloudPlanner)
# ===========================================================================


class _ForbiddenApiRouter:
    def __init__(self) -> None:
        self.called: bool = False

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int | None = None,
        call_kind: str = "planner",
    ) -> dict[str, object]:
        self.called = True
        raise AssertionError(f"complete_json must not be called ({model}, {call_kind})")

    def get_run_spent_usd(self) -> float:
        return 0.0


@pytest.mark.parametrize(("case_name", "bad_payload"), _build_dynamic_privacy_samples())
@pytest.mark.parametrize("target_field", ["slice_notes", "slice_bucket", "triplet", "harness"])
def test_m4_egress_blocks_privacy_and_truth_across_fields(
    case_name: str,
    bad_payload: str,
    target_field: str,
) -> None:
    """CloudPlanner blocks all privacy, PII, path, and truth leaks across all egress fields."""
    router = _ForbiddenApiRouter()
    planner = CloudPlanner(router, model="mock-coding")

    notes = bad_payload if target_field == "slice_notes" else "clean summary"
    buckets = {bad_payload: 3} if target_field == "slice_bucket" else {"counting_reasoning": 2}
    slice_summary = FailureSliceSummary(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        total_samples=5,
        error_buckets=buckets,
        avg_primary_score=0.6,
        notes=notes,
    )
    triplet = EvolutionDiffTriplet(
        triplet_id="t-1",
        parent_node_id="n-0",
        child_node_id="n-1",
        track_id=TrackId.TRACK_A,
        axis_hint="infra",
        problem_slice="clean slice",
        mechanism_delta=bad_payload if target_field == "triplet" else "clean mechanism",
        expected_tradeoff="clean tradeoff",
        published_date="2025-01-01",
    )
    harness_files = (
        {"harnesses/track_a_llm/system_prompt.md": bad_payload}
        if target_field == "harness"
        else {"harnesses/track_a_llm/system_prompt.md": "clean harness"}
    )

    with pytest.raises(CloudEgressPrivacyError, match="Blocked outbound payload"):
        planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            axis_id="infra",
            parent_commit="a" * 40,
            allowed_files=["tracks/track_a_llm/infra_config.py"],
            file_contents={"tracks/track_a_llm/infra_config.py": "ALPHA = 1\n"},
            slice_summary=slice_summary,
            retrieved_triplets=[triplet],
            harness_files=harness_files,
        )
    assert router.called is False, f"Router leaked on {case_name} / {target_field}"


# ===========================================================================
# 5. R-M6-TIME & R-M7-FTS (M5-M7: DiffSanitizer & KnowledgeRetriever)
# ===========================================================================


def _make_node(node_id: str, published_date: str | None) -> PaperGenealogyNode:
    return PaperGenealogyNode(
        node_id=node_id,
        title=f"Study on kv cache {node_id}",
        published_date=published_date,
        track_id=TrackId.TRACK_A,
        architecture_dim="GQA",
        objective_dim="CrossEntropy",
        data_dim="Synthetic",
        training_dim="LoRA",
        inference_dim="INT4",
    )


def _make_triplet(
    triplet_id: str,
    *,
    parent_node_id: str = "n0",
    child_node_id: str = "n1",
    track_id: TrackId = TrackId.TRACK_A,
    published_date: str = "2024-06-01",
    mechanism_delta: str = "kv_cache quantization scaling",
) -> EvolutionDiffTriplet:
    return EvolutionDiffTriplet(
        triplet_id=triplet_id,
        parent_node_id=parent_node_id,
        child_node_id=child_node_id,
        track_id=track_id,
        axis_hint="infra",
        problem_slice="long_context_timeout",
        mechanism_delta=mechanism_delta,
        expected_tradeoff="minor latency gain",
        published_date=published_date,
    )


def test_m6_cutoff_date_config_sensitivity_and_quarantine_modes() -> None:
    """cutoff_date and drop_post_cutoff strictly control fail-closed vs quarantine behavior."""
    sanitizer = DiffSanitizer()
    node_2024 = _make_node("n24", "2024-01-01")
    node_2025 = _make_node("n25", "2025-06-15")
    # Triplet dated pre-2024 referencing quarantined post-cutoff node n25
    triplet_linked = _make_triplet(
        "t-linked",
        parent_node_id="n24",
        child_node_id="n25",
        published_date="2023-12-01",
    )
    triplet_clean = _make_triplet(
        "t-clean",
        parent_node_id="n24",
        child_node_id="n24",
        published_date="2024-01-01",
    )

    # Under cutoff 2026-01-01, 2025-06-15 passes
    batch_2026 = sanitizer.ingest_batch(
        [node_2024, node_2025],
        [triplet_linked, triplet_clean],
        cutoff_date="2026-01-01",
        drop_post_cutoff=False,
    )
    assert len(batch_2026.nodes) == 2
    assert len(batch_2026.triplets) == 2
    assert batch_2026.quarantined_post_cutoff_count == 0

    # Under cutoff 2024-01-01 with drop_post_cutoff=False -> aborts
    with pytest.raises(TemporalLeakageError):
        sanitizer.ingest_batch(
            [node_2024, node_2025],
            [triplet_linked, triplet_clean],
            cutoff_date="2024-01-01",
            drop_post_cutoff=False,
        )

    # Under cutoff 2024-01-01 with drop_post_cutoff=True -> quarantines n25 AND linked triplet
    batch_2024 = sanitizer.ingest_batch(
        [node_2024, node_2025],
        [triplet_linked, triplet_clean],
        cutoff_date="2024-01-01",
        drop_post_cutoff=True,
    )
    assert [n.node_id for n in batch_2024.nodes] == ["n24"]
    assert [t.triplet_id for t in batch_2024.triplets] == ["t-clean"]
    assert batch_2024.quarantined_post_cutoff_count == 2

    # Missing or malformed date STILL fails hard even when drop_post_cutoff=True
    for bad_date in (None, "2024-13-01", "2024/01/01"):
        with pytest.raises(TemporalLeakageError):
            sanitizer.ingest_batch(
                [_make_node("bad", bad_date)],
                [],
                cutoff_date="2026-01-01",
                drop_post_cutoff=True,
            )


def test_m7_fts5_special_characters_and_limit_sensitivity(tmp_path: Path) -> None:
    """FTS5 safely token-quotes operator syntax and enforces limit & track_id filters."""
    sanitizer = DiffSanitizer()
    retriever = KnowledgeRetriever(tmp_path / "knowledge.sqlite")

    nodes = [_make_node("n0", "2024-01-01")]
    triplets = [
        _make_triplet("t-1", track_id=TrackId.TRACK_A, mechanism_delta="kv_cache pruning alpha"),
        _make_triplet("t-2", track_id=TrackId.TRACK_A, mechanism_delta="kv_cache pruning beta"),
        _make_triplet("t-3", track_id=TrackId.TRACK_A, mechanism_delta="kv_cache pruning gamma"),
        _make_triplet("t-4", track_id=TrackId.TRACK_B, mechanism_delta="kv_cache pruning vision"),
        _make_triplet("t-5", track_id=TrackId.TRACK_A, mechanism_delta="unrelated spectral norm"),
    ]
    batch = sanitizer.ingest_batch(nodes, triplets, cutoff_date="2026-01-01")
    assert retriever.index_batch(batch) == 5

    # FTS5 adversarial special characters and operators
    hits = retriever.retrieve_for_slice(
        'AND OR NOT * ^ : " ( ) - + ; -- kv_cache',
        track_id=TrackId.TRACK_A,
        limit=10,
    )
    assert [t.triplet_id for t in hits] == ["t-1", "t-2", "t-3"]

    # Pure punctuation yields empty token set -> []
    assert retriever.retrieve_for_slice('*** ::: () "" -- +', limit=5) == []

    # Limit sensitivity
    assert len(retriever.retrieve_for_slice("kv_cache", limit=1)) == 1
    assert len(retriever.retrieve_for_slice("kv_cache", limit=2)) == 2
    assert len(retriever.retrieve_for_slice("kv_cache", limit=10)) == 4
    assert retriever.retrieve_for_slice("kv_cache", limit=0) == []
    assert retriever.retrieve_for_slice("kv_cache", limit=-3) == []


# ===========================================================================
# 6. R-M8-HEAL & R-M10-RATCHET (M8 & M10)
# ===========================================================================


def _build_stub_scheduler_deps(
    tmp_path: Path,
) -> tuple[SystemConfig, SqliteLedger, HarnessRegistry, IslandRatchet, OrchestratorScheduler]:
    src_root = tmp_path / "src_repo"
    ws_root = tmp_path / "workspace"
    _create_source_harness_repo(src_root)
    _create_source_track_repo(src_root)

    cfg = _make_system_config(workspace_root=str(ws_root))
    schedule = load_track_schedule_config(CONFIGS_DIR / "schedule_track_a.yaml")
    bench_cfg = ExtrapolationBenchConfig(
        benchmarks={
            "ci_mock_a": BenchmarkSpec(
                benchmark_id="ci_mock_a",
                track_id=TrackId.TRACK_A,
                tier="ci_mock",
                inputs_path="eval_readonly/datasets/ci_mock_inputs.jsonl",
                truth_path="eval_readonly/datasets/ci_mock_truth.jsonl",
                max_vram_mb=4096.0,
                min_fps=5.0,
            ),
            "ood_bench_llm": BenchmarkSpec(
                benchmark_id="ood_bench_llm",
                track_id=TrackId.TRACK_A,
                tier="layer_b_ood",
                inputs_path="eval_readonly/datasets/ood_bench_llm_inputs.jsonl",
                truth_path="eval_readonly/datasets/ood_bench_llm_truth.jsonl",
                max_vram_mb=8192.0,
                min_fps=10.0,
            ),
        }
    )
    ledger = SqliteLedger(ws_root / "ledger.sqlite")
    registry = HarnessRegistry(ws_root, src_root)
    ratchet = IslandRatchet(ws_root, src_root)
    sandbox = SandboxRunner(cfg)
    judge = JudgeAdapter(cfg, repo_root=REPO_ROOT)

    class _DummyPlanner:
        def propose_edit(self, **_kwargs: Any) -> Any:
            raise AssertionError("Not expected during startup reconcile")

    scheduler = OrchestratorScheduler(
        config=cfg,
        schedule=schedule,
        benchmarks=bench_cfg,
        repo_root=tmp_path,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=PatchEngine(),
        sandbox_runner=sandbox,
        judge_adapter=judge,
        planner=_DummyPlanner(),
        harness_registry=registry,
        mock=True,
    )
    return cfg, ledger, registry, ratchet, scheduler


def test_m8_reconcile_on_startup_zero_record_divergence_alignment(tmp_path: Path) -> None:
    """Startup self-heal resets 0-record regular & active A/B islands and removes orphans."""
    _cfg, ledger, registry, ratchet, scheduler = _build_stub_scheduler_deps(tmp_path)
    ws_root = tmp_path / "workspace"

    active_h_sha = registry.init_or_open(TrackId.TRACK_A)
    bootstrap_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a", "ood_bench_llm"])

    # Create orphan candidate ref in harness_repo
    registry.commit_candidate_revision(
        TrackId.TRACK_A,
        9,
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "Orphan 9\n"},
            rationale="orphan",
        ),
    )

    # Regular island with 0 SQLite records, dirty file, and unrecorded commit
    reg_island = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    (reg_island / "dirty.txt").write_text("untracked junk\n", encoding="utf-8")
    (reg_island / "tracks" / "track_a_llm" / "infra_config.py").write_text(
        "# Track A\n# EVOLVE-BLOCK-START\nALPHA = 999\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "tracks/"], cwd=reg_island, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "unrecorded crash commit"],
        cwd=reg_island,
        check=True,
        capture_output=True,
    )

    # Active A/B islands r1 (0 records) + orphan A/B islands r9
    ab_base_1, ab_cand_1 = ratchet.prepare_ab_worktrees(TrackId.TRACK_A, 1, bootstrap_sha)
    ratchet.prepare_ab_worktrees(TrackId.TRACK_A, 9, bootstrap_sha)
    for wt in (ab_base_1, ab_cand_1):
        (wt / "ab_dirty.txt").write_text("crash residue\n", encoding="utf-8")
        (wt / "tracks" / "track_a_llm" / "infra_config.py").write_text(
            "# Track A\n# EVOLVE-BLOCK-START\nALPHA = 777\n# EVOLVE-BLOCK-END\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "tracks/"], cwd=wt, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "ab crash commit"],
            cwd=wt,
            check=True,
            capture_output=True,
        )

    ledger.upsert_fsm_state(
        FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="PENDING_AB_EVAL",
            active_harness_commit=active_h_sha,
            pending_revision_id=1,
            ab_benchmark_id="ci_mock_a",
            base_harness_commit=active_h_sha,
            cand_harness_commit=active_h_sha,
            anchor_code_commit=bootstrap_sha,
            anchor_frontier=0.0,
        )
    )

    scheduler.reconcile_on_startup(TrackId.TRACK_A, "ci_mock_a")

    # Regular and active A/B islands aligned to frontier/anchor and cleaned
    for wt in (reg_island, ab_base_1, ab_cand_1):
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=wt,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert head == bootstrap_sha
        assert not (wt / "dirty.txt").exists()
        assert not (wt / "ab_dirty.txt").exists()

    # Orphan r9 worktrees and harness cand-r* refs removed
    islands_dir = ws_root / "track_a" / "islands"
    assert not (islands_dir / "ab-base-r9").exists()
    assert not (islands_dir / "ab-cand-r9").exists()
    harness_refs = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/heads/"],
        cwd=ws_root / "track_a" / "harness_repo",
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert harness_refs == ["refs/heads/active"]


def test_m10_per_benchmark_frontier_isolation(tmp_path: Path) -> None:
    """Advancing frontier-<bench_a> leaves frontier-<bench_b> and bootstrap untouched."""
    src_root = tmp_path / "src_repo"
    ws_root = tmp_path / "workspace"
    _create_source_track_repo(src_root)
    ratchet = IslandRatchet(ws_root, src_root)
    bootstrap_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a", "ood_bench_llm"])

    island_dir = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    (island_dir / "tracks" / "track_a_llm" / "infra_config.py").write_text(
        "# Track A\n# EVOLVE-BLOCK-START\nALPHA = 42\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "-A"], cwd=island_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "bench_a advance"],
        cwd=island_dir,
        check=True,
        capture_output=True,
    )
    new_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=island_dir,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    ratchet.advance_frontier(TrackId.TRACK_A, "ci_mock_a", new_sha)
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a") == new_sha
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ood_bench_llm") == bootstrap_sha
    track_repo_head = subprocess.run(
        ["git", "rev-parse", "refs/heads/bootstrap"],
        cwd=ws_root / "track_a" / "track_repo",
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert track_repo_head == bootstrap_sha


# ===========================================================================
# 7. R-M9-AST (M9: PatchEngine)
# ===========================================================================


def _make_patch_repo(tmp_path: Path, rel_path: str, initial_text: str) -> Path:
    repo = tmp_path / "island"
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(initial_text, encoding="utf-8", newline="\n")
    _init_git_repo(repo)
    return repo


def test_m9_zero_indent_boundary_and_compound_statement_spanning(tmp_path: Path) -> None:
    """Indented/noisy boundaries and compound statements spanning boundaries are rejected."""
    engine = PatchEngine()
    rel = "tracks/track_a_llm/infra_config.py"

    # 1. Indented boundary marker
    indented_repo = _make_patch_repo(
        tmp_path / "indented",
        rel,
        "def f():\n    # EVOLVE-BLOCK-START\n    return 1\n    # EVOLVE-BLOCK-END\n",
    )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            indented_repo,
            FileEditProposal(target_file=rel, evolve_block_content="    return 2", rationale="x"),
            [rel],
        )

    # 2. Compound statement spanning boundary line (if True:\n# EVOLVE-BLOCK-START\n...)
    spanning_repo = _make_patch_repo(
        tmp_path / "spanning",
        rel,
        "if True:\n# EVOLVE-BLOCK-START\n    X = 1\n# EVOLVE-BLOCK-END\n",
    )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            spanning_repo,
            FileEditProposal(target_file=rel, evolve_block_content="    X = 2", rationale="x"),
            [rel],
        )

    # 3. Extra comment token on boundary line
    noisy_repo = _make_patch_repo(
        tmp_path / "noisy",
        rel,
        "# EVOLVE-BLOCK-START # extra\nX = 1\n# EVOLVE-BLOCK-END\n",
    )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            noisy_repo,
            FileEditProposal(target_file=rel, evolve_block_content="X = 2", rationale="x"),
            [rel],
        )


@pytest.mark.parametrize(
    "bad_body",
    [
        "import torch\nfn = torch.load",
        "import numpy as np\nitems = list(map(np.savez, []))",
        "args = (1, 'x')\nval = getattr(*args)",
        "args = (1, 'x')\nval = hasattr(*args)",
        "args = (1,)\nval = type(*args)",
        "val = getattr(object(), 'x', default=1)",
        "val = getattr(object(), 'os')",
        "val = hasattr(object(), '_secret')",
    ],
)
def test_m9_banned_io_attribute_access_and_starred_restricted_calls(
    tmp_path: Path,
    bad_body: str,
) -> None:
    """BANNED_IO_METHODS attribute access and starred/banned restricted calls fail atomically."""
    engine = PatchEngine()
    rel = "tracks/track_a_llm/infra_config.py"
    original = "HEADER = 1\n# EVOLVE-BLOCK-START\nALPHA = 1\n# EVOLVE-BLOCK-END\nFOOTER = 2\n"
    repo = _make_patch_repo(tmp_path, rel, original)

    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            repo,
            FileEditProposal(target_file=rel, evolve_block_content=bad_body, rationale="bad"),
            [rel],
        )
    assert (repo / rel).read_text(encoding="utf-8") == original

    # Positive control: valid direct calls to type(x), getattr(x, "real", 0), hasattr(x, "real")
    good_body = 'X = 1\nT = type(X)\nR = getattr(X, "real", 0)\nOK = hasattr(X, "real")'
    res = engine.apply_patch(
        repo,
        FileEditProposal(target_file=rel, evolve_block_content=good_body, rationale="valid"),
        [rel],
    )
    assert res.applied is True
    assert res.new_commit_hash is not None


def test_m9_markdown_block_exterior_immutability_and_guards(tmp_path: Path) -> None:
    """Markdown EVOLVE-BLOCK preserves exterior bytes and rejects malformed/sensitive edits."""
    engine = PatchEngine()
    rel = "tracks/track_a_llm/local_prompt.md"
    exterior_top = "# Header\n\nStatic rule.\n\n<!-- EVOLVE-BLOCK-START -->\n"
    exterior_bot = "<!-- EVOLVE-BLOCK-END -->\n\n# Footer\n"
    original = f"{exterior_top}Original cue.\n{exterior_bot}"
    repo = _make_patch_repo(tmp_path, rel, original)

    # Reject empty, nested markers, oversized > 64KB, CR, and sensitive data
    bad_bodies = [
        "   ",
        "line\n<!-- EVOLVE-BLOCK-START -->\nnested",
        "A" * 65_537,
        "line\rwith cr",
        "leak " + ".".join(["10", "0", "0", "5"]),
    ]
    for bad_body in bad_bodies:
        with pytest.raises(PatchValidationError):
            engine.apply_patch(
                repo,
                FileEditProposal(
                    target_file=rel, evolve_block_content=bad_body, rationale="bad md"
                ),
                [rel],
            )
        assert (repo / rel).read_text(encoding="utf-8") == original

    res = engine.apply_patch(
        repo,
        FileEditProposal(
            target_file=rel,
            evolve_block_content="Verify count and spatial cues concisely.",
            rationale="valid md",
        ),
        [rel],
    )
    assert res.applied is True
    updated = (repo / rel).read_text(encoding="utf-8")
    assert updated.startswith(exterior_top)
    assert updated.endswith(exterior_bot)


# ===========================================================================
# 8. M11-M15 Track A & Track B Axis Config Sensitivity & Pareto Veto (M17)
# ===========================================================================


_AXIS_EDITS: tuple[tuple[TrackId, str, str, str], ...] = (
    (
        TrackId.TRACK_A,
        "tracks/track_a_llm/local_prompt.md",
        "DEFAULT",
        "Verify exact count and spatial cues concisely with minimal tokens.",
    ),
    (
        TrackId.TRACK_A,
        "tracks/track_a_llm/local_harness.py",
        "DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = 0.65",
        "DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = 0.90",
    ),
    (
        TrackId.TRACK_A,
        "tracks/track_a_llm/data_flywheel.py",
        "DEFAULT_HARD_CASE_UPSAMPLE: float = 0.60",
        "DEFAULT_HARD_CASE_UPSAMPLE: float = 0.85",
    ),
    (
        TrackId.TRACK_A,
        "tracks/track_a_llm/train_lora.py",
        "DEFAULT_KL_PENALTY_BETA: float = 0.50",
        "DEFAULT_KL_PENALTY_BETA: float = 0.85",
    ),
    (
        TrackId.TRACK_A,
        "tracks/track_a_llm/proxy_arch.py",
        "DEFAULT_PROXY_GATE_ALPHA: float = 0.62",
        "DEFAULT_PROXY_GATE_ALPHA: float = 0.90",
    ),
    (
        TrackId.TRACK_A,
        "tracks/track_a_llm/infra_config.py",
        "DEFAULT_KV_SINK_RETENTION_RATIO: float = 0.55",
        "DEFAULT_KV_SINK_RETENTION_RATIO: float = 0.90",
    ),
    (
        TrackId.TRACK_B,
        "tracks/track_b_vision/data_augment.py",
        "DEFAULT_SCALE_JITTER: float = 0.25",
        "DEFAULT_SCALE_JITTER: float = 0.65",
    ),
    (
        TrackId.TRACK_B,
        "tracks/track_b_vision/model_blocks.py",
        "DEFAULT_RESIDUAL_GATE_ALPHA: float = 0.65",
        "DEFAULT_RESIDUAL_GATE_ALPHA: float = 0.90",
    ),
    (
        TrackId.TRACK_B,
        "tracks/track_b_vision/loss_and_optim.py",
        "DEFAULT_FOCAL_ALPHA: float = 0.25",
        "DEFAULT_FOCAL_ALPHA: float = 0.60",
    ),
    (
        TrackId.TRACK_B,
        "tracks/track_b_vision/train_vision.py",
        "DEFAULT_EMA_DECAY: float = 0.92",
        "DEFAULT_EMA_DECAY: float = 0.75",
    ),
    (
        TrackId.TRACK_B,
        "tracks/track_b_vision/export_and_kernel.py",
        "DEFAULT_INT8_CALIBRATION_SCALE: float = 0.85",
        "DEFAULT_INT8_CALIBRATION_SCALE: float = 0.50",
    ),
)


def _extract_evolve_body(text: str, suffix: str) -> str:
    if suffix == ".md":
        s_mark = "<!-- EVOLVE-BLOCK-START -->"
        e_mark = "<!-- EVOLVE-BLOCK-END -->"
    else:
        s_mark = "# EVOLVE-BLOCK-START"
        e_mark = "# EVOLVE-BLOCK-END"
    s_idx = text.index(s_mark) + len(s_mark)
    e_idx = text.index(e_mark)
    return text[s_idx:e_idx].strip("\n")


def _run_track_mock(
    worktree: Path,
    runner_module: str,
    run_dir: Path,
) -> tuple[dict[str, Any], str]:
    artifact_dir = run_dir / "artifact"
    preds_path = run_dir / "predictions.jsonl"
    inputs_path = REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    env = {
        "PATH": "",
        "PYTHONPATH": str(worktree),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            runner_module,
            "--phase",
            "train",
            "--expected-root",
            str(worktree),
            "--artifact-out",
            str(artifact_dir),
            "--mock",
        ],
        cwd=worktree,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            runner_module,
            "--phase",
            "infer",
            "--expected-root",
            str(worktree),
            "--artifact-in",
            str(artifact_dir),
            "--inputs",
            str(inputs_path),
            "--output",
            str(preds_path),
            "--mock",
        ],
        cwd=worktree,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    manifest = json.loads((artifact_dir / "manifest.json").read_text(encoding="utf-8"))
    preds = preds_path.read_text(encoding="utf-8")
    return manifest, preds


def test_m11_m15_all_schedule_axes_pass_patch_engine_and_affect_runner(tmp_path: Path) -> None:
    """Every mutable file in schedule_track_{a,b}.yaml passes PatchEngine and changes output."""
    sched_a = load_track_schedule_config(CONFIGS_DIR / "schedule_track_a.yaml")
    sched_b = load_track_schedule_config(CONFIGS_DIR / "schedule_track_b.yaml")
    scheduled_files = {
        f for axis in (*sched_a.axes, *sched_b.axes) for f in axis.mutable_files
    }
    tested_files = {entry[1] for entry in _AXIS_EDITS}
    assert tested_files == scheduled_files

    base_wt = tmp_path / "base_wt"
    shutil.copytree(REPO_ROOT / "tracks", base_wt / "tracks")
    _init_git_repo(base_wt)

    base_a_manifest, base_a_preds = _run_track_mock(
        base_wt, "tracks.track_a_llm.runner", tmp_path / "base_a"
    )
    base_b_manifest, base_b_preds = _run_track_mock(
        base_wt, "tracks.track_b_vision.runner", tmp_path / "base_b"
    )

    engine = PatchEngine()
    for idx, (track_id, rel_path, old_snippet, new_snippet) in enumerate(_AXIS_EDITS):
        wt = tmp_path / f"wt_{idx}"
        shutil.copytree(base_wt, wt)
        raw_text = (wt / rel_path).read_text(encoding="utf-8")
        body = _extract_evolve_body(raw_text, Path(rel_path).suffix)
        if old_snippet == "DEFAULT":
            new_body = new_snippet
        else:
            assert old_snippet in body
            new_body = body.replace(old_snippet, new_snippet, 1)

        res = engine.apply_patch(
            wt,
            FileEditProposal(
                target_file=rel_path,
                evolve_block_content=new_body,
                rationale=f"axis sensitivity {rel_path}",
            ),
            [rel_path],
        )
        assert res.applied is True

        runner_mod = (
            "tracks.track_a_llm.runner"
            if track_id == TrackId.TRACK_A
            else "tracks.track_b_vision.runner"
        )
        mod_manifest, mod_preds = _run_track_mock(wt, runner_mod, tmp_path / f"run_{idx}")
        base_m = base_a_manifest if track_id == TrackId.TRACK_A else base_b_manifest
        base_p = base_a_preds if track_id == TrackId.TRACK_A else base_b_preds
        assert (mod_manifest != base_m) or (mod_preds != base_p), (
            f"Axis file {rel_path} had no observable effect on runner manifest or predictions"
        )


@pytest.mark.parametrize(
    ("max_vram_mb", "min_fps", "peak_vram", "eff_fps", "expected_valid", "veto_prefix"),
    [
        (4096.0, 10.0, 4096.0, 10.0, True, None),
        (4096.0, 10.0, 4096.1, 12.0, False, "vram_exceeded"),
        (8192.0, 20.0, 1024.0, 19.9, False, "fps_below_min"),
    ],
)
def test_m17_max_vram_mb_and_min_fps_sensitivity_vetoes(
    tmp_path: Path,
    max_vram_mb: float,
    min_fps: float,
    peak_vram: float,
    eff_fps: float,
    expected_valid: bool,
    veto_prefix: str | None,
) -> None:
    """BenchmarkSpec max_vram_mb and min_fps strictly veto violations while passing exact bounds."""
    preds_path = tmp_path / "predictions.jsonl"
    truth_rows = [
        json.loads(line)
        for line in (REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    preds_lines = [
        json.dumps({"sample_id": r["sample_id"], "prediction": {"answer_text": "red"}})
        for r in truth_rows
    ]
    preds_path.write_text("\n".join(preds_lines) + "\n", encoding="utf-8", newline="\n")

    bench = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path="eval_readonly/datasets/ci_mock_inputs.jsonl",
        truth_path="eval_readonly/datasets/ci_mock_truth.jsonl",
        max_vram_mb=max_vram_mb,
        min_fps=min_fps,
    )
    telemetry = HardwareTelemetry(
        peak_vram_mb=peak_vram,
        vram_scope="cpu_mock_zero",
        elapsed_sec=1.0,
        effective_fps=eff_fps,
        exit_code=0,
        sample_count=len(truth_rows),
    )
    adapter = JudgeAdapter(_make_system_config(), repo_root=REPO_ROOT)
    report = adapter.evaluate(
        benchmark=bench,
        predictions_path=preds_path,
        telemetry=telemetry,
        repro=ReproQuadruple(
            code_commit_hash="a" * 40,
            harness_commit_hash="b" * 40,
            eval_manifest_sha256=SHA_ONE,
            config_sha256=SHA_ZERO,
        ),
        island_id="island-0",
        judge_module="eval_readonly.judges.track_a_judge",
    )
    assert report.valid is expected_valid
    if veto_prefix is not None:
        assert any(reason.startswith(veto_prefix) for reason in report.veto_reasons)
    else:
        assert report.veto_reasons == ()


# ===========================================================================
# 9. R-M16-SANDBOX, R-M16-CLI, R-M17-PARETO, R-M18-LEDGER (M16-M18)
# ===========================================================================


def test_m16_eval_readonly_lf_determinism_and_crlf_rejection(tmp_path: Path) -> None:
    """Manifest generation uses sorted PurePosixPath + LF; CRLF or None anchor fails closed."""
    repo_a = tmp_path / "repo_a"
    eval_a = repo_a / "eval_readonly"
    (eval_a / "sub").mkdir(parents=True)
    (eval_a / "__pycache__").mkdir()
    (eval_a / "__pycache__" / "cached.pyc").write_bytes(b"\x00\x01")
    (eval_a / "b.txt").write_text("alpha\n", encoding="utf-8", newline="\n")
    (eval_a / "sub" / "a.txt").write_text("beta\n", encoding="utf-8", newline="\n")

    manifest_a = eval_a / "integrity_manifest.sha256"
    anchor_a = write_eval_manifest(eval_a, manifest_a)
    raw_manifest = manifest_a.read_bytes()
    assert b"\r\n" not in raw_manifest
    lines = raw_manifest.decode("utf-8").splitlines()
    assert [line.split("  ", 1)[1] for line in lines] == ["b.txt", "sub/a.txt"]

    assert verify_eval_manifest(repo_a, manifest_a, anchor_a) == anchor_a

    # None anchor fails closed
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_a, manifest_a, None)

    # Identical bytes in another directory yield byte-identical manifest and SHA
    repo_b = tmp_path / "repo_b"
    eval_b = repo_b / "eval_readonly"
    (eval_b / "sub").mkdir(parents=True)
    (eval_b / "sub" / "a.txt").write_text("beta\n", encoding="utf-8", newline="\n")
    (eval_b / "b.txt").write_text("alpha\n", encoding="utf-8", newline="\n")
    assert compute_eval_manifest(eval_b) == compute_eval_manifest(eval_a)

    # CRLF inside integrity_manifest.sha256 rejected even if anchor matches CRLF bytes
    crlf_bytes = raw_manifest.replace(b"\n", b"\r\n")
    manifest_a.write_bytes(crlf_bytes)
    crlf_sha = hashlib.sha256(crlf_bytes).hexdigest()
    with pytest.raises(IntegrityViolationError, match="CRLF"):
        verify_eval_manifest(repo_a, manifest_a, crlf_sha)


def test_m16_docker_dual_path_ro_baseline_mount_construction(tmp_path: Path) -> None:
    """Docker baseline commands split-mount __init__.py and baselines ro; never truth/judges/src."""
    ws = tmp_path / "worktree"
    ws.mkdir()
    run_dir = tmp_path / "run_dir"
    inputs = REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    cfg = _make_system_config(
        sandbox_mode="docker",
        eval_manifest_path=str(REPO_ROOT / "eval_readonly" / "integrity_manifest.sha256"),
    )
    runner = SandboxRunner(cfg)

    phases: tuple[Literal["train", "infer"], ...] = ("train", "infer")
    for phase in phases:
        base_cmd = runner.build_docker_command(
            phase=phase,
            runner_module="eval_readonly.baselines.llm_baseline_runner",
            workspace_worktree=ws,
            run_dir=run_dir,
            inputs_path=inputs,
            mock=True,
        )
        assert "--read-only" in base_cmd
        assert "--network=none" in base_cmd
        mounts = [base_cmd[i + 1] for i, tok in enumerate(base_cmd) if tok == "-v"]
        assert any(m.endswith(":/workspace:ro") for m in mounts)
        assert any(m.endswith(":/workspace/eval_readonly/__init__.py:ro") for m in mounts)
        assert any(m.endswith(":/workspace/eval_readonly/baselines:ro") for m in mounts)
        assert not any("judges" in m or "_truth" in m or "/src:" in m for m in mounts)

    track_cmd = runner.build_docker_command(
        phase="train",
        runner_module="tracks.track_a_llm.runner",
        workspace_worktree=ws,
        run_dir=run_dir,
        inputs_path=inputs,
        mock=True,
    )
    track_mounts = [track_cmd[i + 1] for i, tok in enumerate(track_cmd) if tok == "-v"]
    assert not any("eval_readonly" in m for m in track_mounts)

    with pytest.raises(ReadOnlyViolationError):
        runner.build_docker_command(
            phase="train",
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=ws,
            run_dir=run_dir,
            inputs_path=inputs,
            train_data=REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl",
        )


def test_m16_effective_run_config_sha256_excludes_pricing_and_tracks_three_configs() -> None:
    """EffectiveRunConfig SHA256 excludes pricing.yaml and shifts on system/schedule/bench."""
    base_eff = load_effective_run_config(CONFIGS_DIR, TrackId.TRACK_A)
    base_sha = base_eff.compute_config_sha256()

    # Pricing changes have zero effect on EffectiveRunConfig SHA256
    pricing = load_pricing_config(CONFIGS_DIR / "pricing.yaml")
    modified_pricing = PricingConfig(
        models={
            **pricing.models,
            "mock-coding": pricing.models["mock-coding"].model_copy(
                update={"input_usd_per_1m_tokens": 99.0}
            ),
        }
    )
    assert modified_pricing.get_model_pricing("mock-coding").input_usd_per_1m_tokens == 99.0
    assert base_eff.compute_config_sha256() == base_sha

    # Mutating each of system / track_schedule / extrapolation_bench produces a distinct SHA256
    sha_sys = EffectiveRunConfig(
        system=base_eff.system.model_copy(update={"slope_epsilon": 0.01}),
        active_track=base_eff.active_track,
        track_schedule=base_eff.track_schedule,
        extrapolation_bench=base_eff.extrapolation_bench,
    ).compute_config_sha256()

    sha_sched = EffectiveRunConfig(
        system=base_eff.system,
        active_track=base_eff.active_track,
        track_schedule=TrackScheduleConfig(
            track_id=base_eff.track_schedule.track_id,
            axes=base_eff.track_schedule.axes,
            max_cycles_per_axis=base_eff.track_schedule.max_cycles_per_axis + 1,
        ),
        extrapolation_bench=base_eff.extrapolation_bench,
    ).compute_config_sha256()

    benches = dict(base_eff.extrapolation_bench.benchmarks)
    benches["ci_mock_a"] = benches["ci_mock_a"].model_copy(update={"min_fps": 12.0})
    sha_bench = EffectiveRunConfig(
        system=base_eff.system,
        active_track=base_eff.active_track,
        track_schedule=base_eff.track_schedule,
        extrapolation_bench=ExtrapolationBenchConfig(benchmarks=benches),
    ).compute_config_sha256()

    assert len({base_sha, sha_sys, sha_sched, sha_bench}) == 4


def test_m17_m18_frontier_rank_key_tie_breaking_by_negative_experiment_id(
    tmp_path: Path,
) -> None:
    """Exact metric ties break in favor of earlier (smaller) experiment_id via -experiment_id."""
    r1 = _make_eval_report(primary_score=0.80, effective_fps=25.0, peak_vram_mb=512.0)
    r2 = _make_eval_report(primary_score=0.80, effective_fps=25.0, peak_vram_mb=512.0)

    assert frontier_rank_key(r1, 1) == (0.80, 25.0, -512.0, -1)
    assert frontier_rank_key(r2, 2) == (0.80, 25.0, -512.0, -2)
    assert frontier_rank_key(r1, 1) > frontier_rank_key(r2, 2)
    assert is_better_frontier_candidate(r1, 1, r2, 2) is True
    assert is_better_frontier_candidate(r2, 2, r1, 1) is False

    # Secondary tie-breakers: higher fps, then lower vram
    r_fast = _make_eval_report(primary_score=0.80, effective_fps=30.0, peak_vram_mb=900.0)
    assert is_better_frontier_candidate(r_fast, 5, r1, 1) is True
    r_lean = _make_eval_report(primary_score=0.80, effective_fps=25.0, peak_vram_mb=256.0)
    assert is_better_frontier_candidate(r_lean, 5, r1, 1) is True

    # Verify M18 SqliteLedger.get_best_valid_ab_candidate respects -experiment_id tie-break
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")
    exp1 = ledger.record_experiment(
        _make_eval_report(
            primary_score=0.80,
            effective_fps=25.0,
            peak_vram_mb=512.0,
            ab_arm="cand",
            meta_revision_id=1,
            code_commit_hash="a" * 40,
        ),
        axis_id="infra",
    )
    exp2 = ledger.record_experiment(
        _make_eval_report(
            primary_score=0.80,
            effective_fps=25.0,
            peak_vram_mb=512.0,
            ab_arm="cand",
            meta_revision_id=1,
            code_commit_hash="b" * 40,
        ),
        axis_id="infra",
    )
    assert exp1 < exp2
    best = ledger.get_best_valid_ab_candidate(TrackId.TRACK_A, "ci_mock_a", 1)
    assert isinstance(best, ExperimentRecord)
    assert best.experiment_id == exp1
    assert math.isclose(best.primary_score, 0.80)
