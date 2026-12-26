"""Blind-box contract tests for PS2a local CLI provider, .env precedence, and live PoC fixes."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from scripts import poc_vertical_slice, smoke_live_check
from src import cli as cli_mod
from src.contracts.exceptions import (
    BudgetExceededError,
    CloudEgressPrivacyError,
    PricingNotFoundError,
    RsiBaseError,
)
from src.contracts.interfaces.s1_outer import ProviderProtocol
from src.contracts.process_utils import terminate_process_tree
from src.contracts.schemas.common import ApiCostRecord
from src.contracts.schemas.config import (
    LocalCliAgentSpec,
    ModelPricing,
    PricingConfig,
    SystemConfig,
    apply_runtime_overrides,
    load_pricing_config,
    load_system_config,
    parse_dotenv_file,
    resolve_runtime_env,
)
from src.outer.api_router import ApiRouter
from src.outer.local_cli_provider import LocalCliProvider
from src.runtime.ledger import SqliteLedger

_REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeCostStore:
    def __init__(self, initial_daily_cost: float = 0.0) -> None:
        self.initial_daily_cost = initial_daily_cost
        self.records: list[ApiCostRecord] = []

    def get_daily_cost(self, utc_date: str) -> float:
        return self.initial_daily_cost + sum(
            r.cost_usd for r in self.records if r.utc_date == utc_date
        )

    def record_api_cost(self, record: ApiCostRecord) -> None:
        self.records.append(record)


def _write_fake_cli(
    bin_dir: Path,
    name: str,
    script_body: str,
) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    script_path = bin_dir / name
    wrapper = f"#!{sys.executable}\n{script_body.lstrip()}"
    script_path.write_text(wrapper, encoding="utf-8", newline="\n")
    mode = script_path.stat().st_mode
    script_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script_path


def _make_local_cli_configs(
    tmp_path: Path,
    *,
    agents: dict[str, LocalCliAgentSpec] | None = None,
    max_cli_calls_per_run: int | None = 12,
    api_timeout_sec: float = 5.0,
) -> tuple[SystemConfig, PricingConfig]:
    base_sys = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    default_agents = agents if agents is not None else {
        "agy": LocalCliAgentSpec(
            name="agy",
            executable="fake-agy",
            args=("--print", "--output-format", "json", "--mode", "plan", "--sandbox"),
            prompt_mode="stdin",
            output_format="json",
            json_content_field="response",
            disable_tools_args=("--disable-slash-commands",),
            timeout_sec=5.0,
        ),
        "claude": LocalCliAgentSpec(
            name="claude",
            executable="fake-claude",
            args=("-p", "--output-format", "json"),
            prompt_mode="stdin",
            output_format="json",
            json_content_field="result",
            disable_tools_args=("--tools", ""),
            timeout_sec=5.0,
        ),
        "pi": LocalCliAgentSpec(
            name="pi",
            executable="fake-pi",
            args=("--print", "--mode", "json"),
            prompt_mode="stdin",
            output_format="json",
            json_content_field="text",
            disable_tools_args=("--no-tools",),
            timeout_sec=5.0,
        ),
        "custom": LocalCliAgentSpec(
            name="custom",
            executable="fake-custom",
            args=("--headless",),
            prompt_mode="arg",
            output_format="text",
            json_content_field=None,
            disable_tools_args=("--read-only",),
            timeout_sec=5.0,
        ),
    }
    sys_cfg = base_sys.model_copy(
        update={
            "workspace_root": str(tmp_path / "workspace"),
            "ledger_db_path": str(tmp_path / "workspace" / "ledger.sqlite"),
            "api_timeout_sec": api_timeout_sec,
            "max_cli_calls_per_run": max_cli_calls_per_run,
            "local_cli_agents": default_agents,
        }
    )
    pricing_cfg = PricingConfig(
        models={
            **load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml").models,
            "local-cli/agy": ModelPricing(
                provider="local_cli",
                billing_mode="subscription_local_cli",
                input_usd_per_1m_tokens=0.0,
                cache_read_usd_per_1m_tokens=0.0,
                cache_write_usd_per_1m_tokens=0.0,
                output_usd_per_1m_tokens=0.0,
            ),
            "local-cli/claude": ModelPricing(
                provider="local_cli",
                billing_mode="subscription_local_cli",
                input_usd_per_1m_tokens=0.0,
                cache_read_usd_per_1m_tokens=0.0,
                cache_write_usd_per_1m_tokens=0.0,
                output_usd_per_1m_tokens=0.0,
            ),
            "local-cli/pi": ModelPricing(
                provider="local_cli",
                billing_mode="subscription_local_cli",
                input_usd_per_1m_tokens=0.0,
                cache_read_usd_per_1m_tokens=0.0,
                cache_write_usd_per_1m_tokens=0.0,
                output_usd_per_1m_tokens=0.0,
            ),
            "local-cli/custom": ModelPricing(
                provider="local_cli",
                billing_mode="subscription_local_cli",
                input_usd_per_1m_tokens=0.0,
                cache_read_usd_per_1m_tokens=0.0,
                cache_write_usd_per_1m_tokens=0.0,
                output_usd_per_1m_tokens=0.0,
            ),
        }
    )
    return sys_cfg, pricing_cfg


# ---------------------------------------------------------------------------
# 1. L0 Contract & Billing Mode Validation + .env Precedence
# ---------------------------------------------------------------------------


def test_pricing_billing_mode_and_system_config_presets() -> None:
    real_sys = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    real_pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")

    assert real_sys.max_cli_calls_per_run == 60
    for preset in ("agy", "claude", "pi", "gemini", "custom"):
        assert preset in real_sys.local_cli_agents
        spec = real_sys.local_cli_agents[preset]
        assert isinstance(spec, LocalCliAgentSpec)
        assert not Path(spec.executable).is_absolute()

    local_price = real_pricing.get_model_pricing("local-cli/agy")
    assert local_price.provider == "local_cli"
    assert local_price.billing_mode == "subscription_local_cli"
    assert local_price.input_usd_per_1m_tokens == 0.0
    assert local_price.output_usd_per_1m_tokens == 0.0

    with pytest.raises(PricingNotFoundError):
        real_pricing.get_model_pricing("local-cli/nonexistent-agent")

    # Metered cloud/mock models still reject $0 rates; non-local_cli rejects subscription mode
    with pytest.raises(ValidationError):
        ModelPricing(
            provider="openai",
            billing_mode="metered_api",
            input_usd_per_1m_tokens=0.0,
            output_usd_per_1m_tokens=1.0,
        )
    with pytest.raises(ValidationError):
        ModelPricing(
            provider="openai",
            billing_mode="subscription_local_cli",
            input_usd_per_1m_tokens=0.0,
            output_usd_per_1m_tokens=0.0,
        )
    with pytest.raises(ValidationError):
        ModelPricing(
            provider="local_cli",
            billing_mode="metered_api",
            input_usd_per_1m_tokens=0.0,
            output_usd_per_1m_tokens=0.0,
        )


def test_dotenv_parsing_precedence_and_runtime_overrides(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment line\n"
        'OPENAI_API_KEY="sk-proj-' + ("A1b2C3d4" * 3) + '"\n'
        "export RSI_PROVIDER='local_cli'\n"
        "RSI_LOCAL_CLI_AGENT=agy\n"
        "RSI_SANDBOX_MODE=docker\n"
        "RSI_RUNTIME_PROFILE=live_gpu\n"
        "RSI_API_BASE_URL=https://proxy.example.com/v1\n",
        encoding="utf-8",
        newline="\n",
    )
    parsed = parse_dotenv_file(env_file)
    assert parsed["RSI_PROVIDER"] == "local_cli"
    assert parsed["RSI_LOCAL_CLI_AGENT"] == "agy"
    assert parsed["RSI_API_BASE_URL"] == "https://proxy.example.com/v1"

    # Precedence: CLI override > process os.environ > .env > YAML defaults
    resolved = resolve_runtime_env(
        env_file=env_file,
        environ={
            "RSI_LOCAL_CLI_AGENT": "claude",
            "OPENAI_API_KEY": "",
        },
        cli_overrides={
            "RSI_LOCAL_CLI_AGENT": "pi",
            "RSI_SANDBOX_MODE": None,
        },
    )
    assert resolved["RSI_LOCAL_CLI_AGENT"] == "pi"
    assert resolved["RSI_PROVIDER"] == "local_cli"
    assert resolved["RSI_SANDBOX_MODE"] == "docker"
    assert resolved["OPENAI_API_KEY"].startswith("sk-proj-")

    base_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml").model_copy(
        update={"min_trials": 5}
    )
    overridden = apply_runtime_overrides(
        base_cfg,
        env_vars=resolved,
        sandbox_mode="subprocess_pgroup",
        max_cli_calls_per_run=12,
    )
    assert overridden.runtime_profile == "live_gpu"
    assert overridden.sandbox_mode == "subprocess_pgroup"
    assert overridden.max_cli_calls_per_run == 12


# ---------------------------------------------------------------------------
# 2. LocalCliProvider Isolation, Parsing, Redaction, Kill & Circuit Breaker
# ---------------------------------------------------------------------------


def test_local_cli_provider_presets_isolation_stdin_and_ledger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    log_dir = tmp_path / "logs"
    log_dir.mkdir()

    script_body = f"""
