"""L4 pre-flight live API / local CLI smoke check with $0.10, 64-token, and 2-call caps."""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from src.contracts import redactor
from src.contracts.process_utils import terminate_process_tree
from src.contracts.schemas.config import (
    apply_runtime_overrides,
    load_pricing_config,
    load_system_config,
    resolve_runtime_env,
)
from src.outer.api_router import ApiRouter
from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env
from src.runtime.ledger import SqliteLedger

_SMOKE_RUN_BUDGET_USD: float = 0.10
_SMOKE_MAX_OUTPUT_TOKENS: int = 64
_SMOKE_MAX_CLI_CALLS: int = 2


def _verify_redaction_gate() -> bool:
    synthetic_key = "sk-" + "proj-" + ("A1b2C3d4" * 3)
    synthetic_url = "https://" + "smokeuser:smokepass" + "@api.example.com/v1/chat"
    sample_text = f"Bearer {synthetic_key} url={synthetic_url}"
    redacted_text = redactor.redact_text(sample_text)
    redacted_url = redactor.redact_url(synthetic_url)
    redacted_map = redactor.redact_mapping({"Authorization": f"Bearer {synthetic_key}"})
    redacted_err = redactor.redact_exception_message(RuntimeError(sample_text))
    hits = redactor.contains_sensitive_data(sample_text)
    return (
        synthetic_key not in redacted_text
        and "smokepass" not in redacted_url
        and synthetic_key not in str(redacted_map)
        and synthetic_key not in redacted_err
        and len(hits) >= 1
    )


def _verify_process_tree_kill(tmp_dir: Path) -> bool:
    import os

    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15.0)"],
        cwd=tmp_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=(os.name == "posix"),
    )
    terminate_process_tree(proc)
    return proc.poll() is not None


def _resolve_smoke_target(
    *,
    dry_run: bool,
    provider: str | None,
    cli_agent: str | None,
    model: str | None,
    env_vars: dict[str, str],
    configured_models: set[str],
) -> tuple[str, str | None, str]:
    eff_provider = (
        "mock"
        if dry_run
        else (provider or env_vars.get("RSI_PROVIDER") or "openai").strip().lower()
    )
    eff_agent: str | None = None
    if eff_provider == "local_cli":
        eff_agent = cli_agent or env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy"
    if model is not None:
        return eff_provider, eff_agent, model
    if eff_provider == "mock":
        return eff_provider, eff_agent, "mock-reasoning"
    if eff_provider == "local_cli":
        candidate = f"local-cli/{eff_agent}"
        return eff_provider, eff_agent, (
            candidate if candidate in configured_models else "local-cli/custom"
        )
    if eff_provider == "anthropic":
        return eff_provider, eff_agent, "claude-3-5-haiku-20241022"
    return eff_provider, eff_agent, "gpt-4o-mini"


