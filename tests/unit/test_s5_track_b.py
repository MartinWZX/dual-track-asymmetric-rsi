"""Blind-box unit tests for S5 Track B Vision (M14-M15), baseline runner, and datasets."""

from __future__ import annotations

import ast
import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from eval_readonly.baselines.base_baseline import BaseBaselineRunner
from eval_readonly.judges.track_b_judge import evaluate_track_b
from src.contracts.exceptions import PatchValidationError
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    BenchmarkSpec,
    SystemConfig,
    load_extrapolation_bench_config,
    load_system_config,
    load_track_schedule_config,
)
from src.contracts.schemas.eval_report import HardwareTelemetry
from src.contracts.schemas.hypothesis import FileEditProposal
from src.orchestrator.patch_engine import PatchEngine
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.sandbox_runner import SandboxRunner, verify_eval_manifest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRACK_B_DIR = _REPO_ROOT / "tracks" / "track_b_vision"
_BASELINE_RUNNER_PATH = _REPO_ROOT / "eval_readonly" / "baselines" / "vision_baseline_runner.py"
_AXIS_FILENAMES: tuple[str, ...] = (
    "data_augment.py",
    "model_blocks.py",
    "loss_and_optim.py",
    "train_vision.py",
)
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
_BANNED_AXIS_IMPORTS: frozenset[str] = frozenset(
    {
        "os",
        "sys",
        "pathlib",
        "subprocess",
        "onnx",
    }
)
_COMMIT_HASH = "a" * 40
_HARNESS_HASH = "b" * 40
_HEX64 = "c" * 64