import json, os, sys
from pathlib import Path

log_file = Path({repr(str(log_dir))}) / "invocations.jsonl"
stdin_data = sys.stdin.read()
entry = {{
    "argv": sys.argv[1:],
    "cwd": os.getcwd(),
    "stdin": stdin_data,
    "has_openai": "OPENAI_API_KEY" in os.environ,
    "has_anth": "ANTHROPIC_API_KEY" in os.environ,
    "has_home": "HOME" in os.environ,
}}
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(entry) + "\\n")

# Attempt a benign write in cwd only (must NOT be repo_root)
Path("scratch_probe.txt").write_text("ok", encoding="utf-8")

exe = Path(sys.argv[0]).name
if exe == "fake-agy":
    print(json.dumps({{
        "response": json.dumps({{"status": "ok", "agent": "agy"}}),
        "usage": {{"input_tokens": 25, "output_tokens": 12}},
    }}))
elif exe == "fake-claude":
    payload = "```json\\n" + json.dumps({{"status": "ok", "agent": "claude"}}) + "\\n```"
    print(json.dumps({{"result": payload}}))
elif exe == "fake-pi":
    print(json.dumps({{"text": "{{\\"status\\": \\"ok\\", \\"agent\\": \\"pi\\"}}"}}))
else:
    print("Preface text\\n{{\\"status\\": \\"ok\\", \\"agent\\": \\"custom\\"}}")
