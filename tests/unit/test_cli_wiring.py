"""Blind-box unit tests for src/cli.py (M1-M18 wiring) and scripts/export_pareto_dashboard.py."""

from __future__ import annotations

import ast
import importlib
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from src.contracts.schemas.common import TrackId
from src.runtime.ledger import SqliteLedger, format_pareto_dashboard

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLI_PATH = _REPO_ROOT / "src" / "cli.py"
_EXPORT_SCRIPT_PATH = _REPO_ROOT / "scripts" / "export_pareto_dashboard.py"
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
_REQUIRED_CLI_SUBCOMMANDS: frozenset[str] = frozenset(
    {"verify", "ingest", "baseline", "run", "report", "serve", "export-openapi"}
)


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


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


def _build_isolated_repo(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    tmp_repo = tmp_path / "repo"
    tmp_workspace = tmp_path / "workspace"
    ledger_db = tmp_path / "ledger.sqlite"
    knowledge_db = tmp_path / "knowledge.sqlite"

    tmp_repo.mkdir(parents=True, exist_ok=True)
    tmp_workspace.mkdir(parents=True, exist_ok=True)

    ignore_cache = shutil.ignore_patterns("__pycache__", "*.pyc")
    for subdir in ("configs", "eval_readonly", "tracks", "harnesses", "knowledge"):
        shutil.copytree(_REPO_ROOT / subdir, tmp_repo / subdir, ignore=ignore_cache)

    system_yaml_path = tmp_repo / "configs" / "system.yaml"
    system_data = yaml.safe_load(system_yaml_path.read_text(encoding="utf-8"))
    assert isinstance(system_data, dict)
    system_data["workspace_root"] = str(tmp_workspace)
    system_data["ledger_db_path"] = str(ledger_db)
    system_yaml_path.write_text(
        yaml.safe_dump(system_data, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    return tmp_repo, tmp_workspace, ledger_db, knowledge_db


def _extract_cli_subcommands(tree: ast.Module) -> set[str]:
    subcommands: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            subcommands.add(node.name)
            subcommands.add(node.name.replace("_", "-"))
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                    and isinstance(dec.args[0].value, str)
                ):
                    subcommands.add(dec.args[0].value)
    return subcommands


def test_cli_and_export_script_r_audit_6_boundaries() -> None:
    for path in (_CLI_PATH, _EXPORT_SCRIPT_PATH):
        assert path.is_file(), f"Missing required file: {path}"
        assert not path.is_symlink(), f"Symlink forbidden: {path}"
        assert b"\r" not in path.read_bytes(), f"CRLF forbidden in {path.name}"

    cli_tree = ast.parse(_CLI_PATH.read_text(encoding="utf-8"), filename=str(_CLI_PATH))
    for node in ast.walk(cli_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                    f"Banned framework import {alias.name!r} in src/cli.py"
                )
                assert top not in {"scripts", "tracks", "eval_readonly"}, (
                    f"R-AUDIT-6 forbidden import {alias.name!r} in src/cli.py"
                )
        elif isinstance(node, ast.ImportFrom):
            assert node.level <= 1, "Relative import escapes src in src/cli.py"
            if node.module:
                top = node.module.split(".")[0]
                assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                    f"Banned framework import {node.module!r} in src/cli.py"
                )
                assert top not in {"scripts", "tracks", "eval_readonly"}, (
                    f"R-AUDIT-6 forbidden import {node.module!r} in src/cli.py"
                )

    discovered = _extract_cli_subcommands(cli_tree)
    missing = _REQUIRED_CLI_SUBCOMMANDS - discovered
    assert not missing, f"Missing required CLI subcommands in src/cli.py: {sorted(missing)}"

    export_tree = ast.parse(
        _EXPORT_SCRIPT_PATH.read_text(encoding="utf-8"),
        filename=str(_EXPORT_SCRIPT_PATH),
    )
    imported_modules: set[str] = set()
    for node in ast.walk(export_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
                top = alias.name.split(".")[0]
                assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                    f"Banned framework import {alias.name!r} in export_pareto_dashboard.py"
                )
                assert top not in {"tracks", "eval_readonly"}, (
                    f"R-AUDIT-6 forbidden L3/L1 import {alias.name!r} in export_pareto_dashboard.py"
                )
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "Relative import forbidden in export_pareto_dashboard.py"
            if node.module:
                imported_modules.add(node.module)
                top = node.module.split(".")[0]
                assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                    f"Banned framework import {node.module!r} in export_pareto_dashboard.py"
                )
                assert top not in {"tracks", "eval_readonly"}, (
                    f"R-AUDIT-6 forbidden L3/L1 import {node.module!r} in "
                    "export_pareto_dashboard.py"
                )

    assert any(
        mod == "src.runtime.ledger" or mod.startswith("src.runtime") for mod in imported_modules
    ), "scripts/export_pareto_dashboard.py must reuse src.runtime.ledger (M18 SSOT)"


