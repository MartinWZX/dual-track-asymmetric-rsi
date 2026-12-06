"""Blind-box unit tests for scripts/smoke_live_check.py and scripts/poc_vertical_slice.py."""

from __future__ import annotations

import ast
import importlib
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from src.contracts import redactor
from src.runtime import hardware_monitor

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SMOKE_SCRIPT = _REPO_ROOT / "scripts" / "smoke_live_check.py"
_POC_SCRIPT = _REPO_ROOT / "scripts" / "poc_vertical_slice.py"
_BANNED_FRAMEWORKS: frozenset[str] = frozenset(
    {
        "langchain",
        "langgraph",
        "crewai",
        "autogen",
        "llama_index",
        "ultralytics",
    }
)


def _git_status_porcelain() -> str:
    proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=_REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout


def _workspace_snapshot() -> list[str]:
    ws = _REPO_ROOT / "workspace"
    if not ws.exists():
        return []
    entries: list[str] = []
    for p in sorted(ws.rglob("*")):
        rel = p.relative_to(ws).as_posix()
        stat = p.stat()
        entries.append(f"{rel}:{stat.st_size}:{stat.st_mtime_ns}")
    return entries


def _has_field(obj: object, name: str) -> bool:
    if isinstance(obj, Mapping):
        return name in obj
    return hasattr(obj, name)


def _get_field(obj: object, name: str) -> object:
    if isinstance(obj, Mapping):
        return obj[name]
    return getattr(obj, name)


def test_smoke_and_poc_r_audit_6_boundaries() -> None:
    for script_path in (_SMOKE_SCRIPT, _POC_SCRIPT):
        assert script_path.is_file(), f"Missing required script: {script_path}"
        assert not script_path.is_symlink(), f"Symlink forbidden: {script_path}"
        raw_bytes = script_path.read_bytes()
        assert b"\r" not in raw_bytes, f"CRLF forbidden in {script_path.name}"

        tree = ast.parse(raw_bytes.decode("utf-8"), filename=str(script_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                        f"Banned framework import {alias.name!r} in {script_path.name}"
                    )
                    assert top not in {"tracks", "eval_readonly"}, (
                        f"R-AUDIT-6 forbidden L3/L1 import {alias.name!r} in {script_path.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"Relative import forbidden in {script_path.name}"
                if node.module:
                    top = node.module.split(".")[0]
                    assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                        f"Banned framework import {node.module!r} in {script_path.name}"
                    )
                    assert top not in {"tracks", "eval_readonly"}, (
                        f"R-AUDIT-6 forbidden L3/L1 import {node.module!r} in {script_path.name}"
                    )


def test_smoke_live_check_dry_run_and_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    smoke_mod = importlib.import_module("scripts.smoke_live_check")
    smoke_tree = ast.parse(_SMOKE_SCRIPT.read_text(encoding="utf-8"), filename=str(_SMOKE_SCRIPT))

    numeric_constants = {
        node.value
        for node in ast.walk(smoke_tree)
        if isinstance(node, ast.Constant)
        and not isinstance(node.value, bool)
        and isinstance(node.value, (int, float))
    }
    assert any(abs(float(val) - 0.10) < 1e-9 for val in numeric_constants), (
        "smoke_live_check.py must enforce $0.10 run_budget_usd cap"
    )
    assert 64 in numeric_constants, "smoke_live_check.py must enforce max_output_tokens=64"

    imported_names: set[str] = set()
    for node in ast.walk(smoke_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imported_names.add(f"{node.module}.{alias.name}")
    assert any("terminate_process_tree" in name for name in imported_names)
    assert any("redactor" in name for name in imported_names)

    kill_calls = 0
    orig_kill = hardware_monitor.terminate_process_tree

    def _spy_kill(proc: Any) -> None:
        nonlocal kill_calls
        kill_calls += 1
        orig_kill(proc)

    monkeypatch.setattr(hardware_monitor, "terminate_process_tree", _spy_kill)
    if hasattr(smoke_mod, "terminate_process_tree"):
        monkeypatch.setattr(smoke_mod, "terminate_process_tree", _spy_kill)

    redact_calls = 0
    for fn_name in (
        "redact_text",
        "redact_exception_message",
        "redact_mapping",
        "redact_url",
        "contains_sensitive_data",
    ):
        orig_fn = getattr(redactor, fn_name)

        def _make_spy(orig: Any) -> Any:
            def _spy(*args: Any, **kwargs: Any) -> Any:
                nonlocal redact_calls
                redact_calls += 1
                return orig(*args, **kwargs)

            return _spy

        spy_fn = _make_spy(orig_fn)
        monkeypatch.setattr(redactor, fn_name, spy_fn)
        if hasattr(smoke_mod, fn_name):
            monkeypatch.setattr(smoke_mod, fn_name, spy_fn)

    git_before = _git_status_porcelain()
    ws_before = _workspace_snapshot()

    result = smoke_mod.run_smoke_check(dry_run=True)
    assert result is not None
    assert _get_field(result, "run_budget_usd") == pytest.approx(0.10)
    assert _get_field(result, "max_output_tokens") == 64
    if _has_field(result, "dry_run"):
        assert _get_field(result, "dry_run") is True
    for status_key in ("passed", "ok", "redaction_ok", "terminate_process_tree_ok"):
        if _has_field(result, status_key):
            assert _get_field(result, status_key) is True

    assert kill_calls >= 1, "smoke_live_check dry_run must exercise terminate_process_tree"
    assert redact_calls >= 1, "smoke_live_check dry_run must exercise redaction checks"

    exit_code = smoke_mod.main(["--dry-run"])
    assert exit_code == 0

    assert _git_status_porcelain() == git_before, (
        "smoke_live_check --dry-run must not dirty or create repo files"
    )
    assert _workspace_snapshot() == ws_before, (
        "smoke_live_check --dry-run must only write inside TemporaryDirectory"
    )


def test_poc_vertical_slice_mock_and_cli() -> None:
    poc_mod = importlib.import_module("scripts.poc_vertical_slice")

    git_before = _git_status_porcelain()
    ws_before = _workspace_snapshot()

    report = poc_mod.run_poc_vertical_slice(mock=True)
    assert report is not None
    assert _get_field(report, "compile_rate") == 1.0
    assert _get_field(report, "rollback_ok") is True
    assert _get_field(report, "two_phase_ok") is True
    assert _get_field(report, "s2_injection_ok") is True
    assert _get_field(report, "score_sensitivity_ok") is True
    assert _get_field(report, "go_nogo") == "GO"

    round_field_checked = False
    for candidate_key in (
        "rounds",
        "rounds_completed",
        "num_rounds",
        "total_rounds",
        "rounds_executed",
    ):
        if _has_field(report, candidate_key):
            val = _get_field(report, candidate_key)
            assert isinstance(val, int) and val >= 3
            round_field_checked = True
            break
    if not round_field_checked:
        for list_key in ("round_reports", "round_results", "experiments", "rounds_detail"):
            if _has_field(report, list_key):
                seq = _get_field(report, list_key)
                assert isinstance(seq, (list, tuple)) and len(seq) >= 3
                round_field_checked = True
                break
    assert round_field_checked, "PoC report must record >= 3 completed Track B rounds"

    exit_code = poc_mod.main(["--mock"])
    assert exit_code == 0

    assert _git_status_porcelain() == git_before, (
        "poc_vertical_slice --mock must not dirty or create repo files"
    )
    assert _workspace_snapshot() == ws_before, (
        "poc_vertical_slice --mock must run in isolated TemporaryDirectory/workspace/"
    )