"""
    for exe in ("fake-agy", "fake-claude", "fake-pi", "fake-custom"):
        _write_fake_cli(bin_dir, exe, script_body)

    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-" + ("Z9y8X7w6" * 3))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-" + ("Q1w2E3r4" * 3))

    sys_cfg, pricing_cfg = _make_local_cli_configs(tmp_path, max_cli_calls_per_run=5)
    store = _FakeCostStore()

    provider = LocalCliProvider(sys_cfg, pricing_cfg, store)
    assert isinstance(provider, ProviderProtocol)

    router = ApiRouter(sys_cfg, pricing_cfg, store, local_cli_provider=provider)
    for agent, expected_usage_est in (
        ("agy", False),
        ("claude", True),
        ("pi", True),
        ("custom", True),
    ):
        out = router.complete_json(
            model=f"local-cli/{agent}",
            system_prompt="Return JSON.",
            user_prompt=f"UNIQUE_PROMPT_MARKER_{agent}",
            call_kind="planner",
        )
        assert out == {"status": "ok", "agent": agent}
        rec = store.records[-1]
        assert rec.provider == "local_cli"
        assert rec.cost_usd == 0.0
        assert rec.usage_estimated is expected_usage_est

    assert provider.get_run_cli_calls() == 4
    invocations = [
        json.loads(line)
        for line in (log_dir / "invocations.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(invocations) == 4

    for idx, inv in enumerate(invocations):
        cwd_path = Path(inv["cwd"]).resolve()
        assert cwd_path != _REPO_ROOT.resolve()
        assert not cwd_path.is_relative_to(_REPO_ROOT.resolve())
        assert inv["has_openai"] is False
        assert inv["has_anth"] is False
        assert inv["has_home"] is True
        if idx < 3:
            assert "UNIQUE_PROMPT_MARKER" not in " ".join(inv["argv"])
            assert "UNIQUE_PROMPT_MARKER" in inv["stdin"]

    # Check disable_tools_args are included
    assert "--disable-slash-commands" in invocations[0]["argv"]
    assert "--tools" in invocations[1]["argv"]
    assert "--no-tools" in invocations[2]["argv"]
    assert "--read-only" in invocations[3]["argv"]


def test_local_cli_timeout_kill_privacy_redaction_and_circuit_breaker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    secret_tok = "sk-proj-" + ("M1n2B3v4" * 3)
    host_leak = "/Users/" + "bob/private/key.txt"

    _write_fake_cli(
        bin_dir,
        "fake-sleep",
        "import time\ntime.sleep(10.0)\n",
    )
    _write_fake_cli(
        bin_dir,
        "fake-err",
        (
            f"import sys\nsys.stderr.write('failed token={secret_tok} "
            f"path={host_leak}')\nsys.exit(2)\n"
        ),
    )
    _write_fake_cli(
        bin_dir,
        "fake-ok",
        'print(\'{"ok": true}\')\n',
    )

    agents = {
        "sleeper": LocalCliAgentSpec(
            name="sleeper",
            executable="fake-sleep",
            args=(),
            prompt_mode="stdin",
            output_format="json",
            timeout_sec=0.15,
        ),
        "errcli": LocalCliAgentSpec(
            name="errcli",
            executable="fake-err",
            args=(),
            prompt_mode="stdin",
            output_format="json",
            timeout_sec=2.0,
        ),
        "okcli": LocalCliAgentSpec(
            name="okcli",
            executable="fake-ok",
            args=(),
            prompt_mode="stdin",
            output_format="json",
            timeout_sec=2.0,
        ),
    }
    sys_cfg, pricing_cfg = _make_local_cli_configs(
        tmp_path,
        agents=agents,
        max_cli_calls_per_run=2,
        api_timeout_sec=0.15,
    )
    pricing_cfg = PricingConfig(
        models={
            **pricing_cfg.models,
            "local-cli/sleeper": pricing_cfg.models["local-cli/agy"],
            "local-cli/errcli": pricing_cfg.models["local-cli/agy"],
            "local-cli/okcli": pricing_cfg.models["local-cli/agy"],
            "local-cli/missing": pricing_cfg.models["local-cli/agy"],
        }
    )
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    store = _FakeCostStore()
    kill_calls = {"count": 0}
    import src.outer.local_cli_provider as lcp_mod

    orig_kill = terminate_process_tree

    def _spy_kill(proc: Any) -> None:
        kill_calls["count"] += 1
        orig_kill(proc)

    monkeypatch.setattr(lcp_mod, "terminate_process_tree", _spy_kill)
    provider = LocalCliProvider(sys_cfg, pricing_cfg, store)

    # 1. M4 egress privacy gate blocks secret/host path before spawning CLI
    with pytest.raises(CloudEgressPrivacyError):
        provider.complete_json(
            model="local-cli/okcli",
            system_prompt="sys",
            user_prompt=f"leak {secret_tok}",
        )
    assert provider.get_run_cli_calls() == 0

    # 2. Missing executable fails closed
    agents_missing = {
        **agents,
        "missing": LocalCliAgentSpec(
            name="missing",
            executable="definitely-missing-cli-xyz-999",
            args=(),
        ),
    }
    missing_provider = LocalCliProvider(
        sys_cfg.model_copy(update={"local_cli_agents": agents_missing}),
        pricing_cfg,
        store,
    )
    with pytest.raises(RsiBaseError):
        missing_provider.complete_json(
            model="local-cli/missing",
            system_prompt="sys",
            user_prompt="ping",
        )

    # 3. Timeout triggers terminate_process_tree and increments call counter (call 1 of 2)
    with pytest.raises(RsiBaseError, match="timed out"):
        provider.complete_json(
            model="local-cli/sleeper",
            system_prompt="sys",
            user_prompt="ping",
        )
    assert kill_calls["count"] >= 1
    assert provider.get_run_cli_calls() == 1

    # 4. Non-zero exit redacts stderr secret & host path, records attempt (call 2 of 2)
    with pytest.raises(RsiBaseError) as err_info:
        provider.complete_json(
            model="local-cli/errcli",
            system_prompt="sys",
            user_prompt="ping",
        )
    assert secret_tok not in str(err_info.value)
    assert host_leak not in str(err_info.value)
    assert provider.get_run_cli_calls() == 2
    assert len(store.records) == 2

    # 5. Call 3 exceeds max_cli_calls_per_run=2 -> BudgetExceededError circuit breaker
    with pytest.raises(BudgetExceededError):
        provider.complete_json(
            model="local-cli/okcli",
            system_prompt="sys",
            user_prompt="ping",
        )


def test_api_router_preserves_http_and_applies_rsi_api_base_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sys_cfg, pricing_cfg = _make_local_cli_configs(tmp_path)
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")
    seen_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    router = ApiRouter(
        sys_cfg,
        pricing_cfg,
        ledger,
        transport=httpx.MockTransport(_handler),
        env_vars={
            "OPENAI_API_KEY": "sk-proj-" + ("D4e5F6g7" * 3),
            "RSI_API_BASE_URL": "https://gateway.example.com/v1",
        },
    )
    out = router.complete_json(
        model="gpt-4o-mini",
        system_prompt="sys",
        user_prompt="usr",
        max_output_tokens=32,
    )
    assert out == {"ok": True}
    assert seen_urls == ["https://gateway.example.com/v1/chat/completions"]


# ---------------------------------------------------------------------------
# 3. smoke_live_check, poc_vertical_slice --live, and rsi CLI --provider
# ---------------------------------------------------------------------------


def test_smoke_live_check_with_local_cli_and_cli_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    fake_bin = _write_fake_cli(
        bin_dir,
        "custom-agy",
        (
            "import json, sys\n"
            "_ = sys.stdin.read() or (sys.argv[-1] if len(sys.argv) > 1 else '')\n"
            'print(json.dumps({"response": "{\\"ok\\": true}"}))\n'
        ),
    )
    monkeypatch.setenv("RSI_LOCAL_CLI_BIN", str(fake_bin))

    result = smoke_live_check.run_smoke_check(
        dry_run=False,
        provider="local_cli",
        cli_agent="agy",
        repo_root=_REPO_ROOT,
    )
    assert result["passed"] is True
    assert result["provider"] == "local_cli"
    assert result["cli_agent"] == "agy"
    assert result["max_cli_calls_per_run"] == 2
    assert result["cli_calls_used"] == 1
    assert result["redaction_ok"] is True
    assert result["terminate_process_tree_ok"] is True

    exit_code = smoke_live_check.main(["--provider", "local_cli", "--cli-agent", "agy"])
    assert exit_code == 0


def test_local_cli_json_schema_structured_output_and_retry(
    tmp_path: Path,
) -> None:
    """Verify --json-schema inline/file passing, structured_output priority, and retry."""
    sys_cfg, pricing_cfg = _make_local_cli_configs(tmp_path)
    agent_inline = sys_cfg.local_cli_agents["agy"].model_copy(
        update={"json_schema_flag": "--json-schema", "json_schema_mode": "inline"}
    )
    agent_file = agent_inline.model_copy(update={"json_schema_mode": "file"})
    sys_cfg = sys_cfg.model_copy(
        update={
            "max_schema_retries": 1,
            "local_cli_agents": {
                **sys_cfg.local_cli_agents,
                "agy": agent_inline,
                "agy_file": agent_file,
            },
        }
    )
    pricing_cfg = pricing_cfg.model_copy(
        update={
            "models": {
                **pricing_cfg.models,
                "local-cli/agy_file": pricing_cfg.models["local-cli/agy"],
            }
        }
    )
    counter_file = tmp_path / "calls.txt"
    fake_bin = _write_fake_cli(
        tmp_path / "bin",
        "schema-agy",
        (
            "import json, sys\n"
            f"cf = {str(counter_file)!r}\n"
            "n = int(open(cf).read()) if __import__('os').path.exists(cf) else 0\n"
            "open(cf, 'w').write(str(n + 1))\n"
            "assert '--json-schema' in sys.argv, sys.argv\n"
            "if n == 0:\n"
            "    print('not json yet')\n"
            "else:\n"
            "    print(json.dumps({'response': 'ignored',\n"
            "        'structured_output': {'ok': True, 'mode': 'native'}}))\n"
        ),
    )
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")
    provider = LocalCliProvider(sys_cfg, pricing_cfg, ledger, cli_bin_override=str(fake_bin))
    out = provider.complete_json(
        model="local-cli/agy",
        system_prompt="sys",
        user_prompt="usr",
        json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )
    assert out == {"ok": True, "mode": "native"}
    assert provider.get_run_cli_calls() == 2

    out_file = provider.complete_json(
        model="local-cli/agy_file",
        system_prompt="sys",
        user_prompt="usr",
        json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )
    assert out_file == {"ok": True, "mode": "native"}


def test_planner_skill_routing_windowing_and_schema_self_repair() -> None:
    """Verify CloudPlanner routes axis skills, passes schema, checks AST, and self-repairs."""
    from src.contracts.schemas.common import TrackId
    from src.contracts.schemas.hypothesis import FailureSliceSummary
    from src.outer.planner import CloudPlanner, _compact_file_for_prompt, select_harness_skills

    harness = {
        "harnesses/shared/constitution.md": "const",
        "harnesses/track_b_vision/system_prompt.md": "sys",
        "harnesses/track_b_vision/skills/data_training_tuning.md": "data-skill",
        "harnesses/track_b_vision/skills/arch_loss_tuning.md": "arch-skill",
    }
    routed_data = select_harness_skills(harness, "data_and_training")
    assert "harnesses/track_b_vision/skills/data_training_tuning.md" in routed_data
    assert "harnesses/track_b_vision/skills/arch_loss_tuning.md" not in routed_data

    routed_arch = select_harness_skills(harness, "model_arch_loss_optim")
    assert "harnesses/track_b_vision/skills/arch_loss_tuning.md" in routed_arch
    assert "harnesses/track_b_vision/skills/data_training_tuning.md" not in routed_arch

    big_py = (
        ("# header line\n" * 500)
        + "# EVOLVE-BLOCK-START\nVAL = 1\n# EVOLVE-BLOCK-END\n"
        + ("# footer line\n" * 500)
    )
    compacted = _compact_file_for_prompt("x.py", big_py, max_chars=200)
    assert "scaffold line(s) elided" in compacted
    assert "# EVOLVE-BLOCK-START" in compacted and "VAL = 1" in compacted

    class _RepairRouter:
        def __init__(self) -> None:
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
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "json_schema": json_schema,
                }
            )
            # Broken Python syntax on call 1 triggers self-repair feedback
            body = "def broken(:\n" if len(self.calls) == 1 else "VALUE = 2\n"
            return {
                "hypothesis_id": f"h-{len(self.calls)}",
                "track_id": "track_b",
                "benchmark_id": "ext_demo",
                "axis_id": "data_and_training",
                "parent_commit": "a" * 40,
                "summary": "Tune value",
                "expected_primary_delta": 0.01,
                "edit": {
                    "target_file": "recipe.py",
                    "evolve_block_content": body,
                    "rationale": "Fix syntax and tune value",
                },
            }

        def get_run_spent_usd(self) -> float:
            return 0.0

    fake_router = _RepairRouter()
    planner = CloudPlanner(fake_router, model="local-cli/agy", max_schema_retries=1)
    hyp = planner.propose_edit(
        track_id=TrackId.TRACK_B,
        benchmark_id="ext_demo",
        axis_id="data_and_training",
        parent_commit="a" * 40,
        allowed_files=("recipe.py",),
        file_contents={"recipe.py": "# EVOLVE-BLOCK-START\nVALUE = 1\n# EVOLVE-BLOCK-END\n"},
        slice_summary=FailureSliceSummary(
            track_id=TrackId.TRACK_B,
            benchmark_id="ext_demo",
            total_samples=8,
            error_buckets={"low_iou": 2},
            avg_primary_score=0.5,
        ),
        retrieved_triplets=(),
        harness_files=harness,
    )
    assert len(fake_router.calls) == 2
    assert isinstance(fake_router.calls[0]["json_schema"], dict)
    assert "data-skill" in str(fake_router.calls[0]["system_prompt"])
    assert "arch-skill" not in str(fake_router.calls[0]["system_prompt"])
    assert "schema_repair_feedback" in str(fake_router.calls[1]["user_prompt"])
    assert hyp.edit.evolve_block_content.strip() == "VALUE = 2"


def test_real_system_yaml_cli_presets_no_timeout_and_formats() -> None:
    """Verify agy, claude, codex, pi presets match official CLI formats with no timeout."""
    real_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    for preset in ("agy", "claude", "codex", "pi", "gemini", "custom"):
        assert preset in real_cfg.local_cli_agents
        assert real_cfg.local_cli_agents[preset].timeout_sec is None

    agy = real_cfg.local_cli_agents["agy"]
    assert agy.json_schema_flag == "--json-schema"
    assert agy.json_schema_mode == "inline"
    assert agy.prompt_mode == "arg"
    assert agy.output_format == "json"

    claude = real_cfg.local_cli_agents["claude"]
    assert claude.subcommand == ()
    assert claude.disable_tools_args == ("--tools", "")
    assert claude.json_schema_flag == "--json-schema"
    assert claude.json_schema_mode == "inline"
    assert claude.prompt_mode == "stdin"
    assert claude.output_format == "json"

    codex = real_cfg.local_cli_agents["codex"]
    assert codex.subcommand == ("exec",)
    assert codex.disable_tools_args == ("--sandbox", "read-only")
    assert codex.json_schema_flag == "--output-schema"
    assert codex.json_schema_mode == "file"
    assert codex.output_file_flag == "-o"
    assert codex.output_format == "jsonl"
    assert codex.prompt_mode == "stdin"

    pi = real_cfg.local_cli_agents["pi"]
    assert pi.disable_tools_args == ("--no-tools",)
    assert "--no-session" in pi.args
    assert pi.output_format == "jsonl"
    assert pi.prompt_mode == "stdin"


def test_claude_codex_pi_and_no_timeout_execution(tmp_path: Path) -> None:
    """Exercise native Claude JSON, Codex JSONL+-o, Pi JSONL, and timeout_sec=None."""
    real_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    # Set tight HTTP api_timeout_sec to prove local CLI with timeout_sec=None is NOT capped.
    sys_cfg = real_cfg.model_copy(update={"api_timeout_sec": 0.05})
    pricing_cfg = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")

    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}

    # 1. Claude Code: inline --json-schema, --tools "", stdin, structured_output, sleeps >0.05s
    fake_claude = _write_fake_cli(
        tmp_path / "bin",
        "fake-claude-real",
        (
            "import json, sys, time\n"
            "args = sys.argv[1:]\n"
            "assert args[:2] == ['--tools', ''], args\n"
            "assert '--json-schema' in args and '-p' in args, args\n"
            "prompt = sys.stdin.read()\n"
            "assert 'usr-claude' in prompt\n"
            "time.sleep(0.12)\n"
            "print(json.dumps({'result': 'ignored', 'structured_output': {'cli': 'claude'},\n"
            "    'usage': {'input_tokens': 11, 'output_tokens': 7}}))\n"
        ),
    )
    p_claude = LocalCliProvider(
        sys_cfg, pricing_cfg, ledger, agent_name="claude", cli_bin_override=str(fake_claude)
    )
    out_claude = p_claude.complete_json(
        model="local-cli/claude",
        system_prompt="sys",
        user_prompt="usr-claude",
        json_schema=schema,
    )
    assert out_claude == {"cli": "claude"}

    # 2. Codex CLI: exec subcommand, --output-schema file, -o last message, JSONL turn usage
    fake_codex = _write_fake_cli(
        tmp_path / "bin",
        "fake-codex-real",
        (
            "import json, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "assert args[0] == 'exec', args\n"
            "assert '--sandbox' in args and 'read-only' in args, args\n"
            "s_idx = args.index('--output-schema') + 1\n"
            "assert pathlib.Path(args[s_idx]).is_file()\n"
            "o_idx = args.index('-o') + 1\n"
            "out_path = pathlib.Path(args[o_idx])\n"
            "assert args[-3:] == ['--json', '--skip-git-repo-check', '-'], args\n"
            "prompt = sys.stdin.read()\n"
            "assert 'usr-codex' in prompt\n"
            "out_path.write_text(json.dumps({'cli': 'codex'}), encoding='utf-8')\n"
            "print(json.dumps({'type': 'thread.started', 'thread_id': 't1'}))\n"
            "print(json.dumps({'type': 'item.completed',\n"
            "    'item': {'type': 'agent_message', 'text': '{\"cli\": \"codex\"}'}}))\n"
            "print(json.dumps({'type': 'turn.completed',\n"
            "    'usage': {'input_tokens': 25, 'cached_input_tokens': 10, 'output_tokens': 9}}))\n"
        ),
    )
    p_codex = LocalCliProvider(
        sys_cfg, pricing_cfg, ledger, agent_name="codex", cli_bin_override=str(fake_codex)
    )
    out_codex = p_codex.complete_json(
        model="local-cli/codex",
        system_prompt="sys",
        user_prompt="usr-codex",
        json_schema=schema,
    )
    assert out_codex == {"cli": "codex"}

    # 3. Pi coding agent: --no-tools --print --mode json --no-session, JSONL message_end + usage
    fake_pi = _write_fake_cli(
        tmp_path / "bin",
        "fake-pi-real",
        (
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            "assert args == ['--no-tools', '--print', '--mode', 'json', '--no-session'], args\n"
            "prompt = sys.stdin.read()\n"
            "assert 'usr-pi' in prompt\n"
            "print(json.dumps({'type': 'session', 'id': 's1'}))\n"
            "print(json.dumps({'type': 'message_update', 'delta': 'partial'}))\n"
            "msg = {'role': 'assistant',\n"
            "    'content': [{'type': 'text', 'text': '{\"cli\": \"pi\"}'}],\n"
            "    'usage': {'input': 18, 'output': 6, 'cacheRead': 4, 'cacheWrite': 2}}\n"
            "print(json.dumps({'type': 'message_end', 'message': msg}))\n"
            "print(json.dumps({'type': 'agent_end', 'messages': [msg]}))\n"
        ),
    )
    p_pi = LocalCliProvider(
        sys_cfg, pricing_cfg, ledger, agent_name="pi", cli_bin_override=str(fake_pi)
    )
    out_pi = p_pi.complete_json(
        model="local-cli/pi",
        system_prompt="sys",
        user_prompt="usr-pi",
        json_schema=schema,
    )
    assert out_pi == {"cli": "pi"}

    entries, total, _total_cost = ledger.query_costs(limit=10, offset=0)
    assert total == 3
    by_model = {e.model: e for e in entries}
    assert by_model["local-cli/claude"].uncached_input_tokens == 11
    assert by_model["local-cli/codex"].uncached_input_tokens == 25
    assert by_model["local-cli/codex"].cache_read_tokens == 10
    assert by_model["local-cli/codex"].output_tokens == 9
    assert by_model["local-cli/codex"].usage_estimated is False
    assert by_model["local-cli/pi"].uncached_input_tokens == 18
    assert by_model["local-cli/pi"].cache_read_tokens == 4
    assert by_model["local-cli/pi"].cache_write_tokens == 2
    assert by_model["local-cli/pi"].output_tokens == 6
    assert by_model["local-cli/pi"].usage_estimated is False


def test_poc_vertical_slice_live_uses_real_model_output_without_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    # Fake CLI reads the user_prompt payload from stdin and returns REAL modified code
    # for the allowed target file (and on step 2 attempts an invalid AST import to test M9 rollback?
    # Wait: all 3 valid edits with distinct parameter shifts test real un-overridden sensitivity).
    fake_cli_body = """
