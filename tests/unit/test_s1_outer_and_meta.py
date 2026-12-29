from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import httpx
import pytest

from src.contracts.exceptions import (
    BudgetExceededError,
    CloudEgressPrivacyError,
    MetaCooldownActiveError,
    MetaStateTransitionError,
    PricingNotFoundError,
    RsiBaseError,
)
from src.contracts.interfaces.s1_outer import (
    ApiRouterProtocol,
    HarnessRegistryProtocol,
    MetaEvolverProtocol,
    PlannerProtocol,
)
from src.contracts.interfaces.s3_orchestrator import IslandRatchetProtocol
from src.contracts.interfaces.s6_runtime import CostStoreProtocol, LedgerProtocol
from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import (
    ApiCostRecord,
    TrackId,
)
from src.contracts.schemas.config import (
    ModelPricing,
    PricingConfig,
    SystemConfig,
    TrackSpec,
)
from src.contracts.schemas.eval_report import EvalReport, ExperimentRecord
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import EvolutionHypothesis, FailureSliceSummary
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    HarnessRevisionProposal,
    MetaRevisionDecision,
)
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.outer.planner import CloudPlanner

_HEX64_A = "a" * 64
_HEX64_B = "b" * 64
_HEX40_A = "1" * 40
_HEX40_B = "2" * 40
_HEX40_C = "3" * 40
_HEX40_CODE_0 = "4" * 40
_HEX40_CODE_1 = "5" * 40


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _make_system_config(
    workspace_root: Path,
    *,
    daily_budget_usd: float = 10.0,
    run_budget_usd: float | None = 5.0,
    max_http_retries: int = 2,
    max_schema_retries: int = 1,
    max_out: int = 256,
    min_trials: int = 2,
    max_consecutive_rollbacks: int = 3,
    cooldown_cycles: int = 2,
    slope_epsilon: float = 0.005,
    min_valid_rate_floor: float = 0.6,
) -> SystemConfig:
    tracks = {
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
    return SystemConfig(
        runtime_profile="ci_mock",
        sandbox_mode="subprocess_pgroup",
        workspace_root=str(workspace_root),
        ledger_db_path=str(workspace_root / "ledger.sqlite"),
        eval_manifest_path="eval_readonly/integrity_manifest.sha256",
        eval_manifest_anchor_sha256=_HEX64_A,
        api_timeout_sec=10.0,
        max_http_retries=max_http_retries,
        max_schema_retries=max_schema_retries,
        default_max_output_tokens=max_out,
        daily_budget_usd=daily_budget_usd,
        run_budget_usd=run_budget_usd,
        min_trials=min_trials,
        max_consecutive_rollbacks=max_consecutive_rollbacks,
        cooldown_cycles=cooldown_cycles,
        slope_epsilon=slope_epsilon,
        min_valid_rate_floor=min_valid_rate_floor,
        knowledge_cutoff_date="2026-01-01",
        tracks=tracks,
        outer_coordinator_frozen=False,
    )


def _make_pricing_config(
    *,
    openai_input: float = 1.0,
    openai_cache_read: float = 0.25,
    openai_cache_write: float = 1.0,
    openai_output: float = 2.0,
    anthropic_input: float = 3.0,
    anthropic_cache_read: float = 0.3,
    anthropic_cache_write: float = 3.75,
    anthropic_output: float = 15.0,
) -> PricingConfig:
    return PricingConfig(
        models={
            "mock-reasoning": ModelPricing(
                provider="mock",
                input_usd_per_1m_tokens=0.50,
                cache_read_usd_per_1m_tokens=0.05,
                cache_write_usd_per_1m_tokens=0.625,
                output_usd_per_1m_tokens=1.50,
            ),
            "mock-coding": ModelPricing(
                provider="mock",
                input_usd_per_1m_tokens=0.30,
                cache_read_usd_per_1m_tokens=0.03,
                cache_write_usd_per_1m_tokens=0.375,
                output_usd_per_1m_tokens=1.20,
            ),
            "gpt-test": ModelPricing(
                provider="openai",
                input_usd_per_1m_tokens=openai_input,
                cache_read_usd_per_1m_tokens=openai_cache_read,
                cache_write_usd_per_1m_tokens=openai_cache_write,
                output_usd_per_1m_tokens=openai_output,
            ),
            "claude-test": ModelPricing(
                provider="anthropic",
                input_usd_per_1m_tokens=anthropic_input,
                cache_read_usd_per_1m_tokens=anthropic_cache_read,
                cache_write_usd_per_1m_tokens=anthropic_cache_write,
                output_usd_per_1m_tokens=anthropic_output,
            ),
        }
    )


def _dynamic_api_key(prefix: str = "sk-proj-") -> str:
    return prefix + ("A1b2C3d4E5f6G7h8" * 2)


class _FakeCostStore:
    def __init__(self, initial_daily_cost: float = 0.0) -> None:
        self.initial_daily_cost = initial_daily_cost
        self.records: list[ApiCostRecord] = []

    def get_daily_cost(self, utc_date: str) -> float:
        recorded = sum(r.cost_usd for r in self.records if r.utc_date == utc_date)
        return self.initial_daily_cost + recorded

    def record_api_cost(self, record: ApiCostRecord) -> None:
        self.records.append(record)


def _build_source_repo_with_harnesses(root: Path) -> Path:
    files = {
        "harnesses/shared/constitution.md": "# Constitution\nFollow strict L0 contracts.\n",
        "harnesses/shared/output_contract.md": "# Output Contract\nReturn valid JSON.\n",
        "harnesses/track_a_llm/system_prompt.md": "# Track A System Prompt\nInitial A prompt.\n",
        "harnesses/track_a_llm/skills/prompt_harness_tuning.md": "# Skill A1\nTune prompts.\n",
        "harnesses/track_b_vision/system_prompt.md": "# Track B System Prompt\nInitial B prompt.\n",
        "harnesses/track_b_vision/skills/arch_loss_tuning.md": "# Skill B1\nTune blocks.\n",
        "tracks/__init__.py": '"""Tracks."""\n',
        "tracks/track_a_llm/__init__.py": '"""Track A."""\n',
    }
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    return root


# ---------------------------------------------------------------------------
# 1. ApiRouter (M1) tests
# ---------------------------------------------------------------------------


def test_api_router_protocol_and_unregistered_model_error(tmp_path: Path) -> None:
    cfg = _make_system_config(tmp_path)
    pricing = _make_pricing_config()
    store = _FakeCostStore()
    assert isinstance(store, CostStoreProtocol)

    router = ApiRouter(
        system_config=cfg,
        pricing_config=pricing,
        cost_store=store,
        api_keys={"openai": _dynamic_api_key()},
    )
    assert isinstance(router, ApiRouterProtocol)
    assert router.get_run_spent_usd() == 0.0

    with pytest.raises(PricingNotFoundError):
        router.complete_json(
            model="unregistered-model-xyz",
            system_prompt="sys",
            user_prompt="usr",
        )


def test_api_router_headers_no_query_key_and_openai_normalization_clamping(
    tmp_path: Path,
) -> None:
    openai_key = _dynamic_api_key("sk-proj-")
    seen_requests: list[httpx.Request] = []
    responses = [
        {
            "choices": [{"message": {"content": '{"hypothesis_id": "h1", "ok": true}'}}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 200,
                "prompt_tokens_details": {"cached_tokens": 400},
            },
        },
        {
            "choices": [{"message": {"content": '{"hypothesis_id": "h2", "clamped": true}'}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "prompt_tokens_details": {"cached_tokens": 250},
            },
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        payload = responses[len(seen_requests) - 1]
        return httpx.Response(200, json=payload)

    cfg = _make_system_config(tmp_path)
    pricing = _make_pricing_config(
        openai_input=2.0,
        openai_cache_read=0.5,
        openai_cache_write=2.0,
        openai_output=4.0,
    )
    store = _FakeCostStore()
    router = ApiRouter(
        system_config=cfg,
        pricing_config=pricing,
        cost_store=store,
        api_keys={"openai": openai_key},
        transport=httpx.MockTransport(handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )

    out1 = router.complete_json(
        model="gpt-test",
        system_prompt="Return JSON.",
        user_prompt="Propose edit 1.",
        max_output_tokens=128,
    )
    assert out1["hypothesis_id"] == "h1"
    assert out1["ok"] is True

    req1 = seen_requests[0]
    assert req1.url.host == "openai.example.invalid"
    assert req1.headers.get("authorization") == f"Bearer {openai_key}"
    assert openai_key not in str(req1.url)
    for sensitive_param in ("api_key", "apikey", "key", "token", "access_token"):
        assert sensitive_param not in req1.url.params

    rec1 = store.records[0]
    assert rec1.provider == "openai"
    assert rec1.usage_estimated is False
    assert rec1.usage.uncached_input_tokens == 600
    assert rec1.usage.cache_read_tokens == 400
    assert rec1.usage.cache_write_tokens == 0
    assert rec1.usage.output_tokens == 200
    expected_cost1 = (600 * 2.0 + 400 * 0.5 + 200 * 4.0) / 1_000_000.0
    assert rec1.cost_usd == pytest.approx(expected_cost1, rel=1e-9)

    out2 = router.complete_json(
        model="gpt-test",
        system_prompt="Return JSON.",
        user_prompt="Propose edit 2.",
        max_output_tokens=128,
    )
    assert out2["clamped"] is True
    rec2 = store.records[1]
    assert rec2.usage.uncached_input_tokens == 0
    assert rec2.usage.output_tokens == 50
    assert router.get_run_spent_usd() == pytest.approx(rec1.cost_usd + rec2.cost_usd, rel=1e-9)


def test_api_router_anthropic_header_and_uncached_input_normalization(tmp_path: Path) -> None:
    anthropic_key = _dynamic_api_key("sk-ant-")
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": '{"status": "ok", "track": "track_a"}'}],
                "usage": {
                    "input_tokens": 500,
                    "cache_read_input_tokens": 300,
                    "cache_creation_input_tokens": 100,
                    "output_tokens": 150,
                },
            },
        )

    cfg = _make_system_config(tmp_path)
    pricing = _make_pricing_config(
        anthropic_input=3.0,
        anthropic_cache_read=0.3,
        anthropic_cache_write=3.75,
        anthropic_output=15.0,
    )
    store = _FakeCostStore()
    router = ApiRouter(
        system_config=cfg,
        pricing_config=pricing,
        cost_store=store,
        api_keys={"anthropic": anthropic_key},
        transport=httpx.MockTransport(handler),
        base_urls={"anthropic": "https://anthropic.example.invalid/v1"},
    )

    result = router.complete_json(
        model="claude-test",
        system_prompt="System.",
        user_prompt="User.",
        max_output_tokens=200,
        call_kind="planner",
    )
    assert result["status"] == "ok"

    req = seen_requests[0]
    assert req.url.host == "anthropic.example.invalid"
    assert req.headers.get("x-api-key") == anthropic_key
    assert anthropic_key not in str(req.url)
    assert not req.url.query
    req_body = json.loads(req.content.decode("utf-8"))
    assert isinstance(req_body["system"], list)
    assert req_body["system"][0]["type"] == "text"
    assert req_body["system"][0]["text"] == "System."
    assert req_body["system"][0]["cache_control"] == {"type": "ephemeral"}

    rec = store.records[0]
    assert rec.provider == "anthropic"
    assert rec.usage_estimated is False
    # Anthropic input_tokens already excludes cache_read and cache_write.
    assert rec.usage.uncached_input_tokens == 500
    assert rec.usage.cache_read_tokens == 300
    assert rec.usage.cache_write_tokens == 100
    assert rec.usage.output_tokens == 150
    expected_cost = (500 * 3.0 + 300 * 0.3 + 100 * 3.75 + 150 * 15.0) / 1_000_000.0
    assert rec.cost_usd == pytest.approx(expected_cost, rel=1e-9)


def test_api_router_preflight_daily_and_run_budget_overflow_blocks_before_http(
    tmp_path: Path,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    pricing = _make_pricing_config(openai_input=100.0, openai_output=100.0)

    # Daily budget overflow
    cfg_daily = _make_system_config(tmp_path, daily_budget_usd=1.0, run_budget_usd=100.0)
    store_daily = _FakeCostStore(initial_daily_cost=0.95)
    router_daily = ApiRouter(
        system_config=cfg_daily,
        pricing_config=pricing,
        cost_store=store_daily,
        api_keys={"openai": _dynamic_api_key()},
        transport=httpx.MockTransport(handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(BudgetExceededError):
        router_daily.complete_json(
            model="gpt-test",
            system_prompt="sys",
            user_prompt="x" * 2000,
            max_output_tokens=1000,
        )
    assert calls == 0

    # Run budget overflow
    cfg_run = _make_system_config(tmp_path, daily_budget_usd=100.0, run_budget_usd=0.05)
    store_run = _FakeCostStore()
    router_run = ApiRouter(
        system_config=cfg_run,
        pricing_config=pricing,
        cost_store=store_run,
        api_keys={"openai": _dynamic_api_key()},
        transport=httpx.MockTransport(handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(BudgetExceededError):
        router_run.complete_json(
            model="gpt-test",
            system_prompt="sys",
            user_prompt="x" * 2000,
            max_output_tokens=1000,
        )
    assert calls == 0


def test_api_router_preflight_enforced_before_http_429_and_schema_retries(
    tmp_path: Path,
) -> None:
    pricing = _make_pricing_config(openai_input=1000.0, openai_output=1000.0)

    # Case A: 429 retry blocked by updated daily budget before attempt #2
    calls_429 = 0
    store_429 = _FakeCostStore(initial_daily_cost=0.0)

    def handler_429(request: httpx.Request) -> httpx.Response:
        nonlocal calls_429
        calls_429 += 1
        # Concurrent spend eats daily budget before retry #2 pre-flight runs
        store_429.initial_daily_cost = 0.60
        return httpx.Response(429, json={"error": "rate limited"})

    cfg_429 = _make_system_config(
        tmp_path,
        daily_budget_usd=1.50,
        run_budget_usd=10.0,
        max_http_retries=2,
    )
    router_429 = ApiRouter(
        system_config=cfg_429,
        pricing_config=pricing,
        cost_store=store_429,
        api_keys={"openai": _dynamic_api_key()},
        transport=httpx.MockTransport(handler_429),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(BudgetExceededError):
        router_429.complete_json(
            model="gpt-test",
            system_prompt="sys",
            user_prompt="u" * 1000,
            max_output_tokens=500,
        )
    assert calls_429 == 1

    # Case B: billable malformed HTTP 200 increments run_spent_usd before schema retry pre-flight
    calls_schema = 0
    store_schema = _FakeCostStore()

    def handler_bad_json(request: httpx.Request) -> httpx.Response:
        nonlocal calls_schema
        calls_schema += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{not-valid-json"}}]},
        )

    cfg_schema = _make_system_config(
        tmp_path,
        daily_budget_usd=100.0,
        run_budget_usd=1.35,
        max_schema_retries=2,
    )
    router_schema = ApiRouter(
        system_config=cfg_schema,
        pricing_config=pricing,
        cost_store=store_schema,
        api_keys={"openai": _dynamic_api_key()},
        transport=httpx.MockTransport(handler_bad_json),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )
    with pytest.raises(BudgetExceededError):
        router_schema.complete_json(
            model="gpt-test",
            system_prompt="sys",
            user_prompt="u" * 1000,
            max_output_tokens=500,
        )
    assert calls_schema == 1
    assert len(store_schema.records) == 1
    assert store_schema.records[0].usage_estimated is True
    assert store_schema.records[0].cost_usd > 0.0
    assert router_schema.get_run_spent_usd() == pytest.approx(
        store_schema.records[0].cost_usd, rel=1e-9
    )


@pytest.mark.parametrize("raw_body", [b"", b"{malformed-json"])
def test_api_router_billable_http_200_empty_or_malformed_records_estimated_cost_first(
    tmp_path: Path,
    raw_body: bytes,
) -> None:
    captured_req_bytes: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_req_bytes.append(request.content)
        return httpx.Response(200, content=raw_body)

    cfg = _make_system_config(tmp_path, max_schema_retries=0)
    pricing = _make_pricing_config(openai_input=2.0, openai_output=4.0)
    store = _FakeCostStore()
    router = ApiRouter(
        system_config=cfg,
        pricing_config=pricing,
        cost_store=store,
        api_keys={"openai": _dynamic_api_key()},
        transport=httpx.MockTransport(handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )

    with pytest.raises(RsiBaseError):
        router.complete_json(
            model="gpt-test",
            system_prompt="sys",
            user_prompt="user prompt payload",
            max_output_tokens=64,
        )

    assert len(store.records) == 1
    rec = store.records[0]
    assert rec.usage_estimated is True
    assert rec.cost_usd > 0.0
    expected_in = max(1, (len(captured_req_bytes[0]) + 1) // 2)
    expected_out = (len(raw_body) + 1) // 2
    assert rec.usage.uncached_input_tokens == expected_in
    assert rec.usage.output_tokens == expected_out
    assert router.get_run_spent_usd() == pytest.approx(rec.cost_usd, rel=1e-9)


def test_api_router_http_error_retry_exhaustion_redacts_secrets(tmp_path: Path) -> None:
    secret_key = _dynamic_api_key("sk-proj-")
    proxy_user_pass = "alice_" + "secret123"
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        leak_url = (
            "https://"
            + proxy_user_pass
            + ":pw"
            + "@proxy.example.invalid/?api_key="
            + secret_key
        )
        raise httpx.ConnectError(f"Connection failed to {leak_url}", request=request)

    cfg = _make_system_config(tmp_path, max_http_retries=1)
    pricing = _make_pricing_config()
    store = _FakeCostStore()
    router = ApiRouter(
        system_config=cfg,
        pricing_config=pricing,
        cost_store=store,
        api_keys={"openai": secret_key},
        transport=httpx.MockTransport(handler),
        base_urls={"openai": "https://openai.example.invalid/v1"},
    )

    with pytest.raises(RsiBaseError) as exc_info:
        router.complete_json(
            model="gpt-test",
            system_prompt="sys",
            user_prompt="usr",
            max_output_tokens=64,
        )

    assert attempts == 2
    err_msg = str(exc_info.value)
    assert secret_key not in err_msg
    assert proxy_user_pass not in err_msg
    assert contains_sensitive_data(err_msg) == []


@pytest.mark.parametrize("mock_model", ["mock-reasoning", "mock-coding"])
def test_api_router_mock_provider_deterministic_json_and_nonzero_billing(
    tmp_path: Path,
    mock_model: str,
) -> None:
    cfg = _make_system_config(tmp_path)
    pricing = _make_pricing_config()
    store = _FakeCostStore()
    router = ApiRouter(
        system_config=cfg,
        pricing_config=pricing,
        cost_store=store,
    )

    res1 = router.complete_json(
        model=mock_model,
        system_prompt="You are a deterministic mock planner.",
        user_prompt="Generate edit for track_a.",
        max_output_tokens=64,
    )
    res2 = router.complete_json(
        model=mock_model,
        system_prompt="You are a deterministic mock planner.",
        user_prompt="Generate edit for track_a.",
        max_output_tokens=64,
    )

    assert isinstance(res1, dict)
    assert len(res1) > 0
    assert res1 == res2
    assert len(store.records) == 2
    assert all(r.provider == "mock" for r in store.records)
    assert all(r.cost_usd > 0.0 for r in store.records)
    assert router.get_run_spent_usd() == pytest.approx(
        sum(r.cost_usd for r in store.records), rel=1e-9
    )


# ---------------------------------------------------------------------------
# 2. HarnessRegistry (M2) tests
# ---------------------------------------------------------------------------


def test_harness_registry_init_candidate_load_sync_and_reconcile(tmp_path: Path) -> None:
    source_repo = _build_source_repo_with_harnesses(tmp_path / "source_repo")
    workspace_root = tmp_path / "workspace"

    registry = HarnessRegistry(workspace_root=workspace_root, source_repo_root=source_repo)
    assert isinstance(registry, HarnessRegistryProtocol)

    active_sha = registry.init_or_open(TrackId.TRACK_A)
    assert len(active_sha) == 40
    # Idempotent re-open returns same active SHA
    assert registry.init_or_open(TrackId.TRACK_A) == active_sha

    harness_repo = workspace_root / "track_a" / "harness_repo"
    assert harness_repo.is_dir()
    assert _git(harness_repo, "rev-parse", "refs/heads/active") == active_sha
    email = _git(harness_repo, "config", "user.email")
    assert email.endswith(("@users.noreply.github.com", "@example.com", ".invalid"))

    # Mirrors shared + track_a only, excluding track_b and tracks/
    active_files = registry.load_harness(TrackId.TRACK_A, "active")
    assert "harnesses/shared/constitution.md" in active_files
    assert "harnesses/track_a_llm/system_prompt.md" in active_files
    assert not any("track_b_vision" in k for k in active_files)
    assert not any(k.startswith("tracks/") for k in active_files)

    # Candidate commit moves cand-r1 without moving refs/heads/active
    proposal = HarnessRevisionProposal(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        file_updates={
            "harnesses/track_a_llm/system_prompt.md": "# Track A System Prompt\nCandidate v1.\n"
        },
        rationale="Sharpen failure-slice synthesis",
    )
    cand_sha = registry.commit_candidate_revision(TrackId.TRACK_A, 1, proposal)
    assert len(cand_sha) == 40
    assert cand_sha != active_sha
    assert _git(harness_repo, "rev-parse", "refs/heads/active") == active_sha
    assert _git(harness_repo, "rev-parse", "refs/heads/cand-r1") == cand_sha

    # load_harness reads pinned git objects from both active and cand-r1
    loaded_active = registry.load_harness(TrackId.TRACK_A, "active")
    loaded_cand = registry.load_harness(TrackId.TRACK_A, "cand-r1")
    assert "Initial A prompt." in loaded_active["harnesses/track_a_llm/system_prompt.md"]
    assert "Candidate v1." in loaded_cand["harnesses/track_a_llm/system_prompt.md"]
    assert (
        loaded_cand["harnesses/shared/constitution.md"]
        == loaded_active["harnesses/shared/constitution.md"]
    )

    # sync_active_and_cleanup aligns active and deletes cand-r1
    registry.sync_active_and_cleanup(TrackId.TRACK_A, cand_sha, 1)
    assert _git(harness_repo, "rev-parse", "refs/heads/active") == cand_sha
    check_cand = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", "refs/heads/cand-r1"],
        cwd=harness_repo,
    )
    assert check_cand.returncode != 0

    # Create orphan cand-r* refs and drift active, then reconcile_active_ref
    _git(harness_repo, "update-ref", "refs/heads/cand-r9", cand_sha)
    _git(harness_repo, "update-ref", "refs/heads/cand-r42", active_sha)
    _git(harness_repo, "update-ref", "refs/heads/active", active_sha)

    registry.reconcile_active_ref(TrackId.TRACK_A, cand_sha)
    assert _git(harness_repo, "rev-parse", "refs/heads/active") == cand_sha
    refs_out = _git(harness_repo, "for-each-ref", "--format=%(refname)", "refs/heads/")
    assert "refs/heads/cand-r9" not in refs_out
    assert "refs/heads/cand-r42" not in refs_out


# ---------------------------------------------------------------------------
# 3. MetaEvolver (M3) tests
# ---------------------------------------------------------------------------


def _make_experiment(
    experiment_id: int,
    *,
    score: float,
    valid: bool = True,
    ab_arm: str = "base",
    meta_revision_id: int = 1,
    code_commit_hash: str = _HEX40_CODE_0,
    harness_commit_hash: str = _HEX40_A,
    effective_fps: float = 50.0,
    peak_vram_mb: float = 256.0,
    benchmark_id: str = "ci_mock_a",
    track_id: TrackId = TrackId.TRACK_A,
) -> ExperimentRecord:
    return ExperimentRecord(
        experiment_id=experiment_id,
        track_id=track_id,
        benchmark_id=benchmark_id,
        island_id=f"ab-{ab_arm}-r{meta_revision_id}",
        axis_id="harness_prompt",
        code_commit_hash=code_commit_hash,
        harness_commit_hash=harness_commit_hash,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
        primary_score=score,
        effective_fps=effective_fps,
        peak_vram_mb=peak_vram_mb,
        vram_scope="cpu_mock_zero",
        valid=valid,
        ab_arm=ab_arm,  # type: ignore[arg-type]
        meta_revision_id=meta_revision_id,
        created_utc="2026-01-01T00:00:00Z",
    )


class _CallLogLedger:
    def __init__(
        self,
        *,
        state: FsmStateRecord,
        anchor_frontier: float = 0.5,
        base_records: Sequence[ExperimentRecord] = (),
        cand_records: Sequence[ExperimentRecord] = (),
        call_log: list[str] | None = None,
    ) -> None:
        self.state = state
        self.anchor_frontier = anchor_frontier
        self.base_records = list(base_records)
        self.cand_records = list(cand_records)
        self.decisions: list[MetaRevisionDecision] = []
        self.call_log = call_log if call_log is not None else []

    def get_daily_cost(self, utc_date: str) -> float:
        return 0.0

    def record_api_cost(self, record: ApiCostRecord) -> None:
        return None

    def record_experiment(
        self, report: EvalReport, *, axis_id: str, created_utc: str | None = None
    ) -> int:
        return 1

    def record_baseline(
        self, *, track_id: TrackId, benchmark_id: str, baseline_name: str, report: EvalReport
    ) -> int:
        return 1

    def get_fsm_state(
        self, track_id: TrackId, *, default_harness_commit: str = ""
    ) -> FsmStateRecord:
        return self.state

    def upsert_fsm_state(self, state: FsmStateRecord) -> None:
        self.call_log.append("upsert_fsm_state")
        self.state = state

    def get_ab_arm_experiments(
        self, track_id: TrackId, benchmark_id: str, meta_revision_id: int
    ) -> tuple[list[ExperimentRecord], list[ExperimentRecord]]:
        base = sorted(
            [r for r in self.base_records if r.meta_revision_id == meta_revision_id],
            key=lambda r: r.experiment_id,
        )
        cand = sorted(
            [r for r in self.cand_records if r.meta_revision_id == meta_revision_id],
            key=lambda r: r.experiment_id,
        )
        return base, cand

    def get_latest_island_commit(
        self, track_id: TrackId, benchmark_id: str, island_id: str
    ) -> str | None:
        return None

    def get_anchor_frontier_score(self, track_id: TrackId, benchmark_id: str) -> float:
        return self.anchor_frontier

    def get_best_valid_ab_candidate(
        self, track_id: TrackId, benchmark_id: str, meta_revision_id: int
    ) -> ExperimentRecord | None:
        valid_cand = [
            r for r in self.cand_records if r.meta_revision_id == meta_revision_id and r.valid
        ]
        if not valid_cand:
            return None
        return max(
            valid_cand,
            key=lambda r: (r.primary_score, r.effective_fps, -r.peak_vram_mb, -r.experiment_id),
        )

    def commit_meta_decision(
        self, decision: MetaRevisionDecision, new_state: FsmStateRecord
    ) -> None:
        self.call_log.append("commit_meta_decision")
        self.decisions.append(decision)
        self.state = new_state

    def prune_non_frontier_artifacts(
        self, workspace_root: Path, protected_paths: Sequence[Path]
    ) -> list[Path]:
        return []


class _CallLogHarnessRegistry:
    def __init__(self, call_log: list[str] | None = None) -> None:
        self.active_commit = _HEX40_A
        self.cand_commit = _HEX40_B
        self.call_log = call_log if call_log is not None else []
        self.synced_args: list[tuple[TrackId, str, int]] = []

    def init_or_open(self, track_id: TrackId) -> str:
        return self.active_commit

    def commit_candidate_revision(
        self, track_id: TrackId, rev_id: int, proposal: HarnessRevisionProposal
    ) -> str:
        self.call_log.append("commit_candidate_revision")
        return self.cand_commit

    def load_harness(self, track_id: TrackId, ref: str) -> dict[str, str]:
        return {"harnesses/track_a_llm/system_prompt.md": "prompt"}

    def sync_active_and_cleanup(
        self, track_id: TrackId, active_commit: str, rev_id: int
    ) -> None:
        self.call_log.append("sync_active_and_cleanup")
        self.synced_args.append((track_id, active_commit, rev_id))
        self.active_commit = active_commit

    def reconcile_active_ref(self, track_id: TrackId, active_commit: str) -> None:
        self.active_commit = active_commit


class _CallLogRatchet:
    def __init__(
        self,
        tmp_path: Path,
        *,
        frontier_commit: str = _HEX40_CODE_0,
        call_log: list[str] | None = None,
    ) -> None:
        self.tmp_path = tmp_path
        self.frontier_commit = frontier_commit
        self.call_log = call_log if call_log is not None else []
        self.advanced_commits: list[tuple[TrackId, str, str]] = []
        self.cleaned_revs: list[tuple[TrackId, int]] = []

    def init_or_open(self, track_id: TrackId, benchmark_ids: Sequence[str]) -> str:
        return self.frontier_commit

    def get_frontier_commit(self, track_id: TrackId, benchmark_id: str) -> str:
        return self.frontier_commit

    def advance_frontier(self, track_id: TrackId, benchmark_id: str, commit_hash: str) -> None:
        self.call_log.append("advance_frontier")
        self.advanced_commits.append((track_id, benchmark_id, commit_hash))
        self.frontier_commit = commit_hash

    def prepare_island(
        self, track_id: TrackId, benchmark_id: str, island_id: str, target_commit: str
    ) -> Path:
        return self.tmp_path / f"island-{island_id}"

    def prepare_ab_worktrees(
        self, track_id: TrackId, rev_id: int, anchor_commit: str
    ) -> tuple[Path, Path]:
        self.call_log.append("prepare_ab_worktrees")
        return (self.tmp_path / f"ab-base-r{rev_id}", self.tmp_path / f"ab-cand-r{rev_id}")

    def cleanup_ab_worktrees(self, track_id: TrackId, rev_id: int) -> None:
        self.call_log.append("cleanup_ab_worktrees")
        self.cleaned_revs.append((track_id, rev_id))

    def reconcile_islands(
        self, track_id: TrackId, benchmark_id: str, island_targets: dict[str, str]
    ) -> None:
        return None


def _sample_harness_proposal(benchmark_id: str = "ci_mock_a") -> HarnessRevisionProposal:
    return HarnessRevisionProposal(
        track_id=TrackId.TRACK_A,
        benchmark_id=benchmark_id,
        file_updates={"harnesses/track_a_llm/system_prompt.md": "# Prompt\nImproved\n"},
        rationale="Improve search focus",
    )


def test_meta_evolver_fsm_transitions_and_cooldown_lifecycle(tmp_path: Path) -> None:
    cfg = _make_system_config(tmp_path, cooldown_cycles=2, max_consecutive_rollbacks=2)
    initial_state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="IDLE",
        active_harness_commit=_HEX40_A,
    )
    ledger = _CallLogLedger(state=initial_state, anchor_frontier=0.55)
    harness_reg = _CallLogHarnessRegistry()
    ratchet = _CallLogRatchet(tmp_path, frontier_commit=_HEX40_CODE_0)
    assert isinstance(ledger, LedgerProtocol)
    assert isinstance(harness_reg, HarnessRegistryProtocol)
    assert isinstance(ratchet, IslandRatchetProtocol)

    evolver = MetaEvolver(
        config=cfg,
        ledger=ledger,
        harness_registry=harness_reg,
        ratchet=ratchet,
    )
    assert isinstance(evolver, MetaEvolverProtocol)

    # evaluate in IDLE -> MetaStateTransitionError
    with pytest.raises(MetaStateTransitionError):
        evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")

    # propose in IDLE -> PENDING_AB_EVAL
    rev_id = evolver.propose_revision(TrackId.TRACK_A, "ci_mock_a", _sample_harness_proposal())
    assert rev_id >= 1
    assert ledger.state.status == "PENDING_AB_EVAL"
    assert ledger.state.ab_benchmark_id == "ci_mock_a"
    assert ledger.state.anchor_code_commit == _HEX40_CODE_0
    assert ledger.state.anchor_frontier == pytest.approx(0.55)
    assert ledger.state.cand_harness_commit == _HEX40_B

    # propose in PENDING_AB_EVAL -> MetaStateTransitionError
    with pytest.raises(MetaStateTransitionError):
        evolver.propose_revision(TrackId.TRACK_A, "ci_mock_a", _sample_harness_proposal())

    # evaluate with wrong benchmark_id -> MetaStateTransitionError
    with pytest.raises(MetaStateTransitionError):
        evolver.evaluate_pending_revision(TrackId.TRACK_A, "other_benchmark")

    # COOLDOWN lifecycle: cooldown_remaining=2 -> 1 -> 0 (IDLE, consecutive_rollbacks=0)
    ledger.state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="COOLDOWN",
        active_harness_commit=_HEX40_A,
        consecutive_rollbacks=2,
        cooldown_remaining=2,
    )
    with pytest.raises(MetaStateTransitionError):
        evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")

    with pytest.raises(MetaCooldownActiveError):
        evolver.propose_revision(TrackId.TRACK_A, "ci_mock_a", _sample_harness_proposal())
    state_1 = ledger.get_fsm_state(TrackId.TRACK_A)
    assert state_1.status == "COOLDOWN"
    assert state_1.cooldown_remaining == 1

    with pytest.raises(MetaCooldownActiveError):
        evolver.propose_revision(TrackId.TRACK_A, "ci_mock_a", _sample_harness_proposal())
    state_2 = ledger.get_fsm_state(TrackId.TRACK_A)
    assert state_2.status == "IDLE"
    assert state_2.cooldown_remaining == 0
    assert state_2.consecutive_rollbacks == 0

    # Now IDLE again -> propose_revision succeeds
    rev_id_2 = evolver.propose_revision(TrackId.TRACK_A, "ci_mock_a", _sample_harness_proposal())
    assert rev_id_2 >= 1
    assert ledger.get_fsm_state(TrackId.TRACK_A).status == "PENDING_AB_EVAL"


def test_meta_evolver_insufficient_trials_keeps_pending_state(tmp_path: Path) -> None:
    cfg = _make_system_config(tmp_path, min_trials=3)
    call_log: list[str] = []
    ledger = _CallLogLedger(
        state=FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="PENDING_AB_EVAL",
            active_harness_commit=_HEX40_A,
            pending_revision_id=1,
            ab_benchmark_id="ci_mock_a",
            base_harness_commit=_HEX40_A,
            cand_harness_commit=_HEX40_B,
            anchor_code_commit=_HEX40_CODE_0,
            anchor_frontier=0.5,
        ),
        base_records=[
            _make_experiment(1, score=0.6, ab_arm="base"),
            _make_experiment(2, score=0.7, ab_arm="base"),
            _make_experiment(3, score=0.8, ab_arm="base"),
        ],
        cand_records=[
            _make_experiment(4, score=0.9, ab_arm="cand"),
            _make_experiment(5, score=0.9, ab_arm="cand"),
        ],
        call_log=call_log,
    )
    harness_reg = _CallLogHarnessRegistry(call_log=call_log)
    ratchet = _CallLogRatchet(tmp_path, call_log=call_log)
    evolver = MetaEvolver(cfg, ledger, harness_reg, ratchet)

    decision = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert decision.decision == "INSUFFICIENT_TRIALS"
    assert decision.new_status == "PENDING_AB_EVAL"
    assert ledger.state.status == "PENDING_AB_EVAL"
    assert "sync_active_and_cleanup" not in call_log
    assert "cleanup_ab_worktrees" not in call_log


def test_meta_evolver_early_vs_late_breakthrough_ols_and_3step_exit_order(
    tmp_path: Path,
) -> None:
    # Equal magnitude breakthrough (+0.4 over s_0=0.5) over n=4 trials:
    # Base (late): [0.5, 0.5, 0.5, 0.9] -> deltas [0, 0, 0, 0.4] -> k_base = 6*(1.6)/(4*5*9)
    # Cand (early): [0.9, 0.5, 0.5, 0.5] -> deltas [0.4]*4 -> k_cand = 6*(4.0)/(4*5*9)
    # Plus extra trailing base record (#5) that must be ignored via common prefix n=4.
    cfg = _make_system_config(tmp_path, min_trials=2, slope_epsilon=0.005)
    call_log: list[str] = []
    ledger = _CallLogLedger(
        state=FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="PENDING_AB_EVAL",
            active_harness_commit=_HEX40_A,
            pending_revision_id=1,
            ab_benchmark_id="ci_mock_a",
            base_harness_commit=_HEX40_A,
            cand_harness_commit=_HEX40_B,
            anchor_code_commit=_HEX40_CODE_0,
            anchor_frontier=0.5,
            consecutive_rollbacks=2,
        ),
        anchor_frontier=0.5,
        base_records=[
            _make_experiment(1, score=0.5, ab_arm="base", code_commit_hash=_HEX40_CODE_0),
            _make_experiment(2, score=0.5, ab_arm="base", code_commit_hash=_HEX40_CODE_0),
            _make_experiment(3, score=0.5, ab_arm="base", code_commit_hash=_HEX40_CODE_0),
            _make_experiment(4, score=0.9, ab_arm="base", code_commit_hash=_HEX40_CODE_0),
            _make_experiment(10, score=0.99, ab_arm="base", code_commit_hash=_HEX40_CODE_0),
        ],
        cand_records=[
            _make_experiment(5, score=0.9, ab_arm="cand", code_commit_hash=_HEX40_CODE_1),
            _make_experiment(6, score=0.5, ab_arm="cand", code_commit_hash=_HEX40_CODE_0),
            _make_experiment(7, score=0.5, ab_arm="cand", code_commit_hash=_HEX40_CODE_0),
            _make_experiment(8, score=0.5, ab_arm="cand", code_commit_hash=_HEX40_CODE_0),
        ],
        call_log=call_log,
    )
    harness_reg = _CallLogHarnessRegistry(call_log=call_log)
    ratchet = _CallLogRatchet(tmp_path, frontier_commit=_HEX40_CODE_0, call_log=call_log)
    evolver = MetaEvolver(cfg, ledger, harness_reg, ratchet)

    decision = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    expected_k_base = 6.0 * (4 * 0.4) / (4 * 5 * 9)
    expected_k_cand = 6.0 * ((1 + 2 + 3 + 4) * 0.4) / (4 * 5 * 9)

    assert decision.common_prefix_n == 4
    assert decision.k_base == pytest.approx(expected_k_base, rel=1e-9)
    assert decision.k_cand == pytest.approx(expected_k_cand, rel=1e-9)
    assert decision.k_cand > decision.k_base
    assert decision.delta_k == pytest.approx(expected_k_cand - expected_k_base, rel=1e-9)
    assert decision.r_valid == pytest.approx(1.0)
    assert decision.decision == "ACCEPT_MERGE"
    assert decision.new_status == "IDLE"
    assert decision.new_active_harness_commit == _HEX40_B
    assert decision.consecutive_rollbacks == 0
    assert decision.best_frontier_commit == _HEX40_CODE_1

    # Strict 3-step exit write order:
    # (1) advance_frontier -> (2) commit_meta_decision
    # -> (3) sync_active_and_cleanup & cleanup_ab_worktrees
    idx_adv = call_log.index("advance_frontier")
    idx_commit = call_log.index("commit_meta_decision")
    idx_sync = call_log.index("sync_active_and_cleanup")
    idx_clean = call_log.index("cleanup_ab_worktrees")
    assert idx_adv < idx_commit < idx_sync
    assert idx_commit < idx_clean


def test_meta_evolver_reject_flat_does_not_increment_rollbacks(tmp_path: Path) -> None:
    cfg = _make_system_config(
        tmp_path, min_trials=2, slope_epsilon=0.01, min_valid_rate_floor=0.6
    )
    ledger = _CallLogLedger(
        state=FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="PENDING_AB_EVAL",
            active_harness_commit=_HEX40_A,
            pending_revision_id=1,
            ab_benchmark_id="ci_mock_a",
            base_harness_commit=_HEX40_A,
            cand_harness_commit=_HEX40_B,
            anchor_code_commit=_HEX40_CODE_0,
            anchor_frontier=0.5,
            consecutive_rollbacks=1,
        ),
        anchor_frontier=0.5,
        base_records=[
            _make_experiment(1, score=0.6, ab_arm="base"),
            _make_experiment(2, score=0.6, ab_arm="base"),
        ],
        cand_records=[
            _make_experiment(3, score=0.6, ab_arm="cand"),
            _make_experiment(4, score=0.6, ab_arm="cand"),
        ],
    )
    harness_reg = _CallLogHarnessRegistry()
    ratchet = _CallLogRatchet(tmp_path)
    evolver = MetaEvolver(cfg, ledger, harness_reg, ratchet)

    decision = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert decision.decision == "REJECT_FLAT"
    assert decision.new_status == "IDLE"
    assert decision.new_active_harness_commit == _HEX40_A
    assert decision.consecutive_rollbacks == 1
    assert ledger.state.consecutive_rollbacks == 1


@pytest.mark.parametrize(
    ("cand_scores_valid", "initial_rollbacks", "expected_status", "expected_cooldown"),
    [
        # Negative slope regression below threshold -> IDLE, rollbacks += 1
        ([(0.5, True), (0.5, True)], 0, "IDLE", 0),
        # Low valid rate regression even with high valid score -> enters COOLDOWN at threshold=2
        ([(0.95, True), (0.95, False)], 1, "COOLDOWN", 2),
    ],
)
def test_meta_evolver_rollback_regression_and_cooldown_trigger(
    tmp_path: Path,
    cand_scores_valid: list[tuple[float, bool]],
    initial_rollbacks: int,
    expected_status: str,
    expected_cooldown: int,
) -> None:
    cfg = _make_system_config(
        tmp_path,
        min_trials=2,
        max_consecutive_rollbacks=2,
        cooldown_cycles=2,
        slope_epsilon=0.005,
        min_valid_rate_floor=0.6,
    )
    ledger = _CallLogLedger(
        state=FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="PENDING_AB_EVAL",
            active_harness_commit=_HEX40_A,
            pending_revision_id=1,
            ab_benchmark_id="ci_mock_a",
            base_harness_commit=_HEX40_A,
            cand_harness_commit=_HEX40_B,
            anchor_code_commit=_HEX40_CODE_0,
            anchor_frontier=0.5,
            consecutive_rollbacks=initial_rollbacks,
        ),
        anchor_frontier=0.5,
        base_records=[
            _make_experiment(1, score=0.7, valid=True, ab_arm="base"),
            _make_experiment(2, score=0.8, valid=True, ab_arm="base"),
        ],
        cand_records=[
            _make_experiment(
                3 + idx,
                score=score,
                valid=valid,
                ab_arm="cand",
                code_commit_hash=_HEX40_CODE_1 if valid else _HEX40_CODE_0,
            )
            for idx, (score, valid) in enumerate(cand_scores_valid)
        ],
    )
    harness_reg = _CallLogHarnessRegistry()
    ratchet = _CallLogRatchet(tmp_path)
    evolver = MetaEvolver(cfg, ledger, harness_reg, ratchet)

    decision = evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")
    assert decision.decision == "ROLLBACK_REGRESSION"
    assert decision.new_active_harness_commit == _HEX40_A
    assert decision.consecutive_rollbacks == initial_rollbacks + 1
    assert decision.new_status == expected_status
    assert decision.cooldown_remaining == expected_cooldown
    assert ledger.state.status == expected_status
    assert ledger.state.cooldown_remaining == expected_cooldown


# ---------------------------------------------------------------------------
# 4. CloudPlanner (M4) tests
# ---------------------------------------------------------------------------


class _FakeApiRouter:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload
        self.calls: list[dict[str, object]] = []

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_output_tokens: int | None = None,
        call_kind: str = "planner",
        json_schema: object | None = None,
    ) -> dict[str, object]:
        self.calls.append(
            {
                "model": model,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "max_output_tokens": max_output_tokens,
                "call_kind": call_kind,
                "json_schema": json_schema,
            }
        )
        return self.payload

    def get_run_spent_usd(self) -> float:
        return 0.01


def _sample_triplet() -> EvolutionDiffTriplet:
    return EvolutionDiffTriplet(
        triplet_id="trip-001",
        parent_node_id="node-0",
        child_node_id="node-1",
        track_id=TrackId.TRACK_A,
        axis_hint="harness_prompt",
        problem_slice="format_error",
        mechanism_delta="Enforce JSON schema reminder in local_prompt",
        expected_tradeoff="Negligible latency overhead",
        published_date="2025-11-01",
    )


def test_cloud_planner_propose_edit_returns_valid_single_file_hypothesis() -> None:
    response_payload: dict[str, object] = {
        "hypothesis_id": "hyp-101",
        "track_id": "track_a",
        "benchmark_id": "ci_mock_a",
        "axis_id": "harness_prompt",
        "parent_commit": _HEX40_CODE_0,
        "summary": "Boost retry score helper",
        "expected_primary_delta": 0.12,
        "expected_fps_delta": 0.0,
        "expected_vram_delta_mb": 0.0,
        "edit": {
            "target_file": "tracks/track_a_llm/local_harness.py",
            "evolve_block_content": "def score_boost(x: float) -> float:\n    return x + 0.25",
            "rationale": "Improve output format alignment",
        },
        "cited_triplet_ids": ["trip-001"],
    }
    fake_router = _FakeApiRouter(response_payload)
    planner = CloudPlanner(
        api_router=fake_router,
        model="gpt-test",
        max_output_tokens=512,
    )
    assert isinstance(planner, PlannerProtocol)

    allowed_files = (
        "tracks/track_a_llm/local_prompt.md",
        "tracks/track_a_llm/local_harness.py",
    )
    hypothesis = planner.propose_edit(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        axis_id="harness_prompt",
        parent_commit=_HEX40_CODE_0,
        allowed_files=allowed_files,
        file_contents={
            "tracks/track_a_llm/local_harness.py": (
                "# EVOLVE-BLOCK-START\ndef score_boost(x: float) -> float:\n"
                "    return x + 0.1\n# EVOLVE-BLOCK-END\n"
            ),
        },
        slice_summary=FailureSliceSummary(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            total_samples=20,
            error_buckets={"format_error": 4, "reasoning_error": 2},
            avg_primary_score=0.70,
            notes="Aggregated bucket rates only.",
        ),
        retrieved_triplets=[_sample_triplet()],
        harness_files={"harnesses/track_a_llm/system_prompt.md": "# Prompt\nBe concise.\n"},
    )

    assert isinstance(hypothesis, EvolutionHypothesis)
    assert hypothesis.track_id == TrackId.TRACK_A
    assert hypothesis.benchmark_id == "ci_mock_a"
    assert hypothesis.axis_id == "harness_prompt"
    assert hypothesis.parent_commit == _HEX40_CODE_0
    assert hypothesis.edit.target_file in allowed_files
    assert len(fake_router.calls) == 1
    assert fake_router.calls[0]["max_output_tokens"] == 512


@pytest.mark.parametrize("leak_kind", ["secret", "host_path", "pii_email", "raw_truth"])
def test_cloud_planner_rejects_sensitive_egress_before_calling_router(
    leak_kind: str,
) -> None:
    response_payload: dict[str, object] = {
        "hypothesis_id": "hyp-999",
        "track_id": "track_a",
        "benchmark_id": "ci_mock_a",
        "axis_id": "harness_prompt",
        "parent_commit": _HEX40_CODE_0,
        "summary": "Should never execute",
        "expected_primary_delta": 0.1,
        "edit": {
            "target_file": "tracks/track_a_llm/local_harness.py",
            "evolve_block_content": "WEIGHT = 1.0",
            "rationale": "Unreachable",
        },
    }
    fake_router = _FakeApiRouter(response_payload)
    planner = CloudPlanner(api_router=fake_router, model="gpt-test")

    if leak_kind == "secret":
        bad_note = "Leak token: " + _dynamic_api_key("sk-proj-")
    elif leak_kind == "host_path":
        bad_note = "Read from " + "/" + "Users" + "/alice/private/dataset.jsonl"
    elif leak_kind == "pii_email":
        bad_note = "Author: " + "alice_internal" + "@private-corp.org"
    else:
        bad_note = json.dumps(
            {
                "sample_id": "sample_001",
                "ground_truth": "exact_validation_label_42",
                "truth_path": "eval_readonly/datasets/ood_bench_llm_truth.jsonl",
            }
        )

    with pytest.raises(CloudEgressPrivacyError):
        planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            axis_id="harness_prompt",
            parent_commit=_HEX40_CODE_0,
            allowed_files=("tracks/track_a_llm/local_harness.py",),
            file_contents={"tracks/track_a_llm/local_harness.py": "WEIGHT = 0.5\n"},
            slice_summary=FailureSliceSummary(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                total_samples=10,
                error_buckets={"format_error": 3},
                avg_primary_score=0.7,
                notes=bad_note,
            ),
            retrieved_triplets=[_sample_triplet()],
            harness_files={"harnesses/track_a_llm/system_prompt.md": "# Prompt\nSafe.\n"},
        )

    assert len(fake_router.calls) == 0


def test_cloud_planner_rejects_out_of_whitelist_target_file() -> None:
    response_payload: dict[str, object] = {
        "hypothesis_id": "hyp-bad-target",
        "track_id": "track_a",
        "benchmark_id": "ci_mock_a",
        "axis_id": "harness_prompt",
        "parent_commit": _HEX40_CODE_0,
        "summary": "Attempt out-of-axis edit",
        "expected_primary_delta": 0.1,
        "edit": {
            "target_file": "tracks/track_a_llm/runner.py",
            "evolve_block_content": "print('escape')",
            "rationale": "Frozen file violation",
        },
    }
    fake_router = _FakeApiRouter(response_payload)
    planner = CloudPlanner(api_router=fake_router, model="gpt-test")

    with pytest.raises((RsiBaseError, ValueError)):
        planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            axis_id="harness_prompt",
            parent_commit=_HEX40_CODE_0,
            allowed_files=("tracks/track_a_llm/local_harness.py",),
            file_contents={"tracks/track_a_llm/local_harness.py": "WEIGHT = 0.5\n"},
            slice_summary=FailureSliceSummary(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                total_samples=10,
                error_buckets={"format_error": 2},
                avg_primary_score=0.8,
            ),
            retrieved_triplets=[_sample_triplet()],
            harness_files={"harnesses/track_a_llm/system_prompt.md": "# Prompt\nSafe.\n"},
        )


def test_batch2_harness_registry_ref_injection_and_meta_evolver_global_rev_id(
    tmp_path: Path,
) -> None:
    """Verify Batch 2: HarnessRegistry rejects -flag refs & MetaEvolver rev_ids never collide."""
    from src.contracts.exceptions import ReadOnlyViolationError
    from src.contracts.schemas.meta_review import FsmStateRecord, HarnessRevisionProposal

    src_root = tmp_path / "src_repo"
    (src_root / "harnesses" / "shared").mkdir(parents=True)
    (src_root / "harnesses" / "shared" / "constitution.md").write_text("# C\n", encoding="utf-8")
    (src_root / "harnesses" / "track_a_llm").mkdir(parents=True)
    (src_root / "harnesses" / "track_a_llm" / "system_prompt.md").write_text(
        "# A\n", encoding="utf-8"
    )
    (src_root / "harnesses" / "track_b_vision").mkdir(parents=True)
    (src_root / "harnesses" / "track_b_vision" / "system_prompt.md").write_text(
        "# B\n", encoding="utf-8"
    )

    reg = HarnessRegistry(tmp_path / "ws", src_root)
    active_a = reg.init_or_open(TrackId.TRACK_A)
    active_b = reg.init_or_open(TrackId.TRACK_B)
    with pytest.raises(ReadOnlyViolationError):
        reg.load_harness(TrackId.TRACK_A, "--all")
    with pytest.raises(ReadOnlyViolationError):
        reg.reconcile_active_ref(TrackId.TRACK_A, "-bad-ref")

    # MetaEvolver cross-track revision IDs must not collide even without LedgerQueryProtocol
    cfg = _make_system_config(tmp_path).model_copy(update={"outer_coordinator_frozen": False})
    state_a = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="IDLE",
        active_harness_commit=active_a,
    )
    state_b = FsmStateRecord(
        track_id=TrackId.TRACK_B,
        status="IDLE",
        active_harness_commit=active_b,
    )

    class _MultiTrackLedger(_CallLogLedger):
        def __init__(self) -> None:
            super().__init__(state=state_a)
            self._states: dict[TrackId, FsmStateRecord] = {
                TrackId.TRACK_A: state_a,
                TrackId.TRACK_B: state_b,
            }

        def get_fsm_state(
            self, track_id: TrackId, *, default_harness_commit: str = ""
        ) -> FsmStateRecord:
            return self._states[track_id]

        def upsert_fsm_state(self, state: FsmStateRecord) -> None:
            self._states[state.track_id] = state

    ledger = _MultiTrackLedger()
    ratchet = _CallLogRatchet(tmp_path)
    evolver = MetaEvolver(cfg, ledger, reg, ratchet)
    rev_a = evolver.propose_revision(
        TrackId.TRACK_A,
        "ci_mock_a",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            file_updates={"harnesses/track_a_llm/system_prompt.md": "# A v2\n"},
            rationale="Update A",
        ),
    )
    rev_b = evolver.propose_revision(
        TrackId.TRACK_B,
        "ci_mock_b",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_B,
            benchmark_id="ci_mock_b",
            file_updates={"harnesses/track_b_vision/system_prompt.md": "# B v2\n"},
            rationale="Update B",
        ),
    )
    assert rev_a != rev_b