def run_smoke_check(
    *,
    dry_run: bool = False,
    provider: str | None = None,
    cli_agent: str | None = None,
    model: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Execute bounded $0.10 / 64-token / 2-CLI-call smoke check in TemporaryDirectory."""
    resolved_root = (
        repo_root.resolve() if repo_root is not None else Path(__file__).resolve().parents[1]
    )
    env_vars = resolve_runtime_env(
        env_file=resolved_root / ".env",
        cli_overrides={
            "RSI_PROVIDER": "mock" if dry_run else provider,
            "RSI_LOCAL_CLI_AGENT": cli_agent,
        },
    )
    base_cfg = load_system_config(resolved_root / "configs" / "system.yaml")
    system_cfg = apply_runtime_overrides(
        base_cfg,
        env_vars=env_vars,
        max_cli_calls_per_run=_SMOKE_MAX_CLI_CALLS,
        run_budget_usd=_SMOKE_RUN_BUDGET_USD,
    )
    pricing_cfg = load_pricing_config(resolved_root / "configs" / "pricing.yaml")
    eff_provider, eff_agent, target_model = _resolve_smoke_target(
        dry_run=dry_run,
        provider=provider,
        cli_agent=cli_agent,
        model=model,
        env_vars=env_vars,
        configured_models=set(pricing_cfg.models.keys()),
    )

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        tmp_ws = tmp_dir / "workspace"
        tmp_ws.mkdir(parents=True, exist_ok=True)
        scoped_cfg = system_cfg.model_copy(
            update={
                "workspace_root": str(tmp_ws),
                "ledger_db_path": str(tmp_ws / "smoke_ledger.sqlite"),
                "run_budget_usd": _SMOKE_RUN_BUDGET_USD,
                "max_cli_calls_per_run": _SMOKE_MAX_CLI_CALLS,
            }
        )
        ledger = SqliteLedger(Path(scoped_cfg.ledger_db_path))
        router = ApiRouter(
            scoped_cfg,
            pricing_cfg,
            ledger,
            env_vars=env_vars,
            cli_agent=eff_agent,
        )

        redaction_ok = _verify_redaction_gate()
        kill_ok = _verify_process_tree_kill(tmp_dir)
        has_nvml = importlib.util.find_spec("pynvml") is not None
        use_nvml = (not dry_run) and (has_nvml or scoped_cfg.runtime_profile == "live_gpu")
        hw_tel = HardwareMonitor().measure_subprocess(
            [sys.executable, "-c", "import time; time.sleep(0.03)"],
            cwd=tmp_dir,
            env=build_sanitized_env(tmp_dir, tmp_dir / "hm_tmp"),
            timeout_sec=10.0,
            poll_interval_sec=0.02,
            sample_count=2,
            use_nvml=use_nvml,
        )
        response = router.complete_json(
            model=target_model,
            system_prompt="Return a concise JSON health acknowledgement.",
            user_prompt="Verify smoke check connectivity within 64 tokens.",
            max_output_tokens=_SMOKE_MAX_OUTPUT_TOKENS,
            call_kind="smoke",
        )
        spent_usd = router.get_run_spent_usd()
        cli_calls_used = router.get_run_cli_calls()
        budget_ok = spent_usd <= _SMOKE_RUN_BUDGET_USD and cli_calls_used <= _SMOKE_MAX_CLI_CALLS

    passed = bool(
        isinstance(response, dict)
        and redaction_ok
        and kill_ok
        and hw_tel.exit_code == 0
        and budget_ok
    )
    return {
        "passed": passed,
        "ok": passed,
        "dry_run": dry_run,
        "provider": eff_provider,
        "cli_agent": eff_agent,
        "model": target_model,
        "run_budget_usd": _SMOKE_RUN_BUDGET_USD,
        "max_output_tokens": _SMOKE_MAX_OUTPUT_TOKENS,
        "max_cli_calls_per_run": _SMOKE_MAX_CLI_CALLS,
        "cli_calls_used": cli_calls_used,
        "run_spent_usd": round(spent_usd, 8),
        "vram_scope": hw_tel.vram_scope,
        "peak_vram_mb": hw_tel.peak_vram_mb,
        "nvml_available": has_nvml,
        "redaction_ok": redaction_ok,
        "terminate_process_tree_ok": kill_ok,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for live or dry-run smoke verification."""
    parser = argparse.ArgumentParser(
        description="Bounded live API / local CLI smoke check ($0.10 / 64 tokens / 2 CLI calls)"
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--provider",
        choices=["mock", "local_cli", "openai", "anthropic"],
        default=None,
    )
    parser.add_argument("--cli-agent", type=str, default=None)
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--repo-root", type=Path, default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        result = run_smoke_check(
            dry_run=bool(args.dry_run),
            provider=args.provider,
            cli_agent=args.cli_agent,
            model=args.model,
            repo_root=args.repo_root,
        )
    except Exception as exc:
        sys.stderr.write(
            f"Smoke check failed: {redactor.redact_exception_message(exc)}\n"
        )
        return 1
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