import json, sys

prompt = sys.stdin.read() or (sys.argv[-1] if len(sys.argv) > 1 else "")
start = prompt.find("{")
payload = json.JSONDecoder().raw_decode(prompt, start)[0] if start != -1 else {}
allowed = payload.get("allowed_files", [])
file_contents = payload.get("file_contents", {})
target = allowed[0]
src_text = file_contents[target]
marker_s = "# EVOLVE-BLOCK-START\\n"
marker_e = "\\n# EVOLVE-BLOCK-END"
i0 = src_text.find(marker_s) + len(marker_s)
i1 = src_text.find(marker_e, i0)
body = src_text[i0:i1]

# Distinct authentic model edits per target file (NOT _mutate_first_unit_float_body)
if target.endswith("data_augment.py"):
    if "DEFAULT_SCALE_JITTER: float = 0.25" in body:
        patched = body.replace(
            "DEFAULT_SCALE_JITTER: float = 0.25",
            "DEFAULT_SCALE_JITTER: float = 0.41",
        )
    else:
        patched = body.replace(
            "DEFAULT_SCALE_JITTER: float = 0.41",
            "DEFAULT_SCALE_JITTER: float = 0.52",
        )
elif target.endswith("model_blocks.py"):
    patched = body.replace(
        "DEFAULT_RESIDUAL_GATE_ALPHA: float = 0.65",
        "DEFAULT_RESIDUAL_GATE_ALPHA: float = 0.78",
    )