def test_cli_verify_passes_and_detects_tamper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_repo, _, _, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()

    ok_res = runner.invoke(cli_mod.app, ["verify"])
    assert ok_res.exit_code == 0, f"rsi verify failed on valid repo: {ok_res.output}"

    dataset_path = tmp_repo / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    orig_bytes = dataset_path.read_bytes()
    dataset_path.write_bytes(orig_bytes + b'{"sample_id": "tamper"}\n')
    tamper_res = runner.invoke(cli_mod.app, ["verify"])
    assert tamper_res.exit_code != 0
    dataset_path.write_bytes(orig_bytes)

    system_yaml_path = tmp_repo / "configs" / "system.yaml"
    system_data = yaml.safe_load(system_yaml_path.read_text(encoding="utf-8"))
    system_data["eval_manifest_anchor_sha256"] = "0" * 64
    system_yaml_path.write_text(
        yaml.safe_dump(system_data, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    anchor_tamper_res = runner.invoke(cli_mod.app, ["verify"])
    assert anchor_tamper_res.exit_code != 0


def test_cli_ingest_fail_closed_and_drop_post_cutoff(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_repo, _, _, knowledge_db = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()
    seed_dir = tmp_repo / "knowledge" / "seed_lineages"

    fail_res = runner.invoke(
        cli_mod.app,
        ["ingest", "--seed-dir", str(seed_dir), "--db-path", str(knowledge_db)],
    )
    assert fail_res.exit_code != 0, "Default rsi ingest must fail closed on post-cutoff seeds"

    ok_res = runner.invoke(
        cli_mod.app,
        [
            "ingest",
            "--seed-dir",
            str(seed_dir),
            "--db-path",
            str(knowledge_db),
            "--drop-post-cutoff",
        ],
    )
    assert ok_res.exit_code == 0, f"rsi ingest --drop-post-cutoff failed: {ok_res.output}"
    assert knowledge_db.is_file()

    with sqlite3.connect(knowledge_db) as conn:
        triplet_rows = conn.execute("SELECT triplet_id FROM evolution_triplets;").fetchall()
        indexed_ids = {str(row[0]) for row in triplet_rows}
    assert "llm_t1_tool_retry" in indexed_ids
    assert "vis_t1_copy_paste" in indexed_ids
    assert "llm_t4_post_cutoff_future" not in indexed_ids
    assert "vis_t4_post_cutoff_future" not in indexed_ids


def test_cli_baseline_track_aliases_and_unknown_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws_before = _workspace_snapshot()
    tmp_repo, _, ledger_db, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()

    res_a = runner.invoke(
        cli_mod.app,
        ["baseline", "--track", "a", "--benchmark", "ci_mock_a", "--mock"],
    )
    assert res_a.exit_code == 0, f"rsi baseline --track a failed: {res_a.output}"

    res_b_full = runner.invoke(
        cli_mod.app,
        ["baseline", "--track", "track_b", "--benchmark", "ci_mock_b", "--mock"],
    )
    assert res_b_full.exit_code == 0, f"rsi baseline --track track_b failed: {res_b_full.output}"

    res_b_alias = runner.invoke(
        cli_mod.app,
        ["baseline", "--track", "b", "--benchmark", "ci_mock_b", "--mock"],
    )
    assert res_b_alias.exit_code == 0, f"rsi baseline --track b failed: {res_b_alias.output}"

    bad_track = runner.invoke(
        cli_mod.app,
        ["baseline", "--track", "track_c", "--benchmark", "ci_mock_a", "--mock"],
    )
    assert bad_track.exit_code != 0

    assert ledger_db.is_file()
    with sqlite3.connect(ledger_db) as conn:
        rows = conn.execute(
            "SELECT track_id, benchmark_id, valid FROM baselines ORDER BY baseline_id ASC;"
        ).fetchall()
    recorded = {(str(r[0]), str(r[1]), int(r[2])) for r in rows}
    assert ("track_a", "ci_mock_a", 1) in recorded
    assert ("track_b", "ci_mock_b", 1) in recorded
    assert _workspace_snapshot() == ws_before


def test_cli_run_report_and_export_pareto_dashboard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws_before = _workspace_snapshot()
    tmp_repo, tmp_workspace, ledger_db, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()

    run_a = runner.invoke(
        cli_mod.app,
        ["run", "--track", "a", "--benchmark", "ci_mock_a", "--rounds", "2", "--mock"],
    )
    assert run_a.exit_code == 0, f"rsi run --track a failed: {run_a.output}"

    run_b = runner.invoke(
        cli_mod.app,
        ["run", "--track", "b", "--benchmark", "ci_mock_b", "--rounds", "2", "--mock"],
    )
    assert run_b.exit_code == 0, f"rsi run --track b failed: {run_b.output}"

    ledger = SqliteLedger(ledger_db)
    experiments = ledger.list_experiments()
    exp_a = [
        e
        for e in experiments
        if e.track_id == TrackId.TRACK_A and e.benchmark_id == "ci_mock_a"
    ]
    exp_b = [
        e
        for e in experiments
        if e.track_id == TrackId.TRACK_B and e.benchmark_id == "ci_mock_b"
    ]
    assert len(exp_a) == 2
    assert len(exp_b) == 2
    assert all(e.valid and 0.0 <= e.primary_score <= 1.0 for e in exp_a + exp_b)

    for track_dir_name, bench_id in (("track_a", "ci_mock_a"), ("track_b", "ci_mock_b")):
        track_repo = tmp_workspace / track_dir_name / "track_repo"
        bootstrap_sha = _git(track_repo, "rev-parse", "refs/heads/bootstrap")
        frontier_sha = _git(track_repo, "rev-parse", f"refs/heads/frontier-{bench_id}")
        assert len(frontier_sha) == 40
        assert frontier_sha != bootstrap_sha, (
            f"Frontier ref did not advance beyond bootstrap for {track_dir_name}/{bench_id}"
        )

    rep_a = runner.invoke(cli_mod.app, ["report", "--track", "track_a"])
    assert rep_a.exit_code == 0, f"rsi report --track track_a failed: {rep_a.output}"
    assert "# Pareto Frontier Dashboard" in rep_a.output
    assert "track_a / ci_mock_a" in rep_a.output
    assert "FRONTIER" in rep_a.output

    rep_b = runner.invoke(cli_mod.app, ["report", "--track", "b"])
    assert rep_b.exit_code == 0, f"rsi report --track b failed: {rep_b.output}"
    assert "track_b / ci_mock_b" in rep_b.output
    assert "FRONTIER" in rep_b.output

    export_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.export_pareto_dashboard",
            "--ledger-db",
            str(ledger_db),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert export_proc.returncode == 0, f"export_pareto_dashboard.py failed: {export_proc.stderr}"
    expected_dashboard = format_pareto_dashboard(ledger)
    assert "# Pareto Frontier Dashboard" in export_proc.stdout
    assert "track_a / ci_mock_a" in export_proc.stdout
    assert "track_b / ci_mock_b" in export_proc.stdout
    assert "FRONTIER" in export_proc.stdout
    assert expected_dashboard.strip() in export_proc.stdout
    assert _workspace_snapshot() == ws_before


def test_cli_serve_locks_workers_one_and_export_openapi(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_repo, _, _, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    uvicorn_mod = importlib.import_module("uvicorn")
    runner = CliRunner()

    captured_calls: list[dict[str, object]] = []

    def _fake_uvicorn_run(app: object, **kwargs: object) -> None:
        captured_calls.append({"app": app, **kwargs})

    monkeypatch.setattr(uvicorn_mod, "run", _fake_uvicorn_run)
    serve_res = runner.invoke(
        cli_mod.app,
        ["serve", "--host", "localhost", "--port", "8123", "--repo-root", str(tmp_repo)],
    )
    assert serve_res.exit_code == 0, f"rsi serve failed: {serve_res.output}"
    assert len(captured_calls) == 1
    assert captured_calls[0]["host"] == "localhost"
    assert captured_calls[0]["port"] == 8123
    assert captured_calls[0]["workers"] == 1

    out_json = tmp_path / "openapi.json"
    exp_res = runner.invoke(
        cli_mod.app,
        ["export-openapi", "--output", str(out_json)],
    )
    assert exp_res.exit_code == 0, f"rsi export-openapi failed: {exp_res.output}"
    assert out_json.is_file()
    raw = out_json.read_bytes()
    assert b"\r" not in raw
    assert raw.endswith(b"\n")

    chk_ok = runner.invoke(
        cli_mod.app,
        ["export-openapi", "--output", str(out_json), "--check"],
    )
    assert chk_ok.exit_code == 0

    out_json.write_text('{"drifted": true}\n', encoding="utf-8", newline="\n")
    chk_fail = runner.invoke(
        cli_mod.app,
        ["export-openapi", "--output", str(out_json), "--check"],
    )
    assert chk_fail.exit_code != 0

    script_res = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.export_openapi",
            "--output",
            str(out_json),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert script_res.returncode == 0, script_res.stderr
    script_chk = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.export_openapi",
            "--output",
            str(out_json),
            "--check",
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert script_chk.returncode == 0, script_chk.stderr