def _subprocess_env(expected_root: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "VIRTUAL_ENV", "LD_LIBRARY_PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT"):
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env["PYTHONPATH"] = str(expected_root.resolve())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_git_island(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    _git(root, "config", "user.name", "RSI Test Bot")
    _git(root, "config", "user.email", "rsi-bot@example.com")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial island commit")
    return root


def _extract_evolve_body(source: str) -> tuple[str, int, int]:
    lines = source.splitlines(keepends=True)
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == "# EVOLVE-BLOCK-START":
            assert start_idx is None, "Duplicate # EVOLVE-BLOCK-START marker"
            start_idx = idx
        elif stripped == "# EVOLVE-BLOCK-END":
            assert end_idx is None, "Duplicate # EVOLVE-BLOCK-END marker"
            end_idx = idx
    assert start_idx is not None and end_idx is not None, "Missing 0-indent EVOLVE-BLOCK markers"
    assert start_idx < end_idx, "EVOLVE-BLOCK-START must precede EVOLVE-BLOCK-END"
    body = "".join(lines[start_idx : end_idx - 1])
    return body, start_idx, end_idx


def _mutate_first_unit_float_in_evolve_block(source: str) -> str | None:
    _, start_line, end_line = _extract_evolve_body(source)
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if isinstance(node.value, bool) or not isinstance(node.value, float):
            continue
        lineno = getattr(node, "lineno", None)
        end_lineno = getattr(node, "end_lineno", None)
        col = getattr(node, "col_offset", None)
        end_col = getattr(node, "end_col_offset", None)
        if lineno is None or end_lineno is None or col is None or end_col is None:
            continue
        if lineno != end_lineno:
            continue
        if not (start_line < lineno < end_line):
            continue
        val = node.value
        if not (0.0 < val < 1.0):
            continue
        new_val = round(val + 0.07, 4) if val < 0.85 else round(val - 0.07, 4)
        if abs(new_val - val) < 1e-9:
            new_val = 0.73
        line_bytes = lines[lineno - 1].encode("utf-8")
        mutated_bytes = line_bytes[:col] + repr(new_val).encode("utf-8") + line_bytes[end_col:]
        lines[lineno - 1] = mutated_bytes.decode("utf-8")
        return "".join(lines)
    return None


def _run_two_phase_cli(
    *,
    module_name: str,
    expected_root: Path,
    artifact_dir: Path,
    inputs_path: Path,
    output_path: Path,
    slices_path: Path | None = None,
    mock: bool = True,
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    env = _subprocess_env(expected_root)
    train_cmd = [
        sys.executable,
        "-B",
        "-m",
        module_name,
        "--phase",
        "train",
        "--expected-root",
        str(expected_root),
        "--artifact-out",
        str(artifact_dir),
    ]
    if slices_path is not None:
        train_cmd.extend(["--slices", str(slices_path)])
    if mock:
        train_cmd.append("--mock")
    p1 = subprocess.run(train_cmd, cwd=expected_root, env=env, capture_output=True, text=True)

    infer_cmd = [
        sys.executable,
        "-B",
        "-m",
        module_name,
        "--phase",
        "infer",
        "--expected-root",
        str(expected_root),
        "--artifact-in",
        str(artifact_dir),
        "--inputs",
        str(inputs_path),
        "--output",
        str(output_path),
    ]
    if mock:
        infer_cmd.append("--mock")
    p2 = subprocess.run(infer_cmd, cwd=expected_root, env=env, capture_output=True, text=True)
    return p1, p2


def _make_isolated_system_config(tmp_path: Path) -> SystemConfig:
    real_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    return real_cfg.model_copy(
        update={
            "workspace_root": str(workspace_root),
            "ledger_db_path": str(workspace_root / "ledger.sqlite"),
            "eval_manifest_path": str(_REPO_ROOT / real_cfg.eval_manifest_path),
        }
    )


def _score_predictions(predictions_path: Path, truth_path: Path) -> dict[str, object]:
    constraints_json = json.dumps(
        {"benchmark_id": "ci_mock_b", "max_vram_mb": 4096.0, "min_fps": 5.0},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return evaluate_track_b(
        predictions_path=predictions_path,
        truth_path=truth_path,
        constraints_json=constraints_json,
    )


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if stripped:
            parsed = json.loads(stripped)
            assert isinstance(parsed, dict)
            rows.append(parsed)
    return rows


def test_track_b_files_and_ast_boundaries() -> None:
    expected_files = [
        _TRACK_B_DIR / "__init__.py",
        _TRACK_B_DIR / "runner.py",
        *(_TRACK_B_DIR / fname for fname in _AXIS_FILENAMES),
        _BASELINE_RUNNER_PATH,
    ]
    for fpath in expected_files:
        assert fpath.is_file(), f"Missing required S5 Track B file: {fpath}"
        assert not fpath.is_symlink(), f"Symlink forbidden: {fpath}"

    for py_file in sorted(_TRACK_B_DIR.glob("*.py")) + [_BASELINE_RUNNER_PATH]:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                        f"Banned framework import {alias.name!r} in {py_file.name}"
                    )
                    assert top not in {"src", "scripts"}, (
                        f"L3 forbidden import {alias.name!r} in {py_file.name}"
                    )
                    assert not (
                        alias.name == "eval_readonly.judges"
                        or alias.name.startswith("eval_readonly.judges.")
                    ), f"L3 cannot import eval_readonly.judges in {py_file.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level > 0:
                    max_level = 1 if py_file != _BASELINE_RUNNER_PATH else 2
                    assert node.level <= max_level, (
                        f"Relative import escapes L3 package in {py_file.name}"
                    )
                    if py_file == _BASELINE_RUNNER_PATH and node.level == 2:
                        assert not mod.startswith("judges"), (
                            "L3 baseline cannot import judges via relative import in "
                            f"{py_file.name}"
                        )
                if mod:
                    top = mod.split(".")[0]
                    assert top not in _BANNED_FRAMEWORKS and not top.startswith("langchain_"), (
                        f"Banned framework import {mod!r} in {py_file.name}"
                    )
                    assert top not in {"src", "scripts"}, (
                        f"L3 forbidden import {mod!r} in {py_file.name}"
                    )
                    assert not (
                        mod == "eval_readonly.judges" or mod.startswith("eval_readonly.judges.")
                    ), f"L3 cannot import eval_readonly.judges in {py_file.name}"

    for fname in _AXIS_FILENAMES:
        axis_path = _TRACK_B_DIR / fname
        source = axis_path.read_text(encoding="utf-8")
        assert b"\r" not in axis_path.read_bytes(), f"CRLF forbidden in {fname}"
        body, _, _ = _extract_evolve_body(source)
        assert body.strip(), f"Empty EVOLVE-BLOCK in {fname}"

        tree = ast.parse(source, filename=fname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in _BANNED_AXIS_IMPORTS, (
                        f"Forbidden I/O/system import {alias.name!r} in axis file {fname}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in _BANNED_AXIS_IMPORTS, (
                    f"Forbidden I/O/system import {node.module!r} in axis file {fname}"
                )


def test_track_b_axis_files_pass_patch_engine(tmp_path: Path) -> None:
    schedule = load_track_schedule_config(_REPO_ROOT / "configs" / "schedule_track_b.yaml")
    assert schedule.track_id == TrackId.TRACK_B
    scheduled_files = [fpath for axis in schedule.axes for fpath in axis.mutable_files]
    assert set(scheduled_files) == {f"tracks/track_b_vision/{name}" for name in _AXIS_FILENAMES}

    island_root = tmp_path / "island"
    shutil.copytree(_REPO_ROOT / "tracks", island_root / "tracks")
    _init_git_island(island_root)

    engine = PatchEngine()
    for rel_path in scheduled_files:
        target = island_root / rel_path
        orig_text = target.read_text(encoding="utf-8")
        body, _, _ = _extract_evolve_body(orig_text)
        edited_body = f"{body.rstrip()}\nQA_BOUNDARY_PROBE = 1\n"
        result = engine.apply_patch(
            island_root,
            FileEditProposal(
                target_file=rel_path,
                evolve_block_content=edited_body,
                rationale="Verify 0-indent EVOLVE-BLOCK boundaries and R-M9-AST whitelist",
            ),
            allowed_files=[rel_path],
        )
        assert result.applied is True
        assert result.target_file == rel_path
        assert result.new_commit_hash is not None and len(result.new_commit_hash) == 40

    target_file = scheduled_files[0]
    before_bytes = (island_root / target_file).read_bytes()
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island_root,
            FileEditProposal(
                target_file=target_file,
                evolve_block_content="import os\nESCAPED = 1\n",
                rationale="Attempt forbidden os import inside EVOLVE-BLOCK",
            ),
            allowed_files=[target_file],
        )
    assert (island_root / target_file).read_bytes() == before_bytes


def test_track_b_runner_two_phase_cli_and_anti_shadowing(tmp_path: Path) -> None:
    inputs_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    truth_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl"
    artifact_dir = tmp_path / "artifact"
    preds_path = tmp_path / "predictions.jsonl"

    p1, p2 = _run_two_phase_cli(
        module_name="tracks.track_b_vision.runner",
        expected_root=_REPO_ROOT,
        artifact_dir=artifact_dir,
        inputs_path=inputs_path,
        output_path=preds_path,
        mock=True,
    )
    assert p1.returncode == 0, f"Phase 1 train failed: {p1.stderr}"
    assert p2.returncode == 0, f"Phase 2 infer failed: {p2.stderr}"
    assert artifact_dir.is_dir()
    manifest_path = artifact_dir / "manifest.json"
    assert manifest_path.is_file()
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert isinstance(manifest_data, dict) and len(manifest_data) > 0

    assert preds_path.is_file() and not preds_path.is_symlink()
    input_rows = _load_jsonl(inputs_path)
    pred_rows = _load_jsonl(preds_path)
    assert len(pred_rows) == len(input_rows)
    assert [r["sample_id"] for r in pred_rows] == [r["sample_id"] for r in input_rows]
    for row in pred_rows:
        pred = row.get("prediction")
        assert isinstance(pred, dict)
        assert isinstance(pred.get("label"), str) and pred["label"].strip() != ""
        assert isinstance(pred.get("boxes"), list)

    judge_res = _score_predictions(preds_path, truth_path)
    primary_score = judge_res["primary_score"]
    assert isinstance(primary_score, float) and 0.0 <= primary_score <= 1.0
    assert judge_res["sample_count"] == len(input_rows)

    wrong_root = tmp_path / "outside_root"
    wrong_root.mkdir()
    rejected_art = tmp_path / "rejected_artifact"
    rejected_preds = tmp_path / "rejected_preds.jsonl"
    env = _subprocess_env(_REPO_ROOT)

    bad_p1 = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "tracks.track_b_vision.runner",
            "--phase",
            "train",
            "--expected-root",
            str(wrong_root),
            "--artifact-out",
            str(rejected_art),
            "--mock",
        ],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert bad_p1.returncode != 0
    assert not rejected_art.exists()

    bad_p2 = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "tracks.track_b_vision.runner",
            "--phase",
            "infer",
            "--expected-root",
            str(wrong_root),
            "--artifact-in",
            str(artifact_dir),
            "--inputs",
            str(inputs_path),
            "--output",
            str(rejected_preds),
            "--mock",
        ],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert bad_p2.returncode != 0
    assert not rejected_preds.exists()