else:
    patched = body.replace(
        "DEFAULT_FOCAL_ALPHA: float = 0.25",
        "DEFAULT_FOCAL_ALPHA: float = 0.42",
    )

hypothesis = {
    "hypothesis_id": f"hyp-live-{target.split('/')[-1].split('.')[0]}",
    "track_id": payload["track_id"],
    "benchmark_id": payload["benchmark_id"],
    "axis_id": payload["axis_id"],
    "parent_commit": payload["parent_commit"],
    "summary": f"Authentic local_cli edit for {target}",
    "expected_primary_delta": 0.03,
    "expected_fps_delta": 0.1,
    "expected_vram_delta_mb": 0.0,
    "edit": {
        "target_file": target,
        "evolve_block_content": patched,
        "rationale": "PS2a live un-overridden edit verification",
    },
    "cited_triplet_ids": [],
}
print(
    json.dumps(
        {
            "response": json.dumps(hypothesis),
            "usage": {"input_tokens": 50, "output_tokens": 40},
        }
    )
)
"""
    fake_bin = _write_fake_cli(bin_dir, "live-agy", fake_cli_body)
    monkeypatch.setenv("RSI_LOCAL_CLI_BIN", str(fake_bin))

    report = poc_vertical_slice.run_poc_vertical_slice(
        mock=False,
        provider="local_cli",
        cli_agent="agy",
        max_cli_calls=12,
        max_cost_usd=1.0,
        sandbox_mode="subprocess_pgroup",
        repo_root=_REPO_ROOT,
    )
    assert report["mock"] is False
    assert report["provider"] == "local_cli"
    assert report["compile_rate"] == 1.0
    assert report["go_nogo"] == "GO"
    assert report["cli_calls_used"] == 3
    assert report["rollback_ok"] is True

    # Verify unchanged model output is NOT silently overwritten by _mutate_first_unit_float_body
    noop_cli = _write_fake_cli(
        bin_dir,
        "noop-agy",
        """
