"""Unit tests enforcing Web-Only src/cli.py (serve only) and offline helper scripts."""

from __future__ import annotations

import ast
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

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
_REQUIRED_CLI_SUBCOMMANDS: frozenset[str] = frozenset({"serve"})
_REMOVED_OPERATIONAL_SUBCOMMANDS: tuple[str, ...] = (
    "verify",
    "ingest",
    "baseline",
    "run",
    "report",
    "external",
    "export-openapi",
)


def _build_isolated_repo(tmp_path: Path) -> Path:
    tmp_repo = tmp_path / "repo"
    tmp_workspace = tmp_path / "workspace"
    ledger_db = tmp_path / "ledger.sqlite"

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
    return tmp_repo


def _extract_command_decorators(tree: ast.Module) -> set[str]:
    commands: set[str] = set()
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if (
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and dec.func.attr == "command"
            ):
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(
                    dec.args[0].value, str
                ):
                    commands.add(dec.args[0].value)
                else:
                    commands.add(node.name.replace("_", "-"))
    return commands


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

    discovered = _extract_command_decorators(cli_tree)
    assert discovered == _REQUIRED_CLI_SUBCOMMANDS, (
        f"Web-only src/cli.py must expose only 'serve', got {sorted(discovered)}"
    )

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
                assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_")
                assert top not in {"tracks", "eval_readonly"}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            if node.module:
                imported_modules.add(node.module)
                top = node.module.split(".")[0]
                assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_")
                assert top not in {"tracks", "eval_readonly"}

    assert any(
        mod == "src.runtime.ledger" or mod.startswith("src.runtime") for mod in imported_modules
    ), "scripts/export_pareto_dashboard.py must reuse src.runtime.ledger (M18 SSOT)"


def test_cli_rejects_removed_operational_subcommands() -> None:
    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()
    for cmd in _REMOVED_OPERATIONAL_SUBCOMMANDS:
        res = runner.invoke(cli_mod.app, [cmd])
        assert res.exit_code != 0, f"Removed CLI command {cmd!r} must be rejected in Web-Only mode"


def test_cli_serve_locks_workers_one_and_export_openapi(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_repo = _build_isolated_repo(tmp_path)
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
    script_res = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.export_openapi", "--output", str(out_json)],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert script_res.returncode == 0, script_res.stderr
    raw = out_json.read_bytes()
    assert b"\r" not in raw
    assert raw.endswith(b"\n")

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

    out_json.write_text('{"drifted": true}\n', encoding="utf-8", newline="\n")
    chk_fail = subprocess.run(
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
    assert chk_fail.returncode != 0


def test_cli_serve_ui_and_auto_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_repo = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)
    monkeypatch.delenv("RSI_API_TOKEN", raising=False)

    ui_dist = tmp_path / "ui_dist"
    ui_dist.mkdir()
    (ui_dist / "index.html").write_text("<html><body>ui</body></html>\n", encoding="utf-8")

    cli_mod = importlib.import_module("src.cli")
    uvicorn_mod = importlib.import_module("uvicorn")
    runner = CliRunner()

    captured: list[dict[str, object]] = []

    def _fake_uvicorn_run(app: object, **kwargs: object) -> None:
        captured.append({"app": app, **kwargs})

    monkeypatch.setattr(uvicorn_mod, "run", _fake_uvicorn_run)
    res = runner.invoke(
        cli_mod.app,
        [
            "serve",
            "--serve-ui",
            "--ui-dir",
            str(ui_dist),
            "--auto-token",
            "--host",
            "localhost",
            "--port",
            "8124",
            "--repo-root",
            str(tmp_repo),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "API Token (auto-generated for this session):" in res.output
    assert len(captured) == 1
    assert captured[0]["workers"] == 1
    assert captured[0]["port"] == 8124


def test_cli_serve_autodetects_frontend_dist_and_respects_no_serve_ui(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_repo = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)
    monkeypatch.delenv("RSI_API_TOKEN", raising=False)

    dist_dir = tmp_repo / "frontend" / "dist"
    dist_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>auto-ui</body></html>\n", encoding="utf-8")

    cli_mod = importlib.import_module("src.cli")
    uvicorn_mod = importlib.import_module("uvicorn")
    runner = CliRunner()

    captured: list[dict[str, object]] = []

    def _fake_uvicorn_run(app: object, **kwargs: object) -> None:
        captured.append({"app": app, **kwargs})

    monkeypatch.setattr(uvicorn_mod, "run", _fake_uvicorn_run)

    # Bare `rsi serve` auto-detects frontend/dist and runs login-free (no auto-generated token)
    auto_res = runner.invoke(cli_mod.app, ["serve", "--repo-root", str(tmp_repo)])
    assert auto_res.exit_code == 0, auto_res.output
    assert "WebUI URL:" in auto_res.output
    assert "API Token (auto-generated for this session):" not in auto_res.output
    assert len(captured) == 1
    assert captured[0]["workers"] == 1

    # Explicit `--no-serve-ui` disables auto-detection and prints no WebUI URL banner
    no_ui_res = runner.invoke(
        cli_mod.app,
        ["serve", "--no-serve-ui", "--repo-root", str(tmp_repo)],
    )
    assert no_ui_res.exit_code == 0, no_ui_res.output
    assert "WebUI URL:" not in no_ui_res.output
    assert "API Token (auto-generated for this session):" not in no_ui_res.output
    assert len(captured) == 2
    assert captured[1]["workers"] == 1