def test_track_b_runner_mock_determinism_and_sensitivity(tmp_path: Path) -> None:
    inputs_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    truth_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl"

    worktree = tmp_path / "worktree"
    shutil.copytree(_REPO_ROOT / "tracks", worktree / "tracks")

    preds_a = tmp_path / "preds_a.jsonl"
    preds_b = tmp_path / "preds_b.jsonl"
    p1_a, p2_a = _run_two_phase_cli(
        module_name="tracks.track_b_vision.runner",
        expected_root=worktree,
        artifact_dir=tmp_path / "art_a",
        inputs_path=inputs_path,
        output_path=preds_a,
        mock=True,
    )
    assert p1_a.returncode == 0 and p2_a.returncode == 0

    p1_b, p2_b = _run_two_phase_cli(
        module_name="tracks.track_b_vision.runner",
        expected_root=worktree,
        artifact_dir=tmp_path / "art_b",
        inputs_path=inputs_path,
        output_path=preds_b,
        mock=True,
    )
    assert p1_b.returncode == 0 and p2_b.returncode == 0

    base_bytes = preds_a.read_bytes()
    assert base_bytes == preds_b.read_bytes(), "Runner --mock output must be deterministic"
    base_score = _score_predictions(preds_a, truth_path)["primary_score"]
    assert isinstance(base_score, float)

    # Sensitivity 1: mutating an evolvable axis EVOLVE-BLOCK changes predictions & primary_score
    axis_sensitivity_observed = False
    for idx, fname in enumerate(_AXIS_FILENAMES):
        axis_path = worktree / "tracks" / "track_b_vision" / fname
        orig_source = axis_path.read_text(encoding="utf-8")
        mutated_source = _mutate_first_unit_float_in_evolve_block(orig_source)
        if mutated_source is None:
            continue
        axis_path.write_text(mutated_source, encoding="utf-8", newline="\n")
        preds_mut = tmp_path / f"preds_mut_{idx}.jsonl"
        p1_m, p2_m = _run_two_phase_cli(
            module_name="tracks.track_b_vision.runner",
            expected_root=worktree,
            artifact_dir=tmp_path / f"art_mut_{idx}",
            inputs_path=inputs_path,
            output_path=preds_mut,
            mock=True,
        )
        assert p1_m.returncode == 0 and p2_m.returncode == 0
        mut_bytes = preds_mut.read_bytes()
        mut_score = _score_predictions(preds_mut, truth_path)["primary_score"]
        assert isinstance(mut_score, float)
        if mut_bytes != base_bytes and mut_score != base_score:
            axis_sensitivity_observed = True
            break
        axis_path.write_text(orig_source, encoding="utf-8", newline="\n")

    assert axis_sensitivity_observed, (
        "Mutating an axis EVOLVE-BLOCK in --mock mode must change predictions and primary_score"
    )

    # Sensitivity 2: passing --slices failure-slice weights deterministically changes output & score
    worktree_slices = tmp_path / "worktree_slices"
    shutil.copytree(_REPO_ROOT / "tracks", worktree_slices / "tracks")
    slices_path = tmp_path / "slices.json"
    slices_path.write_text(
        json.dumps(
            {
                "error_buckets": {
                    "shape_classification": 6,
                    "counting_reasoning": 4,
                    "small_object_box": 10,
                    "occlusion_boundary": 8,
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    preds_s1 = tmp_path / "preds_s1.jsonl"
    preds_s2 = tmp_path / "preds_s2.jsonl"
    p1_s1, p2_s1 = _run_two_phase_cli(
        module_name="tracks.track_b_vision.runner",
        expected_root=worktree_slices,
        artifact_dir=tmp_path / "art_s1",
        inputs_path=inputs_path,
        output_path=preds_s1,
        slices_path=slices_path,
        mock=True,
    )
    p1_s2, p2_s2 = _run_two_phase_cli(
        module_name="tracks.track_b_vision.runner",
        expected_root=worktree_slices,
        artifact_dir=tmp_path / "art_s2",
        inputs_path=inputs_path,
        output_path=preds_s2,
        slices_path=slices_path,
        mock=True,
    )
    assert p1_s1.returncode == 0 and p2_s1.returncode == 0
    assert p1_s2.returncode == 0 and p2_s2.returncode == 0
    assert preds_s1.read_bytes() == preds_s2.read_bytes()
    slices_score = _score_predictions(preds_s1, truth_path)["primary_score"]
    assert isinstance(slices_score, float) and 0.0 <= slices_score <= 1.0
    assert preds_s1.read_bytes() != base_bytes
    assert slices_score != base_score


def test_track_b_sandbox_and_judge_integration(tmp_path: Path) -> None:
    cfg = _make_isolated_system_config(tmp_path)
    benches = load_extrapolation_bench_config(_REPO_ROOT / "configs" / "extrapolation_bench.yaml")
    bench = benches.benchmarks["ci_mock_b"]

    sandbox = SandboxRunner(cfg)
    judge = JudgeAdapter(cfg, repo_root=_REPO_ROOT)

    run_dir = tmp_path / "sandbox_run"
    telemetry, preds_path = sandbox.run_two_phase(
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=_REPO_ROOT,
        run_dir=run_dir,
        inputs_path=_REPO_ROOT / bench.inputs_path,
        mock=True,
    )
    assert telemetry.exit_code == 0
    assert telemetry.timed_out is False
    assert telemetry.oom is False
    assert telemetry.vram_scope == "cpu_mock_zero"
    assert (run_dir / "phase1_out" / "artifact" / "manifest.json").is_file()
    assert preds_path.is_file()

    repro = ReproQuadruple(
        code_commit_hash=_COMMIT_HASH,
        harness_commit_hash=_HARNESS_HASH,
        eval_manifest_sha256=_HEX64,
        config_sha256=_HEX64,
    )
    report = judge.evaluate(
        benchmark=bench,
        predictions_path=preds_path,
        telemetry=telemetry,
        repro=repro,
        island_id="island-0",
        judge_module="eval_readonly.judges.track_b_judge",
    )
    assert report.valid is True
    assert report.track_id == TrackId.TRACK_B
    assert report.veto_reasons == ()
    assert 0.0 <= report.primary_score <= 1.0


def test_vision_baseline_runner_contract_and_judge(tmp_path: Path) -> None:
    mod = importlib.import_module("eval_readonly.baselines.vision_baseline_runner")
    subclasses = [
        obj
        for obj in vars(mod).values()
        if isinstance(obj, type)
        and issubclass(obj, BaseBaselineRunner)
        and obj is not BaseBaselineRunner
    ]
    assert len(subclasses) >= 1, (
        "vision_baseline_runner.py must define a BaseBaselineRunner subclass"
    )
    runner_cls = subclasses[0]
    runner_instance = runner_cls()
    assert isinstance(runner_instance, BaseBaselineRunner)

    wrong_root = tmp_path / "wrong_root"
    wrong_root.mkdir()
    with pytest.raises(PermissionError):
        runner_instance.main(
            [
                "--phase",
                "train",
                "--expected-root",
                str(wrong_root),
                "--artifact-out",
                str(tmp_path / "rejected"),
                "--mock",
            ]
        )

    cfg = _make_isolated_system_config(tmp_path)
    benches = load_extrapolation_bench_config(_REPO_ROOT / "configs" / "extrapolation_bench.yaml")
    bench = benches.benchmarks["ci_mock_b"]

    sandbox = SandboxRunner(cfg)
    judge = JudgeAdapter(cfg, repo_root=_REPO_ROOT)
    run_dir = tmp_path / "baseline_run"
    telemetry, preds_path = sandbox.run_two_phase(
        runner_module="eval_readonly.baselines.vision_baseline_runner",
        workspace_worktree=_REPO_ROOT,
        run_dir=run_dir,
        inputs_path=_REPO_ROOT / bench.inputs_path,
        mock=True,
    )
    assert telemetry.exit_code == 0
    assert (run_dir / "phase1_out" / "artifact" / "manifest.json").is_file()

    repro = ReproQuadruple(
        code_commit_hash=_COMMIT_HASH,
        harness_commit_hash=_HARNESS_HASH,
        eval_manifest_sha256=_HEX64,
        config_sha256=_HEX64,
    )
    report = judge.evaluate(
        benchmark=bench,
        predictions_path=preds_path,
        telemetry=telemetry,
        repro=repro,
        island_id="baseline",
        judge_module="eval_readonly.judges.track_b_judge",
    )
    assert report.valid is True
    assert report.track_id == TrackId.TRACK_B
    assert report.veto_reasons == ()
    assert 0.0 <= report.primary_score <= 1.0


def test_track_b_datasets_layer_a_b_and_manifest(tmp_path: Path) -> None:
    cfg = _make_isolated_system_config(tmp_path)
    verify_eval_manifest(
        _REPO_ROOT,
        _REPO_ROOT / "eval_readonly" / "integrity_manifest.sha256",
        cfg.eval_manifest_anchor_sha256,
    )

    benches = load_extrapolation_bench_config(_REPO_ROOT / "configs" / "extrapolation_bench.yaml")
    sandbox = SandboxRunner(cfg)
    judge = JudgeAdapter(cfg, repo_root=_REPO_ROOT)
    repro = ReproQuadruple(
        code_commit_hash=_COMMIT_HASH,
        harness_commit_hash=_HARNESS_HASH,
        eval_manifest_sha256=_HEX64,
        config_sha256=_HEX64,
    )

    for bench_id in ("ood_bench_vision", "lineage_bench_vision"):
        bench: BenchmarkSpec = benches.benchmarks[bench_id]
        assert bench.track_id == TrackId.TRACK_B
        inputs_path = _REPO_ROOT / bench.inputs_path
        truth_path = _REPO_ROOT / bench.truth_path
        for dataset_path in (inputs_path, truth_path):
            assert dataset_path.is_file() and not dataset_path.is_symlink()
            raw_bytes = dataset_path.read_bytes()
            assert b"\r" not in raw_bytes, f"CRLF forbidden in {dataset_path.name}"
            assert 0 < len(raw_bytes) <= 512 * 1024, f"{dataset_path.name} exceeds 512KB cap"

        input_rows = _load_jsonl(inputs_path)
        truth_rows = _load_jsonl(truth_path)
        assert len(input_rows) >= 1
        assert len(input_rows) == len(truth_rows)

        input_ids = [str(r["sample_id"]) for r in input_rows]
        truth_ids = [str(r["sample_id"]) for r in truth_rows]
        assert len(set(input_ids)) == len(input_ids)
        assert input_ids == truth_ids

        for t_row in truth_rows:
            target = t_row.get("target")
            assert isinstance(target, dict)
            assert isinstance(target.get("label"), str) and target["label"].strip() != ""
            boxes = target.get("boxes")
            assert isinstance(boxes, list) and len(boxes) >= 1
            for box in boxes:
                assert isinstance(box, list) and len(box) == 4
            bucket = t_row.get("error_bucket")
            assert isinstance(bucket, str) and bucket.strip() != ""

        for runner_tag, runner_module in (
            ("track_b", "tracks.track_b_vision.runner"),
            ("baseline", "eval_readonly.baselines.vision_baseline_runner"),
        ):
            run_dir = tmp_path / f"{bench_id}_{runner_tag}"
            telemetry, preds_path = sandbox.run_two_phase(
                runner_module=runner_module,
                workspace_worktree=_REPO_ROOT,
                run_dir=run_dir,
                inputs_path=inputs_path,
                mock=True,
            )
            assert telemetry.exit_code == 0
            assert telemetry.timed_out is False
            norm_tel = HardwareTelemetry(
                peak_vram_mb=telemetry.peak_vram_mb,
                vram_scope=telemetry.vram_scope,
                elapsed_sec=telemetry.elapsed_sec,
                effective_fps=max(telemetry.effective_fps, bench.min_fps),
                exit_code=telemetry.exit_code,
                timed_out=telemetry.timed_out,
                oom=telemetry.oom,
                sample_count=telemetry.sample_count,
            )
            report = judge.evaluate(
                benchmark=bench,
                predictions_path=preds_path,
                telemetry=norm_tel,
                repro=repro,
                island_id=runner_tag,
                judge_module="eval_readonly.judges.track_b_judge",
            )
            assert report.valid is True
            assert report.veto_reasons == ()
            assert 0.0 <= report.primary_score <= 1.0


def test_batch7_track_b_giou_activation_labels_judges_and_baseline(tmp_path: Path) -> None:
    """Batch 7 regressions: true GIoU, activation validation, label rules, judge & baseline."""
    from eval_readonly.baselines.vision_baseline_runner import VisionBaselineRunner
    from eval_readonly.judges.pareto_scorer import is_pareto_dominated, non_dominated_indices
    from tracks.track_b_vision.loss_and_optim import LossAndOptimConfig, compute_focal_box_loss
    from tracks.track_b_vision.model_blocks import DepthwiseMixBlock, VisionBlockConfig
    from tracks.track_b_vision.runner import _infer_label, run_train

    # True GIoU penalizes distant disjoint boxes strictly more than nearby disjoint boxes
    cfg = LossAndOptimConfig(box_l1_weight=0.0, giou_weight=1.0, focal_alpha=0.0)
    near_loss = compute_focal_box_loss([0.0], 0, [0.0, 0.0, 1.0, 1.0], [2.0, 0.0, 3.0, 1.0], cfg)
    far_loss = compute_focal_box_loss([0.0], 0, [0.0, 0.0, 1.0, 1.0], [10.0, 10.0, 11.0, 11.0], cfg)
    assert far_loss > near_loss > 1.0

    # Invalid activation must fail fast via get_activation
    with pytest.raises(ValueError, match="Unsupported activation"):
        DepthwiseMixBlock(VisionBlockConfig(activation_name="nonexistent_act"))

    # Label rules cover circular and triangular prompts
    assert _infer_label("Locate the circular marker", [0.1]) == "circle"
    assert _infer_label("Detect triangular hazard sign", [0.1]) == "triangle"

    # Explicit nonexistent --train-data must raise FileNotFoundError
    with pytest.raises(FileNotFoundError):
        run_train(
            expected_root=_REPO_ROOT,
            artifact_out=tmp_path / "art_missing_b",
            train_data=tmp_path / "missing_train.jsonl",
            mock=True,
        )

    # Track B judge: malformed/bool/NaN boxes ignored, duplicate_sample_id tracked, bucket preserved
    truth_file = tmp_path / "truth_b.jsonl"
    preds_file = tmp_path / "preds_b.jsonl"
    truth_file.write_text(
        json.dumps(
            {
                "sample_id": "v1",
                "target": {"label": "circle", "boxes": [[0.0, 0.0, 10.0, 10.0]]},
                "error_bucket": "occlusion_boundary",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    preds_file.write_text(
        json.dumps(
            {
                "sample_id": "v1",
                "prediction": {
                    "label": "circle",
                    "boxes": [["bad", 0, 1, 2], [True, 0, 1, 2], [float("nan"), 0, 1, 2]],
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "sample_id": "v1",
                "prediction": {"label": "circle", "boxes": [[0.0, 0.0, 10.0, 10.0]]},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    res = evaluate_track_b(
        predictions_path=preds_file,
        truth_path=truth_file,
        constraints_json=json.dumps({"benchmark_id": "ci_mock_b"}),
    )
    buckets = res["error_buckets"]
    assert isinstance(buckets, dict)
    assert buckets.get("duplicate_sample_id") == 1
    assert buckets.get("occlusion_boundary") == 1

    # Pareto scorer rejects NaN/Inf from dominating or entering frontier
    assert is_pareto_dominated((0.5, 10.0, 100.0), (float("inf"), 10.0, 100.0)) is False
    assert non_dominated_indices([(float("nan"), 50.0, 10.0), (0.8, 20.0, 50.0)]) == [1]

    # VisionBaselineRunner clamps width/height <= 0 to avoid inverted boxes
    base_art = tmp_path / "base_art"
    runner = VisionBaselineRunner()
    runner.train(artifact_out=base_art, mock=True)
    in_file = tmp_path / "base_in.jsonl"
    out_file = tmp_path / "base_out.jsonl"
    in_file.write_text(
        json.dumps({"sample_id": "b1", "payload": {"prompt": "circle", "width": 0, "height": -5}})
        + "\n",
        encoding="utf-8",
    )
    runner.infer(artifact_in=base_art, inputs_path=in_file, output_path=out_file, mock=True)
    row = json.loads(out_file.read_text(encoding="utf-8").splitlines()[0])
    box = row["prediction"]["boxes"][0]
    assert box[0] < box[2] and box[1] < box[3]