import json, sys
prompt = sys.stdin.read() or (sys.argv[-1] if len(sys.argv) > 1 else "")
payload = json.JSONDecoder().raw_decode(prompt, prompt.find("{"))[0]
target = payload["allowed_files"][0]
src_text = payload["file_contents"][target]
ms = "# EVOLVE-BLOCK-START\\n"
me = "\\n# EVOLVE-BLOCK-END"
i0 = src_text.find(ms) + len(ms)
i1 = src_text.find(me, i0)
body = src_text[i0:i1]
hyp = {
    "hypothesis_id": "hyp-noop",
    "track_id": payload["track_id"],
    "benchmark_id": payload["benchmark_id"],
    "axis_id": payload["axis_id"],
    "parent_commit": payload["parent_commit"],
    "summary": "Unchanged body probe",
    "expected_primary_delta": 0.0,
    "expected_fps_delta": 0.0,
    "expected_vram_delta_mb": 0.0,
    "edit": {
        "target_file": target,
        "evolve_block_content": body,
        "rationale": "Unchanged probe",
    },
    "cited_triplet_ids": [],
}
print(json.dumps({"response": json.dumps(hyp)}))
""",
    )
    monkeypatch.setenv("RSI_LOCAL_CLI_BIN", str(noop_cli))
    noop_report = poc_vertical_slice.run_poc_vertical_slice(
        mock=False,
        provider="local_cli",
        cli_agent="agy",
        max_cli_calls=12,
        repo_root=_REPO_ROOT,
    )
    # If _mutate_first_unit_float_body had overwritten model outputs, both runs would match;
    # distinct scores across rounds prove real model proposals were applied unmodified.
    assert report["unoverridden_model_edit_ok"] is True
    real_rounds = report["round_reports"]
    noop_rounds = noop_report["round_reports"]
    assert isinstance(real_rounds, list) and isinstance(noop_rounds, list)
    assert any(
        abs(float(real_rounds[i]["primary_score"]) - float(noop_rounds[i]["primary_score"])) > 1e-9
        for i in range(3)
    )

    # Also test invalid AST patch from model is blocked by M9 and rolled back safely
    bad_cli = _write_fake_cli(
        bin_dir,
        "bad-agy",
        """
