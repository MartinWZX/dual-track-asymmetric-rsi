"""Thin L4 CLI for generating and verifying eval_readonly/integrity_manifest.sha256."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from src.contracts.exceptions import IntegrityViolationError
from src.contracts.redactor import redact_exception_message
from src.contracts.schemas.config import load_system_config
from src.runtime.sandbox_runner import verify_eval_manifest, write_eval_manifest


def _resolve_under_root(repo_root: Path, configured_path: str) -> Path:
    path = Path(configured_path)
    if path.is_absolute():
        return path
    return repo_root / path


def main(argv: Sequence[str] | None = None) -> int:
    """Generate or verify eval_readonly integrity manifest using L2 SSOT functions."""
    parser = argparse.ArgumentParser(
        description="Generate or verify eval_readonly SHA256 integrity manifest"
    )
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--generate", action="store_true")
    mode_group.add_argument("--verify", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    repo_root = args.repo_root.resolve()
    system_cfg_path = repo_root / "configs" / "system.yaml"
    system_cfg = load_system_config(system_cfg_path)
    manifest_path = _resolve_under_root(repo_root, system_cfg.eval_manifest_path)
    eval_dir = repo_root / "eval_readonly"

    if args.generate:
        anchor = write_eval_manifest(eval_dir, manifest_path)
        sys.stdout.write(f"Generated {manifest_path.name}: {anchor}\n")
        return 0

    try:
        anchor = verify_eval_manifest(
            repo_root,
            manifest_path,
            system_cfg.eval_manifest_anchor_sha256,
        )
    except (IntegrityViolationError, OSError, ValueError) as exc:
        sys.stderr.write(f"Integrity verification failed: {redact_exception_message(exc)}\n")
        return 1

    sys.stdout.write(f"Verified {manifest_path.name}: {anchor}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
