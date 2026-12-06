"""L4 pre-flight live API smoke check with $0.10 cap, 64-token cap, redaction, and process kill."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from src.contracts import redactor
from src.contracts.schemas.config import load_pricing_config, load_system_config
from src.outer.api_router import ApiRouter
from src.runtime.hardware_monitor import terminate_process_tree
from src.runtime.ledger import SqliteLedger

_SMOKE_RUN_BUDGET_USD: float = 0.10
_SMOKE_MAX_OUTPUT_TOKENS: int = 64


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
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15.0)"],
        cwd=tmp_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=(os.name == "posix"),
    )
    terminate_process_tree(proc)
    return proc.poll() is not None


def run_smoke_check(
    *,
    dry_run: bool = False,
    model: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Execute bounded $0.10 / 64-token smoke check in an isolated TemporaryDirectory."""
    resolved_root = (
        repo_root.resolve() if repo_root is not None else Path(__file__).resolve().parents[1]
    )
    system_cfg = load_system_config(resolved_root / "configs" / "system.yaml")
    pricing_cfg = load_pricing_config(resolved_root / "configs" / "pricing.yaml")
    target_model = model if model is not None else ("mock-reasoning" if dry_run else "gpt-4o-mini")

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        tmp_ws = tmp_dir / "workspace"
        tmp_ws.mkdir(parents=True, exist_ok=True)
        scoped_cfg = system_cfg.model_copy(
            update={
                "workspace_root": str(tmp_ws),
                "ledger_db_path": str(tmp_ws / "smoke_ledger.sqlite"),
                "run_budget_usd": _SMOKE_RUN_BUDGET_USD,
            }
        )
        ledger = SqliteLedger(Path(scoped_cfg.ledger_db_path))
        router = ApiRouter(scoped_cfg, pricing_cfg, ledger)

        redaction_ok = _verify_redaction_gate()
        kill_ok = _verify_process_tree_kill(tmp_dir)
        response = router.complete_json(
            model=target_model,
            system_prompt="Return a concise JSON health acknowledgement.",
            user_prompt="Verify smoke check connectivity within 64 tokens.",
            max_output_tokens=_SMOKE_MAX_OUTPUT_TOKENS,
            call_kind="smoke",
        )
        spent_usd = router.get_run_spent_usd()
        budget_ok = spent_usd <= _SMOKE_RUN_BUDGET_USD

    passed = bool(isinstance(response, dict) and redaction_ok and kill_ok and budget_ok)
    return {
        "passed": passed,
        "ok": passed,
        "dry_run": dry_run,
        "model": target_model,
        "run_budget_usd": _SMOKE_RUN_BUDGET_USD,
        "max_output_tokens": _SMOKE_MAX_OUTPUT_TOKENS,
        "run_spent_usd": round(spent_usd, 8),
        "redaction_ok": redaction_ok,
        "terminate_process_tree_ok": kill_ok,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for live or dry-run smoke verification."""
    parser = argparse.ArgumentParser(description="Bounded live API smoke check ($0.10 / 64 tokens)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--repo-root", type=Path, default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)

    result = run_smoke_check(
        dry_run=bool(args.dry_run),
        model=args.model,
        repo_root=args.repo_root,
    )
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