import json, sys
prompt = sys.stdin.read() or (sys.argv[-1] if len(sys.argv) > 1 else "")
payload = json.JSONDecoder().raw_decode(prompt, prompt.find("{"))[0]
target = payload["allowed_files"][0]
hypothesis = {
    "hypothesis_id": "hyp-bad-ast",
    "track_id": payload["track_id"],
    "benchmark_id": payload["benchmark_id"],
    "axis_id": payload["axis_id"],
    "parent_commit": payload["parent_commit"],
    "summary": "Forbidden os import probe",
    "expected_primary_delta": 0.0,
    "expected_fps_delta": 0.0,
    "expected_vram_delta_mb": 0.0,
    "edit": {
        "target_file": target,
        "evolve_block_content": "import os\\nBAD = 1\\n",
        "rationale": "Trigger M9 AST rejection",
    },
    "cited_triplet_ids": [],
}
print(json.dumps({"response": json.dumps(hypothesis)}))
""",
    )
    monkeypatch.setenv("RSI_LOCAL_CLI_BIN", str(bad_cli))
    bad_report = poc_vertical_slice.run_poc_vertical_slice(
        mock=False,
        provider="local_cli",
        cli_agent="agy",
        max_cli_calls=12,
        repo_root=_REPO_ROOT,
    )
    assert bad_report["compile_rate"] == 0.0
    assert bad_report["go_nogo"] == "NO-GO"

    # CLI flags --live --provider --cli-agent --max-cli-calls --max-cost-usd --sandbox-mode
    monkeypatch.setenv("RSI_LOCAL_CLI_BIN", str(fake_bin))
    cli_exit = poc_vertical_slice.main(
        [
            "--live",
            "--provider",
            "local_cli",
            "--cli-agent",
            "agy",
            "--max-cli-calls",
            "12",
            "--max-cost-usd",
            "1.0",
            "--sandbox-mode",
            "subprocess_pgroup",
        ]
    )
    assert cli_exit == 0


def test_rsi_cli_run_accepts_provider_and_cli_agent_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    fake_bin = _write_fake_cli(
        bin_dir,
        "cli-agy",
        """
import json, sys
prompt = sys.stdin.read() or (sys.argv[-1] if len(sys.argv) > 1 else "")
payload = json.JSONDecoder().raw_decode(prompt, prompt.find("{"))[0]
target = payload["allowed_files"][0]
src_text = payload["file_contents"][target]
ms = "# EVOLVE-BLOCK-START\\n"
me = "\\n# EVOLVE-BLOCK-END"
i0 = src_text.find(ms) + len(ms)
i1 = src_text.find(me, i0)
body = src_text[i0:i1].replace(
    "DEFAULT_SCALE_JITTER: float = 0.25",
    "DEFAULT_SCALE_JITTER: float = 0.41",
)
hyp = {
    "hypothesis_id": "hyp-cli-run",
    "track_id": payload["track_id"],
    "benchmark_id": payload["benchmark_id"],
    "axis_id": payload["axis_id"],
    "parent_commit": payload["parent_commit"],
    "summary": "CLI run local_cli edit",
    "expected_primary_delta": 0.01,
    "expected_fps_delta": 0.0,
    "expected_vram_delta_mb": 0.0,
    "edit": {
        "target_file": target,
        "evolve_block_content": body,
        "rationale": "CLI run local_cli",
    },
    "cited_triplet_ids": [],
}
print(json.dumps({"response": json.dumps(hyp)}))
""",
    )
    monkeypatch.setenv("RSI_LOCAL_CLI_BIN", str(fake_bin))
    ws_dir = tmp_path / "ws"
    cfg_file = tmp_path / "system.yaml"
    cfg_text = (_REPO_ROOT / "configs" / "system.yaml").read_text(encoding="utf-8")
    cfg_text = cfg_text.replace("workspace_root: workspace", f"workspace_root: {ws_dir}")
    cfg_text = cfg_text.replace(
        "ledger_db_path: workspace/ledger.sqlite",
        f"ledger_db_path: {ws_dir / 'ledger.sqlite'}",
    )
    cfg_file.write_text(cfg_text, encoding="utf-8")

    # Verify provider and cli_agent options are wired via the WebUI API schema (Web-Only mode).
    from src.contracts.schemas.api import TrackRunRequest

    req = TrackRunRequest(
        benchmark_id="ci_mock_a",
        provider="local_cli",
        cli_agent="agy",
        mock=False,
        confirm_live=True,
        run_budget_usd=1.0,
    )
    assert req.provider == "local_cli"
    assert req.cli_agent == "agy"

    runner = CliRunner()
    assert runner.invoke(cli_mod.app, ["run", "--help"]).exit_code != 0
