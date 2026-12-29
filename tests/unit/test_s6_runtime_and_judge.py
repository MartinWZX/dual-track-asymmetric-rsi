from __future__ import annotations

import ast
import hashlib
import importlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest
import yaml

from src.contracts.exceptions import (
    IntegrityViolationError,
    ReadOnlyViolationError,
    RsiBaseError,
    SandboxExecutionError,
)
from src.contracts.interfaces.s6_runtime import (
    CostStoreProtocol,
    HardwareMonitorProtocol,
    JudgeAdapterProtocol,
    LedgerProtocol,
    SandboxRunnerProtocol,
)
from src.contracts.schemas.common import (
    ApiCostRecord,
    CanonicalTokenUsage,
    ReproQuadruple,
    TrackId,
)
from src.contracts.schemas.config import BenchmarkSpec, SystemConfig, TrackSpec
from src.contracts.schemas.eval_report import (
    EvalReport,
    HardwareTelemetry,
    JudgeOutput,
    frontier_rank_key,
    is_better_frontier_candidate,
)
from src.contracts.schemas.meta_review import FsmStateRecord, MetaRevisionDecision

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HEX64_A = "a" * 64
_HEX64_B = "b" * 64
_COMMIT_A = "1" * 40
_COMMIT_B = "2" * 40
_COMMIT_C = "3" * 40
_HARNESS_A = "4" * 40
_HARNESS_B = "5" * 40


def _make_system_config(
    *,
    workspace_root: Path,
    eval_manifest_path: Path,
    anchor_sha256: str | None = None,
    sandbox_mode: str = "subprocess_pgroup",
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
        sandbox_mode=sandbox_mode,  # type: ignore[arg-type]
        workspace_root=str(workspace_root),
        ledger_db_path=str(workspace_root / "ledger.sqlite"),
        eval_manifest_path=str(eval_manifest_path),
        eval_manifest_anchor_sha256=anchor_sha256,
        knowledge_cutoff_date="2026-01-01",
        tracks=tracks,
    )


def _make_repro(
    *,
    code_commit: str = _COMMIT_A,
    harness_commit: str = _HARNESS_A,
    manifest_sha: str = _HEX64_A,
    config_sha: str = _HEX64_B,
) -> ReproQuadruple:
    return ReproQuadruple(
        code_commit_hash=code_commit,
        harness_commit_hash=harness_commit,
        eval_manifest_sha256=manifest_sha,
        config_sha256=config_sha,
    )


def _make_report(
    *,
    track_id: TrackId = TrackId.TRACK_A,
    benchmark_id: str = "ci_mock_a",
    island_id: str = "island-ci_mock_a-0",
    primary_score: float = 0.85,
    effective_fps: float = 20.0,
    peak_vram_mb: float = 1024.0,
    valid: bool = True,
    ab_arm: str = "none",
    meta_revision_id: int | None = None,
    code_commit: str = _COMMIT_A,
    harness_commit: str = _HARNESS_A,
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
        veto_reasons=() if valid else ("constraint_failed",),
        error_buckets={"mismatch": 0 if valid else 1},
        applied_constraints_sha256=_HEX64_A,
        repro=_make_repro(code_commit=code_commit, harness_commit=harness_commit),
        ab_arm=ab_arm,  # type: ignore[arg-type]
        meta_revision_id=meta_revision_id,
    )


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(json.dumps(row, ensure_ascii=True) + "\n" for row in rows)
    path.write_text(content, encoding="utf-8", newline="\n")


def _canonical_constraints_json(benchmark: BenchmarkSpec) -> str:
    payload = {
        "benchmark_id": benchmark.benchmark_id,
        "max_vram_mb": benchmark.max_vram_mb,
        "min_fps": benchmark.min_fps,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# ---------------------------------------------------------------------------
# 1. M16 HardwareMonitor (src/runtime/hardware_monitor.py)
# ---------------------------------------------------------------------------


def test_hardware_monitor_implements_protocol() -> None:
    from src.runtime.hardware_monitor import HardwareMonitor

    monitor = HardwareMonitor()
    assert isinstance(monitor, HardwareMonitorProtocol)


def test_build_sanitized_env_strips_secrets_and_enforces_minimal_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.runtime.hardware_monitor import build_sanitized_env

    expected_root = tmp_path / "worktree"
    run_tmp_dir = tmp_path / "run_dir" / "tmp"
    expected_root.mkdir(parents=True)
    run_tmp_dir.mkdir(parents=True)

    # Dynamically construct test secret values to comply with R-PRIV-5.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "proj-" + "0123456789abcdef0123")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_" + "0123456789abcdef0123456789")
    monkeypatch.setenv("APP_CLIENT_SECRET", "sec_" + "0123456789abcdef")
    monkeypatch.setenv("DB_PASSWORD", "pwd_" + "0123456789abcdef")
    monkeypatch.setenv("HTTPS_PROXY", "http://" + "alice" + ":pw123" + "@proxy.example.com:8443")
    monkeypatch.setenv("HTTP_PROXY", "http://" + "bob" + ":pw456" + "@proxy.example.com:8080")
    monkeypatch.setenv("ALL_PROXY", "socks5://" + "carol" + ":pw789" + "@proxy.example.com:1080")
    monkeypatch.setenv("UNRELATED_HOST_VAR", "must_not_leak")
    monkeypatch.setenv("OMP_NUM_THREADS", "2")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "other_root"))

    env = build_sanitized_env(
        expected_root,
        run_tmp_dir,
        extra_env={"RSI_SAFE_MODE": "1"},
    )

    for forbidden_key in (
        "OPENAI_API_KEY",
        "GITHUB_TOKEN",
        "APP_CLIENT_SECRET",
        "DB_PASSWORD",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "ALL_PROXY",
        "UNRELATED_HOST_VAR",
    ):
        assert forbidden_key not in env

    assert env["OMP_NUM_THREADS"] == "2"
    assert env["RSI_SAFE_MODE"] == "1"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"

    pythonpath_entries = env["PYTHONPATH"].split(os.pathsep)
    assert Path(pythonpath_entries[0]).resolve() == expected_root.resolve()

    for isolated_key in ("HOME", "TMPDIR", "TEMP", "TMP"):
        assert Path(env[isolated_key]).resolve() == run_tmp_dir.resolve()


def test_hardware_monitor_mock_subprocess_and_nonzero_exit(tmp_path: Path) -> None:
    from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env

    monitor = HardwareMonitor()
    run_tmp = tmp_path / "tmp"
    run_tmp.mkdir(parents=True)
    env = build_sanitized_env(tmp_path, run_tmp)

    ok_tel = monitor.measure_subprocess(
        [sys.executable, "-c", "print('hello')"],
        cwd=tmp_path,
        env=env,
        timeout_sec=5.0,
        poll_interval_sec=0.05,
        sample_count=4,
        use_nvml=False,
    )
    assert ok_tel.exit_code == 0
    assert ok_tel.timed_out is False
    assert ok_tel.oom is False
    assert ok_tel.vram_scope == "cpu_mock_zero"
    assert ok_tel.peak_vram_mb == 0.0
    assert ok_tel.elapsed_sec > 0.0
    assert ok_tel.sample_count == 4
    assert ok_tel.effective_fps > 0.0

    fail_tel = monitor.measure_subprocess(
        [sys.executable, "-c", "import sys; sys.exit(7)"],
        cwd=tmp_path,
        env=env,
        timeout_sec=5.0,
        poll_interval_sec=0.05,
        sample_count=2,
        use_nvml=False,
    )
    assert fail_tel.exit_code == 7
    assert fail_tel.timed_out is False
    assert fail_tel.vram_scope == "cpu_mock_zero"


def test_hardware_monitor_timeout_and_missing_nvml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env

    monitor = HardwareMonitor()
    run_tmp = tmp_path / "tmp"
    run_tmp.mkdir(parents=True)
    env = build_sanitized_env(tmp_path, run_tmp)

    timeout_tel = monitor.measure_subprocess(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=tmp_path,
        env=env,
        timeout_sec=0.2,
        poll_interval_sec=0.05,
        sample_count=2,
        use_nvml=False,
    )
    assert timeout_tel.timed_out is True
    assert timeout_tel.exit_code != 0
    assert timeout_tel.elapsed_sec > 0.0

    monkeypatch.setitem(sys.modules, "pynvml", None)
    with pytest.raises(SandboxExecutionError):
        monitor.measure_subprocess(
            [sys.executable, "-c", "print('gpu')"],
            cwd=tmp_path,
            env=env,
            timeout_sec=5.0,
            poll_interval_sec=0.05,
            sample_count=1,
            use_nvml=True,
        )


def test_terminate_process_tree_stops_running_process(tmp_path: Path) -> None:
    from src.runtime.hardware_monitor import terminate_process_tree

    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        cwd=tmp_path,
        start_new_session=(os.name == "posix"),
    )
    try:
        assert proc.poll() is None
        terminate_process_tree(proc)
        rc = proc.wait(timeout=5.0)
        assert rc != 0
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5.0)


# ---------------------------------------------------------------------------
# 2. M16 SandboxRunner & Manifest SSOT (src/runtime/sandbox_runner.py)
# ---------------------------------------------------------------------------


def test_eval_manifest_compute_write_verify_and_tamper_detection(tmp_path: Path) -> None:
    from src.runtime.sandbox_runner import (
        compute_eval_manifest,
        verify_eval_manifest,
        write_eval_manifest,
    )

    repo_root = tmp_path / "repo"
    eval_dir = repo_root / "eval_readonly"
    (eval_dir / "datasets").mkdir(parents=True)
    (eval_dir / "judges").mkdir(parents=True)
    (eval_dir / "__pycache__").mkdir(parents=True)

    (eval_dir / "datasets" / "a.jsonl").write_text('{"sample_id":"s1"}\n', encoding="utf-8")
    (eval_dir / "judges" / "b.py").write_text("VALUE = 1\n", encoding="utf-8")
    (eval_dir / "a-b.txt").write_text("sorting check\n", encoding="utf-8")
    (eval_dir / "__pycache__" / "ignored.cpython-311.pyc").write_bytes(b"\x00\x01\x02")
    manifest_path = eval_dir / "integrity_manifest.sha256"
    manifest_path.write_text("stale manifest\n", encoding="utf-8")

    computed_a = compute_eval_manifest(eval_dir)
    computed_b = compute_eval_manifest(eval_dir)
    assert computed_a == computed_b
    assert "\r" not in computed_a
    assert "__pycache__" not in computed_a

    anchor = write_eval_manifest(eval_dir, manifest_path)
    assert len(anchor) == 64
    raw_manifest = manifest_path.read_bytes()
    assert b"\r\n" not in raw_manifest
    assert hashlib.sha256(raw_manifest).hexdigest() == anchor

    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    recorded_paths = [line.split()[-1] for line in lines]
    assert "integrity_manifest.sha256" not in recorded_paths
    assert all("__pycache__" not in p for p in recorded_paths)
    assert recorded_paths == [str(p) for p in sorted(PurePosixPath(x) for x in recorded_paths)]

    assert verify_eval_manifest(repo_root, manifest_path, anchor) == anchor

    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, None)

    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, "0" * 64)

    (eval_dir / "datasets" / "a.jsonl").write_text('{"sample_id":"tampered"}\n', encoding="utf-8")
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)


def test_sandbox_runner_rejects_eval_readonly_train_data(tmp_path: Path) -> None:
    from src.runtime.sandbox_runner import SandboxRunner

    repo_root = tmp_path / "repo"
    eval_dir = repo_root / "eval_readonly" / "datasets"
    eval_dir.mkdir(parents=True)
    leak_file = eval_dir / "secret_truth.jsonl"
    leak_file.write_text('{"sample_id":"s1"}\n', encoding="utf-8")

    worktree = repo_root / "workspace" / "island_0"
    worktree.mkdir(parents=True)
    inputs_file = tmp_path / "inputs.jsonl"
    inputs_file.write_text('{"sample_id":"s1"}\n', encoding="utf-8")
    run_dir = repo_root / "workspace" / "runs" / "r1"

    cfg = _make_system_config(
        workspace_root=repo_root / "workspace",
        eval_manifest_path=repo_root / "eval_readonly" / "integrity_manifest.sha256",
    )
    runner = SandboxRunner(cfg)
    assert isinstance(runner, SandboxRunnerProtocol)

    with pytest.raises(ReadOnlyViolationError):
        runner.run_two_phase(
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=worktree,
            run_dir=run_dir,
            inputs_path=inputs_file,
            train_data=leak_file,
            mock=True,
        )

    symlink_train = tmp_path / "sneaky_train_link.jsonl"
    symlink_train.symlink_to(leak_file)
    with pytest.raises(ReadOnlyViolationError):
        runner.run_two_phase(
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=worktree,
            run_dir=run_dir,
            inputs_path=inputs_file,
            train_data=symlink_train,
            mock=True,
        )


def test_sandbox_runner_two_phase_subprocess_execution(tmp_path: Path) -> None:
    from src.runtime.sandbox_runner import SandboxRunner

    worktree = tmp_path / "worktree"
    pkg_dir = worktree / "tracks" / "mock_track"
    pkg_dir.mkdir(parents=True)
    (worktree / "tracks" / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "runner.py").write_text(
        "\n".join(
            [
                "import argparse, json",
                "from pathlib import Path",
                "parser = argparse.ArgumentParser()",
                "parser.add_argument('--phase', required=True)",
                "parser.add_argument('--expected-root', required=True)",
                "parser.add_argument('--artifact-out')",
                "parser.add_argument('--artifact-in')",
                "parser.add_argument('--train-data')",
                "parser.add_argument('--slices')",
                "parser.add_argument('--inputs')",
                "parser.add_argument('--output')",
                "parser.add_argument('--mock', action='store_true')",
                "args = parser.parse_args()",
                "root_ok = Path(__file__).resolve().is_relative_to(",
                "    Path(args.expected_root).resolve()",
                ")",
                "assert root_ok",
                "if args.phase == 'train':",
                "    art = Path(args.artifact_out)",
                "    art.mkdir(parents=True, exist_ok=True)",
                "    (art / 'model.json').write_text(json.dumps({'ok': True}), encoding='utf-8')",
                "else:",
                "    art_in = Path(args.artifact_in)",
                "    assert (art_in / 'model.json').is_file()",
                "    raw_lines = Path(args.inputs).read_text(encoding='utf-8').splitlines()",
                "    rows = [json.loads(line) for line in raw_lines if line.strip()]",
                "    out = Path(args.output)",
                "    out.parent.mkdir(parents=True, exist_ok=True)",
                "    pred = {'answer_text': 'ok'}",
                "    lines = [",
                "        json.dumps({'sample_id': r['sample_id'], 'prediction': pred})",
                "        for r in rows",
                "    ]",
                "    out.write_text('\\n'.join(lines) + '\\n', encoding='utf-8')",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    inputs_file = tmp_path / "inputs.jsonl"
    _write_jsonl(
        inputs_file,
        [
            {"sample_id": "s1", "prompt": "q1"},
            {"sample_id": "s2", "prompt": "q2"},
        ],
    )
    run_dir = tmp_path / "workspace" / "runs" / "exp_1"
    cfg = _make_system_config(
        workspace_root=tmp_path / "workspace",
        eval_manifest_path=tmp_path / "eval_readonly" / "integrity_manifest.sha256",
    )
    runner = SandboxRunner(cfg)

    telemetry, preds_path = runner.run_two_phase(
        runner_module="tracks.mock_track.runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_file,
        mock=True,
    )

    assert telemetry.exit_code == 0
    assert telemetry.timed_out is False
    assert telemetry.vram_scope == "cpu_mock_zero"
    assert preds_path.is_file()
    assert len(preds_path.read_text(encoding="utf-8").splitlines()) == 2
    assert (run_dir / "m16_telemetry.json").is_file()


def test_sandbox_runner_build_docker_command_phase1_and_phase2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.runtime.sandbox_runner import SandboxRunner

    repo_root = tmp_path / "repo"
    (repo_root / "eval_readonly" / "baselines").mkdir(parents=True)
    (repo_root / "eval_readonly" / "__init__.py").write_text("", encoding="utf-8")
    (repo_root / "eval_readonly" / "baselines" / "__init__.py").write_text("", encoding="utf-8")
    (repo_root / "eval_readonly" / "baselines" / "llm_baseline_runner.py").write_text(
        "pass\n", encoding="utf-8"
    )
    worktree = repo_root / "workspace" / "island_0"
    worktree.mkdir(parents=True)
    run_dir = repo_root / "workspace" / "runs" / "docker_run"
    inputs_file = repo_root / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"
    inputs_file.parent.mkdir(parents=True)
    inputs_file.write_text('{"sample_id":"s1"}\n', encoding="utf-8")
    train_data = repo_root / "workspace" / "train_flywheel.jsonl"
    train_data.write_text('{"sample_id":"t1"}\n', encoding="utf-8")
    slices_file = repo_root / "workspace" / "slices.json"
    slices_file.write_text("{}\n", encoding="utf-8")

    monkeypatch.chdir(repo_root)
    cfg = _make_system_config(
        workspace_root=repo_root / "workspace",
        eval_manifest_path=repo_root / "eval_readonly" / "integrity_manifest.sha256",
        sandbox_mode="docker",
    )
    runner = SandboxRunner(cfg)

    p1_cmd = runner.build_docker_command(
        phase="train",
        runner_module="eval_readonly.baselines.llm_baseline_runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_file,
        train_data=train_data,
        slices_path=slices_file,
        mock=True,
    )
    p1_joined = " ".join(p1_cmd)
    assert p1_cmd[0] == "docker"
    assert "--read-only" in p1_cmd
    assert "--network=none" in p1_cmd or ("--network" in p1_cmd and "none" in p1_cmd)
    assert any(tok.endswith(":/workspace:ro") for tok in p1_cmd)
    assert any(tok.endswith(":/workspace/eval_readonly/__init__.py:ro") for tok in p1_cmd)
    assert any(tok.endswith(":/workspace/eval_readonly/baselines:ro") for tok in p1_cmd)
    assert any(tok.endswith(":/outputs") and not tok.endswith(":ro") for tok in p1_cmd)
    assert any(":/train_data:ro" in tok for tok in p1_cmd)
    assert any(":/slices:ro" in tok for tok in p1_cmd)
    assert "--phase train" in p1_joined
    assert "--expected-root /workspace" in p1_joined
    assert "--artifact-out /outputs/artifact" in p1_joined
    for forbidden in ("eval_readonly/judges", "_truth.jsonl", "configs/", "harnesses/"):
        assert forbidden not in p1_joined

    p2_cmd = runner.build_docker_command(
        phase="infer",
        runner_module="eval_readonly.baselines.llm_baseline_runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_file,
        mock=True,
    )
    p2_joined = " ".join(p2_cmd)
    assert "--read-only" in p2_cmd
    assert any(tok.endswith(":/artifact:ro") for tok in p2_cmd)
    assert any(tok.endswith(":/inputs:ro") for tok in p2_cmd)
    assert any(tok.endswith(":/outputs") and not tok.endswith(":ro") for tok in p2_cmd)
    assert "--phase infer" in p2_joined
    assert "--expected-root /workspace" in p2_joined
    assert "--artifact-in /artifact" in p2_joined
    assert f"--inputs /inputs/{inputs_file.name}" in p2_joined
    assert "--output /outputs/predictions.jsonl" in p2_joined
    for forbidden in ("eval_readonly/judges", "_truth.jsonl", "configs/", "harnesses/"):
        assert forbidden not in p2_joined

    track_cmd = runner.build_docker_command(
        phase="train",
        runner_module="tracks.track_a_llm.runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_file,
        mock=True,
    )
    assert not any("/workspace/eval_readonly" in tok for tok in track_cmd)


# ---------------------------------------------------------------------------
# 3. M17 Pure-Stdlib Judges & JudgeAdapter
# ---------------------------------------------------------------------------


def test_judges_are_pure_stdlib_and_importable() -> None:
    for mod_name in (
        "eval_readonly.judges.pareto_scorer",
        "eval_readonly.judges.track_a_judge",
        "eval_readonly.judges.track_b_judge",
    ):
        mod = importlib.import_module(mod_name)
        assert mod.__file__ is not None
        tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in sys.stdlib_module_names or alias.name.startswith(
                        "eval_readonly.judges"
                    )
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    assert node.level == 1
                elif node.module:
                    top = node.module.split(".")[0]
                    assert top in sys.stdlib_module_names or node.module.startswith(
                        "eval_readonly.judges"
                    )


def test_track_a_judge_cli_exact_match_and_f1(tmp_path: Path) -> None:
    truth_path = tmp_path / "truth_a.jsonl"
    preds_perfect = tmp_path / "preds_a_perfect.jsonl"
    preds_partial = tmp_path / "preds_a_partial.jsonl"

    _write_jsonl(
        truth_path,
        [
            {"sample_id": "s1", "target": {"answer_text": "hello world"}},
            {"sample_id": "s2", "target": {"answer_text": "alpha beta"}},
        ],
    )
    _write_jsonl(
        preds_perfect,
        [
            {"sample_id": "s1", "prediction": {"answer_text": "hello world"}},
            {"sample_id": "s2", "prediction": {"answer_text": "alpha beta"}},
        ],
    )
    _write_jsonl(
        preds_partial,
        [
            {"sample_id": "s1", "prediction": {"answer_text": "hello there"}},
            {"sample_id": "s2", "prediction": {"answer_text": "gamma delta"}},
        ],
    )

    constraints_json = json.dumps(
        {"benchmark_id": "ci_mock_a", "max_vram_mb": 4096.0, "min_fps": 5.0},
        sort_keys=True,
        separators=(",", ":"),
    )
    expected_sha = hashlib.sha256(constraints_json.encode("utf-8")).hexdigest()

    proc_ok = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "eval_readonly.judges.track_a_judge",
            "--predictions",
            str(preds_perfect),
            "--truth",
            str(truth_path),
            "--constraints-json",
            constraints_json,
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    out_ok = JudgeOutput.model_validate_json(proc_ok.stdout)
    assert out_ok.primary_score == pytest.approx(1.0)
    assert out_ok.sample_count == 2
    assert out_ok.sample_ids == ("s1", "s2")
    assert out_ok.applied_constraints_sha256 == expected_sha
    assert out_ok.details["format_compliance_rate"] == pytest.approx(1.0)
    assert out_ok.details["hallucination_rate"] == pytest.approx(0.0)
    assert out_ok.details["general_retention_score"] == pytest.approx(1.0)

    proc_part = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "eval_readonly.judges.track_a_judge",
            "--predictions",
            str(preds_partial),
            "--truth",
            str(truth_path),
            "--constraints-json",
            constraints_json,
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_part.returncode == 0, proc_part.stderr
    out_part = JudgeOutput.model_validate_json(proc_part.stdout)
    assert 0.0 <= out_part.primary_score < 1.0
    assert sum(out_part.error_buckets.values()) >= 1


def test_track_b_judge_cli_iou_and_label_accuracy(tmp_path: Path) -> None:
    truth_path = tmp_path / "truth_b.jsonl"
    preds_perfect = tmp_path / "preds_b_perfect.jsonl"
    preds_bad = tmp_path / "preds_b_bad.jsonl"

    _write_jsonl(
        truth_path,
        [
            {"sample_id": "b1", "target": {"label": "car", "boxes": [[0.0, 0.0, 10.0, 10.0]]}},
            {"sample_id": "b2", "target": {"label": "person", "boxes": [[5.0, 5.0, 15.0, 15.0]]}},
        ],
    )
    _write_jsonl(
        preds_perfect,
        [
            {"sample_id": "b1", "prediction": {"label": "car", "boxes": [[0.0, 0.0, 10.0, 10.0]]}},
            {
                "sample_id": "b2",
                "prediction": {"label": "person", "boxes": [[5.0, 5.0, 15.0, 15.0]]},
            },
        ],
    )
    _write_jsonl(
        preds_bad,
        [
            {
                "sample_id": "b1",
                "prediction": {"label": "truck", "boxes": [[50.0, 50.0, 60.0, 60.0]]},
            },
            {
                "sample_id": "b2",
                "prediction": {"label": "person", "boxes": [[5.0, 5.0, 8.0, 8.0]]},
            },
        ],
    )

    constraints_json = json.dumps(
        {"benchmark_id": "ci_mock_b", "max_vram_mb": 4096.0, "min_fps": 5.0},
        sort_keys=True,
        separators=(",", ":"),
    )
    expected_sha = hashlib.sha256(constraints_json.encode("utf-8")).hexdigest()

    proc_ok = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "eval_readonly.judges.track_b_judge",
            "--predictions",
            str(preds_perfect),
            "--truth",
            str(truth_path),
            "--constraints-json",
            constraints_json,
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    out_ok = JudgeOutput.model_validate_json(proc_ok.stdout)
    assert out_ok.primary_score == pytest.approx(1.0)
    assert out_ok.sample_count == 2
    assert out_ok.sample_ids == ("b1", "b2")
    assert out_ok.applied_constraints_sha256 == expected_sha
    assert out_ok.details["map_50"] == pytest.approx(1.0)
    assert out_ok.details["map_50_95"] == pytest.approx(1.0)
    assert out_ok.details["mean_dice"] == pytest.approx(1.0)
    assert out_ok.details["top1_accuracy"] == pytest.approx(1.0)

    proc_bad = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "eval_readonly.judges.track_b_judge",
            "--predictions",
            str(preds_bad),
            "--truth",
            str(truth_path),
            "--constraints-json",
            constraints_json,
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bad.returncode == 0, proc_bad.stderr
    out_bad = JudgeOutput.model_validate_json(proc_bad.stdout)
    assert 0.0 <= out_bad.primary_score < 1.0
    assert sum(out_bad.error_buckets.values()) >= 1


def test_judge_adapter_valid_and_all_hard_veto_conditions(tmp_path: Path) -> None:
    from src.runtime.judge_adapter import JudgeAdapter

    adapter = JudgeAdapter()
    assert isinstance(adapter, JudgeAdapterProtocol)

    inputs_path = tmp_path / "inputs.jsonl"
    truth_path = tmp_path / "truth.jsonl"
    preds_path = tmp_path / "predictions.jsonl"
    preds_mismatch = tmp_path / "predictions_mismatch.jsonl"

    _write_jsonl(inputs_path, [{"sample_id": "s1"}, {"sample_id": "s2"}])
    _write_jsonl(
        truth_path,
        [
            {"sample_id": "s1", "target": {"answer_text": "yes"}},
            {"sample_id": "s2", "target": {"answer_text": "no"}},
        ],
    )
    _write_jsonl(
        preds_path,
        [
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
            {"sample_id": "s2", "prediction": {"answer_text": "no"}},
        ],
    )
    _write_jsonl(
        preds_mismatch,
        [
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
            {"sample_id": "s_forged", "prediction": {"answer_text": "no"}},
        ],
    )

    benchmark = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(inputs_path),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    repro = _make_repro()

    base_tel = HardwareTelemetry(
        peak_vram_mb=1024.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.1,
        effective_fps=20.0,
        exit_code=0,
        timed_out=False,
        oom=False,
        sample_count=2,
    )
    valid_report = adapter.evaluate(
        benchmark=benchmark,
        predictions_path=preds_path,
        telemetry=base_tel,
        repro=repro,
        island_id="island-ci_mock_a-0",
        judge_module="eval_readonly.judges.track_a_judge",
    )
    assert valid_report.valid is True
    assert valid_report.veto_reasons == ()
    assert valid_report.primary_score == pytest.approx(1.0)
    assert valid_report.applied_constraints_sha256 == hashlib.sha256(
        _canonical_constraints_json(benchmark).encode("utf-8")
    ).hexdigest()

    veto_telemetries = [
        base_tel.model_copy(update={"peak_vram_mb": 4096.1}),
        base_tel.model_copy(update={"effective_fps": 4.9}),
        base_tel.model_copy(update={"exit_code": 1}),
        base_tel.model_copy(update={"timed_out": True}),
        base_tel.model_copy(update={"oom": True}),
    ]
    for bad_tel in veto_telemetries:
        rep = adapter.evaluate(
            benchmark=benchmark,
            predictions_path=preds_path,
            telemetry=bad_tel,
            repro=repro,
            island_id="island-ci_mock_a-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )
        assert rep.valid is False
        assert len(rep.veto_reasons) >= 1

    mismatch_rep = adapter.evaluate(
        benchmark=benchmark,
        predictions_path=preds_mismatch,
        telemetry=base_tel,
        repro=repro,
        island_id="island-ci_mock_a-0",
        judge_module="eval_readonly.judges.track_a_judge",
    )
    assert mismatch_rep.valid is False
    assert len(mismatch_rep.veto_reasons) >= 1


def test_judge_adapter_rejects_symlink_and_oversized_predictions(tmp_path: Path) -> None:
    from src.runtime.judge_adapter import JudgeAdapter

    adapter = JudgeAdapter()
    truth_path = tmp_path / "truth.jsonl"
    real_preds = tmp_path / "real_preds.jsonl"
    link_preds = tmp_path / "link_preds.jsonl"
    oversize_preds = tmp_path / "oversize_preds.jsonl"

    _write_jsonl(truth_path, [{"sample_id": "s1", "target": {"answer_text": "ok"}}])
    _write_jsonl(real_preds, [{"sample_id": "s1", "prediction": {"answer_text": "ok"}}])
    link_preds.symlink_to(real_preds)
    oversize_preds.write_bytes(b" " * (20 * 1024 * 1024 + 1))

    benchmark = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(tmp_path / "inputs.jsonl"),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    tel = HardwareTelemetry(
        peak_vram_mb=512.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.1,
        effective_fps=10.0,
        exit_code=0,
        sample_count=1,
    )
    repro = _make_repro()

    with pytest.raises(RsiBaseError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=link_preds,
            telemetry=tel,
            repro=repro,
            island_id="island-ci_mock_a-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )

    with pytest.raises(RsiBaseError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=oversize_preds,
            telemetry=tel,
            repro=repro,
            island_id="island-ci_mock_a-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )


def test_frontier_rank_key_total_ordering_on_eval_reports() -> None:
    r_high_score = _make_report(primary_score=0.90, effective_fps=10.0, peak_vram_mb=2048.0)
    r_high_fps = _make_report(primary_score=0.80, effective_fps=30.0, peak_vram_mb=2048.0)
    r_low_vram = _make_report(primary_score=0.80, effective_fps=20.0, peak_vram_mb=512.0)
    r_high_vram = _make_report(primary_score=0.80, effective_fps=20.0, peak_vram_mb=1024.0)
    r_invalid = _make_report(
        primary_score=0.99, effective_fps=99.0, peak_vram_mb=1.0, valid=False
    )

    assert frontier_rank_key(r_high_score, 10) > frontier_rank_key(r_high_fps, 1)
    assert frontier_rank_key(r_high_fps, 10) > frontier_rank_key(r_low_vram, 1)
    assert frontier_rank_key(r_low_vram, 10) > frontier_rank_key(r_high_vram, 1)
    assert frontier_rank_key(r_high_vram, 1) > frontier_rank_key(r_high_vram, 2)

    assert is_better_frontier_candidate(r_invalid, 1, r_high_vram, 2) is False
    assert is_better_frontier_candidate(r_high_vram, 2, r_invalid, 1) is True


# ---------------------------------------------------------------------------
# 4. M18 SqliteLedger (src/runtime/ledger.py)
# ---------------------------------------------------------------------------


def test_sqlite_ledger_wal_tables_and_fsm_columns(tmp_path: Path) -> None:
    from src.runtime.ledger import SqliteLedger

    db_path = tmp_path / "ledger.sqlite"
    ledger = SqliteLedger(db_path)
    assert isinstance(ledger, LedgerProtocol)
    assert isinstance(ledger, CostStoreProtocol)

    with sqlite3.connect(db_path) as conn:
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(journal_mode).lower() == "wal"

        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            ).fetchall()
        }
        assert {
            "experiments",
            "baselines",
            "meta_revisions",
            "fsm_state",
            "api_cost_ledger",
        }.issubset(tables)

        fsm_cols = [row[1] for row in conn.execute("PRAGMA table_info(fsm_state);").fetchall()]
        assert fsm_cols == [
            "track_id",
            "status",
            "active_harness_commit",
            "pending_revision_id",
            "ab_benchmark_id",
            "base_harness_commit",
            "cand_harness_commit",
            "anchor_code_commit",
            "anchor_frontier",
            "consecutive_rollbacks",
            "cooldown_remaining",
            "benchmark_axis_cursors_json",
        ]


def test_ledger_experiments_baselines_anchor_fallback_and_ab_queries(tmp_path: Path) -> None:
    from src.runtime.ledger import SqliteLedger

    ledger = SqliteLedger(tmp_path / "ledger.sqlite")

    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.0)
    assert (
        ledger.get_latest_island_commit(TrackId.TRACK_A, "ci_mock_a", "island-ci_mock_a-0")
        is None
    )

    ledger.record_baseline(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        baseline_name="llm_baseline",
        report=_make_report(primary_score=0.45),
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.45)

    # Invalid experiment must not raise anchor frontier.
    ledger.record_experiment(
        _make_report(primary_score=0.99, valid=False, code_commit=_COMMIT_B),
        axis_id="prompt_harness",
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.45)

    ledger.record_experiment(
        _make_report(
            primary_score=0.72,
            valid=True,
            island_id="island-ci_mock_a-0",
            code_commit=_COMMIT_B,
        ),
        axis_id="prompt_harness",
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.72)
    assert (
        ledger.get_latest_island_commit(TrackId.TRACK_A, "ci_mock_a", "island-ci_mock_a-0")
        == _COMMIT_B
    )

    base_1 = ledger.record_experiment(
        _make_report(
            primary_score=0.70,
            valid=True,
            ab_arm="base",
            meta_revision_id=1,
            code_commit=_COMMIT_A,
        ),
        axis_id="prompt_harness",
    )
    cand_1 = ledger.record_experiment(
        _make_report(
            primary_score=0.95,
            valid=False,
            ab_arm="cand",
            meta_revision_id=1,
            code_commit=_COMMIT_B,
        ),
        axis_id="prompt_harness",
    )
    base_2 = ledger.record_experiment(
        _make_report(
            primary_score=0.75,
            valid=True,
            ab_arm="base",
            meta_revision_id=1,
            code_commit=_COMMIT_A,
        ),
        axis_id="prompt_harness",
    )
    cand_2 = ledger.record_experiment(
        _make_report(
            primary_score=0.84,
            valid=True,
            ab_arm="cand",
            meta_revision_id=1,
            code_commit=_COMMIT_C,
        ),
        axis_id="prompt_harness",
    )

    base_rows, cand_rows = ledger.get_ab_arm_experiments(TrackId.TRACK_A, "ci_mock_a", 1)
    assert [r.experiment_id for r in base_rows] == [base_1, base_2]
    assert [r.experiment_id for r in cand_rows] == [cand_1, cand_2]

    best_cand = ledger.get_best_valid_ab_candidate(TrackId.TRACK_A, "ci_mock_a", 1)
    assert best_cand is not None
    assert best_cand.experiment_id == cand_2
    assert best_cand.code_commit_hash == _COMMIT_C


def test_ledger_fsm_state_roundtrip_and_atomic_meta_commit(tmp_path: Path) -> None:
    from src.runtime.ledger import SqliteLedger

    db_path = tmp_path / "ledger.sqlite"
    ledger = SqliteLedger(db_path)

    default_state = ledger.get_fsm_state(TrackId.TRACK_A, default_harness_commit=_HARNESS_A)
    assert default_state.track_id == TrackId.TRACK_A
    assert default_state.status == "IDLE"
    assert default_state.active_harness_commit == _HARNESS_A

    pending_state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="PENDING_AB_EVAL",
        active_harness_commit=_HARNESS_A,
        pending_revision_id=1,
        ab_benchmark_id="ci_mock_a",
        base_harness_commit=_HARNESS_A,
        cand_harness_commit=_HARNESS_B,
        anchor_code_commit=_COMMIT_A,
        anchor_frontier=0.65,
        consecutive_rollbacks=1,
        cooldown_remaining=0,
        benchmark_axis_cursors={"ci_mock_a": 2, "ood_bench_llm": 1},
    )
    ledger.upsert_fsm_state(pending_state)
    loaded = ledger.get_fsm_state(TrackId.TRACK_A)
    assert loaded == pending_state

    decision = MetaRevisionDecision(
        revision_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        decision="ACCEPT_MERGE",
        k_base=0.01,
        k_cand=0.05,
        delta_k=0.04,
        r_valid=1.0,
        common_prefix_n=2,
        new_status="IDLE",
        new_active_harness_commit=_HARNESS_B,
        best_frontier_commit=_COMMIT_C,
        consecutive_rollbacks=0,
        cooldown_remaining=0,
    )
    next_state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="IDLE",
        active_harness_commit=_HARNESS_B,
        pending_revision_id=None,
        ab_benchmark_id=None,
        base_harness_commit=None,
        cand_harness_commit=None,
        anchor_code_commit=None,
        anchor_frontier=0.84,
        consecutive_rollbacks=0,
        cooldown_remaining=0,
        benchmark_axis_cursors={"ci_mock_a": 2, "ood_bench_llm": 1},
    )
    ledger.commit_meta_decision(decision, next_state)

    assert ledger.get_fsm_state(TrackId.TRACK_A) == next_state
    with sqlite3.connect(db_path) as conn:
        rev_rows = conn.execute(
            "SELECT revision_id, decision, delta_k FROM meta_revisions WHERE revision_id = 1;"
        ).fetchall()
        assert len(rev_rows) == 1
        assert rev_rows[0][1] == "ACCEPT_MERGE"


def test_ledger_api_cost_store_utc_accumulation_and_usage_estimated(tmp_path: Path) -> None:
    from src.runtime.ledger import SqliteLedger

    db_path = tmp_path / "ledger.sqlite"
    ledger = SqliteLedger(db_path)

    assert ledger.get_daily_cost("2026-12-06") == pytest.approx(0.0)

    ledger.record_api_cost(
        ApiCostRecord(
            model="mock-reasoning",
            provider="mock",
            utc_date="2026-12-06",
            usage=CanonicalTokenUsage(uncached_input_tokens=100, output_tokens=50),
            cost_usd=0.025,
            usage_estimated=False,
            call_kind="planner",
        )
    )
    ledger.record_api_cost(
        ApiCostRecord(
            model="mock-coding",
            provider="mock",
            utc_date="2026-12-06",
            usage=CanonicalTokenUsage(uncached_input_tokens=200, output_tokens=64),
            cost_usd=0.075,
            usage_estimated=True,
            call_kind="meta_evolver",
        )
    )
    ledger.record_api_cost(
        ApiCostRecord(
            model="mock-reasoning",
            provider="mock",
            utc_date="2026-12-07",
            usage=CanonicalTokenUsage(uncached_input_tokens=50, output_tokens=10),
            cost_usd=0.010,
            usage_estimated=False,
        )
    )

    assert ledger.get_daily_cost("2026-12-06") == pytest.approx(0.100)
    assert ledger.get_daily_cost("2026-12-07") == pytest.approx(0.010)

    with sqlite3.connect(db_path) as conn:
        est_flags = conn.execute(
            "SELECT usage_estimated FROM api_cost_ledger WHERE utc_date = '2026-12-06' ORDER BY id;"
        ).fetchall()
        assert [int(row[0]) for row in est_flags] == [0, 1]


def test_ledger_prune_non_frontier_artifacts_and_traversal_guard(tmp_path: Path) -> None:
    from src.runtime.ledger import SqliteLedger

    workspace_root = tmp_path / "workspace"
    runs_dir = workspace_root / "runs"
    runs_dir.mkdir(parents=True)
    ledger = SqliteLedger(workspace_root / "ledger.sqlite")

    # Record Pareto-dominated experiment and strictly better frontier experiment.
    ledger.record_experiment(
        _make_report(
            primary_score=0.50,
            effective_fps=10.0,
            peak_vram_mb=2048.0,
            valid=True,
            code_commit=_COMMIT_A,
        ),
        axis_id="prompt_harness",
    )
    ledger.record_experiment(
        _make_report(
            primary_score=0.90,
            effective_fps=30.0,
            peak_vram_mb=512.0,
            valid=True,
            code_commit=_COMMIT_B,
        ),
        axis_id="prompt_harness",
    )

    dominated_dir = runs_dir / _COMMIT_A
    frontier_dir = runs_dir / _COMMIT_B
    protected_dir = runs_dir / "active_island_keep"
    for d in (dominated_dir, frontier_dir, protected_dir):
        d.mkdir(parents=True)
        (d / "artifact.txt").write_text("data\n", encoding="utf-8")

    pruned = ledger.prune_non_frontier_artifacts(workspace_root, [protected_dir])
    assert dominated_dir in pruned or any(p.resolve() == dominated_dir.resolve() for p in pruned)
    assert not dominated_dir.exists()
    assert frontier_dir.exists()
    assert protected_dir.exists()

    # Symlink escaping workspace_root must raise ReadOnlyViolationError safely.
    outside_dir = tmp_path / "outside_secret"
    outside_dir.mkdir()
    sentinel = outside_dir / "sentinel.txt"
    sentinel.write_text("keep\n", encoding="utf-8")
    escape_link = runs_dir / "escape_link"
    escape_link.symlink_to(outside_dir)

    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(workspace_root, [protected_dir])
    assert sentinel.exists()


def test_format_pareto_dashboard_outputs_summary(tmp_path: Path) -> None:
    from src.runtime.ledger import SqliteLedger, format_pareto_dashboard

    ledger = SqliteLedger(tmp_path / "ledger.sqlite")
    ledger.record_experiment(
        _make_report(primary_score=0.88, effective_fps=25.0, peak_vram_mb=1024.0),
        axis_id="prompt_harness",
    )
    output = format_pareto_dashboard(ledger)
    assert isinstance(output, str)
    assert "ci_mock_a" in output
    assert "0.88" in output


# ---------------------------------------------------------------------------
# 5. BaseBaselineRunner & scripts/verify_readonly_hash.py
# ---------------------------------------------------------------------------


def test_base_baseline_runner_two_phase_and_expected_root_assertion(tmp_path: Path) -> None:
    from eval_readonly.baselines.base_baseline import BaseBaselineRunner

    class _DummyBaseline(BaseBaselineRunner):
        def train(
            self,
            *,
            artifact_out: Path,
            train_data: Path | None = None,
            slices_path: Path | None = None,
            mock: bool = False,
        ) -> None:
            artifact_out.mkdir(parents=True, exist_ok=True)
            payload = {
                "mock": mock,
                "has_train_data": train_data is not None,
                "has_slices": slices_path is not None,
            }
            (artifact_out / "state.json").write_text(json.dumps(payload), encoding="utf-8")

        def infer(
            self,
            *,
            artifact_in: Path,
            inputs_path: Path,
            output_path: Path,
            mock: bool = False,
        ) -> None:
            assert (artifact_in / "state.json").is_file()
            rows = [
                json.loads(line)
                for line in inputs_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            output_path.parent.mkdir(parents=True, exist_ok=True)
            _write_jsonl(
                output_path,
                [
                    {"sample_id": r["sample_id"], "prediction": {"answer_text": f"mock_{mock}"}}
                    for r in rows
                ],
            )

    runner = _DummyBaseline()
    art_dir = tmp_path / "phase1_out" / "artifact"
    inputs_file = tmp_path / "inputs.jsonl"
    out_file = tmp_path / "phase2_out" / "predictions.jsonl"
    _write_jsonl(inputs_file, [{"sample_id": "s1"}])

    rc_train = runner.main(
        [
            "--phase",
            "train",
            "--expected-root",
            str(_REPO_ROOT),
            "--artifact-out",
            str(art_dir),
            "--mock",
        ]
    )
    assert rc_train == 0
    assert (art_dir / "state.json").is_file()

    rc_infer = runner.main(
        [
            "--phase",
            "infer",
            "--expected-root",
            str(_REPO_ROOT),
            "--artifact-in",
            str(art_dir),
            "--inputs",
            str(inputs_file),
            "--output",
            str(out_file),
            "--mock",
        ]
    )
    assert rc_infer == 0
    assert out_file.is_file()

    wrong_root = tmp_path / "wrong_root"
    wrong_root.mkdir()
    with pytest.raises((PermissionError, ValueError, RuntimeError, SystemExit)):
        runner.main(
            [
                "--phase",
                "train",
                "--expected-root",
                str(wrong_root),
                "--artifact-out",
                str(art_dir),
                "--mock",
            ]
        )

    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "eval_readonly.baselines.base_baseline",
            "--phase",
            "train",
            "--expected-root",
            str(wrong_root),
            "--artifact-out",
            str(art_dir),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0


def test_verify_readonly_hash_cli_generate_and_verify_on_tmp_repo(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    eval_datasets = repo_root / "eval_readonly" / "datasets"
    configs_dir = repo_root / "configs"
    eval_datasets.mkdir(parents=True)
    configs_dir.mkdir(parents=True)

    sample_file = eval_datasets / "ci_mock_inputs.jsonl"
    sample_file.write_text('{"sample_id":"s1"}\n', encoding="utf-8")

    cfg = _make_system_config(
        workspace_root=repo_root / "workspace",
        eval_manifest_path=repo_root / "eval_readonly" / "integrity_manifest.sha256",
        anchor_sha256=None,
    )
    sys_yaml = configs_dir / "system.yaml"
    sys_yaml.write_text(yaml.safe_dump(cfg.model_dump(mode="json")), encoding="utf-8")

    gen_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.verify_readonly_hash",
            "--generate",
            "--repo-root",
            str(repo_root),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert gen_proc.returncode == 0, gen_proc.stderr
    manifest_path = repo_root / "eval_readonly" / "integrity_manifest.sha256"
    assert manifest_path.is_file()

    anchor = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    assert anchor in gen_proc.stdout

    # Verify fails while anchor in system.yaml is null, then succeeds once anchor is synced.
    fail_null_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.verify_readonly_hash",
            "--verify",
            "--repo-root",
            str(repo_root),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert fail_null_proc.returncode != 0

    updated_cfg = cfg.model_copy(update={"eval_manifest_anchor_sha256": anchor})
    sys_yaml.write_text(yaml.safe_dump(updated_cfg.model_dump(mode="json")), encoding="utf-8")

    ok_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.verify_readonly_hash",
            "--verify",
            "--repo-root",
            str(repo_root),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0, ok_proc.stderr

    sample_file.write_text('{"sample_id":"tampered"}\n', encoding="utf-8")
    tamper_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.verify_readonly_hash",
            "--verify",
            "--repo-root",
            str(repo_root),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert tamper_proc.returncode != 0


def test_judge_adapter_enforces_optional_track_a_quality_vetoes(tmp_path: Path) -> None:
    """Verify JudgeAdapter vetoes hallucination, format, and retention thresholds."""
    from src.contracts.schemas.common import ReproQuadruple
    from src.contracts.schemas.config import BenchmarkSpec
    from src.contracts.schemas.eval_report import HardwareTelemetry
    from src.runtime.judge_adapter import JudgeAdapter

    truth_path = tmp_path / "truth.jsonl"
    truth_path.write_text(
        '{"sample_id":"s1","target":{"answer_text":"{\\"ok\\": true}"},"error_bucket":"general"}\n',
        encoding="utf-8",
    )
    preds_path = tmp_path / "preds.jsonl"
    preds_path.write_text(
        '{"sample_id":"s1","prediction":{"answer_text":"wrong hallucinated free text"}}\n',
        encoding="utf-8",
    )
    bench = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path="eval_readonly/datasets/ci_mock_inputs.jsonl",
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
        max_hallucination_rate=0.10,
        min_format_compliance_rate=0.90,
        min_general_retention_score=0.80,
    )
    tel = HardwareTelemetry(
        peak_vram_mb=100.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.1,
        effective_fps=10.0,
        exit_code=0,
        timed_out=False,
        oom=False,
        sample_count=1,
    )
    repro = ReproQuadruple(
        code_commit_hash="a" * 40,
        harness_commit_hash="b" * 40,
        eval_manifest_sha256="c" * 64,
        config_sha256="d" * 64,
    )
    adapter = JudgeAdapter(repo_root=_REPO_ROOT)
    report = adapter.evaluate(
        benchmark=bench,
        predictions_path=preds_path,
        telemetry=tel,
        repro=repro,
        island_id="island-0",
        judge_module="eval_readonly.judges.track_a_judge",
    )
    assert report.valid is False
    assert any(r.startswith("hallucination_exceeded:") for r in report.veto_reasons)
    assert any(r.startswith("format_compliance_below_min:") for r in report.veto_reasons)
    assert any(r.startswith("general_retention_below_min:") for r in report.veto_reasons)


def test_batch4_judge_adapter_fail_closed_missing_quality_metrics_and_module_guard(
    tmp_path: Path,
) -> None:
    """DEF-026 & DEF-036: JudgeAdapter rejects non-eval_readonly modules and missing metrics."""
    from src.runtime.judge_adapter import JudgeAdapter

    eval_judges = tmp_path / "eval_readonly" / "judges"
    eval_judges.mkdir(parents=True)
    (tmp_path / "eval_readonly" / "__init__.py").write_text("", encoding="utf-8")
    (eval_judges / "__init__.py").write_text("", encoding="utf-8")
    (eval_judges / "sparse_judge.py").write_text(
        "import argparse, hashlib, json\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--predictions', required=True)\n"
        "p.add_argument('--truth', required=True)\n"
        "p.add_argument('--constraints-json', required=True)\n"
        "args = p.parse_args()\n"
        "sha = hashlib.sha256(args.constraints_json.encode('utf-8')).hexdigest()\n"
        "print(json.dumps({\n"
        "    'primary_score': 0.9,\n"
        "    'sample_count': 1,\n"
        "    'sample_ids': ['s1'],\n"
        "    'error_buckets': {},\n"
        "    'applied_constraints_sha256': sha,\n"
        "    'details': {},\n"
        "}))\n",
        encoding="utf-8",
    )

    truth_path = tmp_path / "truth.jsonl"
    truth_path.write_text('{"sample_id":"s1","target":{"answer_text":"ok"}}\n', encoding="utf-8")
    preds_path = tmp_path / "preds.jsonl"
    preds_path.write_text(
        '{"sample_id":"s1","prediction":{"answer_text":"ok"}}\n', encoding="utf-8"
    )
    bench = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(tmp_path / "inputs.jsonl"),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
        max_hallucination_rate=0.1,
        min_format_compliance_rate=0.9,
        min_general_retention_score=0.8,
    )
    tel = HardwareTelemetry(
        peak_vram_mb=100.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.1,
        effective_fps=10.0,
        exit_code=0,
        sample_count=1,
    )
    adapter = JudgeAdapter(repo_root=tmp_path)

    with pytest.raises(ReadOnlyViolationError):
        adapter.evaluate(
            benchmark=bench,
            predictions_path=preds_path,
            telemetry=tel,
            repro=_make_repro(),
            island_id="island-0",
            judge_module="os.path",
        )

    rep = adapter.evaluate(
        benchmark=bench,
        predictions_path=preds_path,
        telemetry=tel,
        repro=_make_repro(),
        island_id="island-0",
        judge_module="eval_readonly.judges.sparse_judge",
    )
    assert rep.valid is False
    assert "hallucination_rate_missing" in rep.veto_reasons
    assert "format_compliance_rate_missing" in rep.veto_reasons
    assert "general_retention_score_missing" in rep.veto_reasons


def test_batch4_sandbox_vram_scope_truth_and_slices_guards(tmp_path: Path) -> None:
    """DEF-026 & DEF-036: SandboxRunner blocks _truth/slices escapes and keeps P1 vram_scope."""
    from src.runtime.sandbox_runner import SandboxRunner

    repo_root = tmp_path / "repo"
    eval_dir = repo_root / "eval_readonly" / "datasets"
    eval_dir.mkdir(parents=True)
    truth_file = eval_dir / "ci_mock_truth.jsonl"
    truth_file.write_text('{"sample_id":"s1"}\n', encoding="utf-8")
    inputs_file = eval_dir / "ci_mock_inputs.jsonl"
    inputs_file.write_text('{"sample_id":"s1"}\n', encoding="utf-8")
    worktree = repo_root / "workspace" / "island_0"
    worktree.mkdir(parents=True)

    cfg = _make_system_config(
        workspace_root=repo_root / "workspace",
        eval_manifest_path=repo_root / "eval_readonly" / "integrity_manifest.sha256",
    )

    class _PhaseTelemetryMonitor:
        def __init__(self) -> None:
            self.calls = 0

        def measure_subprocess(
            self,
            cmd: object,
            *,
            cwd: Path,
            env: object,
            timeout_sec: float,
            poll_interval_sec: float,
            sample_count: int,
            use_nvml: bool,
            log_path: Path | None = None,
        ) -> HardwareTelemetry:
            self.calls += 1
            if self.calls == 1:
                return HardwareTelemetry(
                    peak_vram_mb=2048.0,
                    vram_scope="process_nvml",
                    elapsed_sec=0.2,
                    effective_fps=10.0,
                    exit_code=0,
                    sample_count=sample_count,
                )
            return HardwareTelemetry(
                peak_vram_mb=512.0,
                vram_scope="device_fallback",
                elapsed_sec=0.1,
                effective_fps=25.0,
                exit_code=0,
                sample_count=sample_count,
            )

    runner = SandboxRunner(cfg, hardware_monitor=_PhaseTelemetryMonitor())
    with pytest.raises(ReadOnlyViolationError):
        runner.run_two_phase(
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=worktree,
            run_dir=tmp_path / "run_truth",
            inputs_path=truth_file,
            mock=True,
        )
    with pytest.raises(ReadOnlyViolationError):
        runner.run_two_phase(
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=worktree,
            run_dir=tmp_path / "run_slices",
            inputs_path=inputs_file,
            slices_path=truth_file,
            mock=True,
        )

    combined, _ = runner.run_two_phase(
        runner_module="tracks.track_a_llm.runner",
        workspace_worktree=worktree,
        run_dir=tmp_path / "run_scope",
        inputs_path=inputs_file,
        mock=True,
    )
    assert combined.peak_vram_mb == pytest.approx(2048.0)
    assert combined.vram_scope == "process_nvml"


def test_batch4_hardware_monitor_isolates_process_nvml_and_cleans_on_start_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEF-019: process_nvml peak ignores early device_fallback and cleans up on callback error."""
    import types

    from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env

    run_tmp = tmp_path / "tmp"
    env = build_sanitized_env(tmp_path, run_tmp, extra_env={"PATH": "/usr/bin"})
    interp_dir = str(Path(os.path.abspath(sys.executable)).parent)
    assert env["PATH"].split(os.pathsep)[0] == interp_dir

    # 1. Early device_fallback (4096 MB) must not pollute later process_nvml (256 MB)
    polls = {"n": 0}

    def _fake_compute(_handle: object) -> list[object]:
        polls["n"] += 1
        if polls["n"] == 1:
            return []
        return [types.SimpleNamespace(pid=last_pid["pid"], usedGpuMemory=256 * 1024 * 1024)]

    last_pid: dict[str, int] = {"pid": -1}

    def _capture_pid(proc: subprocess.Popen[bytes] | subprocess.Popen[str]) -> None:
        last_pid["pid"] = proc.pid

    fake_nvml = types.SimpleNamespace(
        nvmlInit=lambda: None,
        nvmlShutdown=lambda: None,
        nvmlDeviceGetCount=lambda: 1,
        nvmlDeviceGetHandleByIndex=lambda _i: "gpu0",
        nvmlDeviceGetComputeRunningProcesses=_fake_compute,
        nvmlDeviceGetGraphicsRunningProcesses=lambda _h: [],
        nvmlDeviceGetMemoryInfo=lambda _h: types.SimpleNamespace(used=4096 * 1024 * 1024),
    )
    monkeypatch.setattr(importlib, "import_module", lambda _name: fake_nvml)
    mon = HardwareMonitor(on_process_start=_capture_pid)
    tel = mon.measure_subprocess(
        [sys.executable, "-c", "import time; time.sleep(0.08)"],
        cwd=tmp_path,
        env=env,
        timeout_sec=5.0,
        poll_interval_sec=0.01,
        sample_count=2,
        use_nvml=True,
    )
    assert tel.vram_scope == "process_nvml"
    assert tel.peak_vram_mb == pytest.approx(256.0, abs=1.0)

    # 2. Exception in on_process_start must terminate spawned subprocess and call on_process_end
    spawned: list[subprocess.Popen[bytes] | subprocess.Popen[str]] = []
    ended = {"called": False}

    def _boom_start(proc: subprocess.Popen[bytes] | subprocess.Popen[str]) -> None:
        spawned.append(proc)
        raise RuntimeError("callback failure")

    def _on_end() -> None:
        ended["called"] = True

    mon_boom = HardwareMonitor(on_process_start=_boom_start, on_process_end=_on_end)
    with pytest.raises(RuntimeError, match="callback failure"):
        mon_boom.measure_subprocess(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=tmp_path,
            env=env,
            timeout_sec=5.0,
            poll_interval_sec=0.02,
            sample_count=1,
            use_nvml=False,
        )
    assert ended["called"] is True
    assert len(spawned) == 1
    assert spawned[0].poll() is not None


def test_batch4_ledger_user_version_ab_pruning_and_list_fsm_states(tmp_path: Path) -> None:
    """DEF-020 & DEF-046: Verify user_version=1, PENDING_AB_EVAL exp_id protection, and FSM list."""
    from src.runtime.ledger import SqliteLedger

    ws = tmp_path / "ws"
    db_path = ws / "ledger.sqlite"
    ledger = SqliteLedger(db_path)

    with sqlite3.connect(db_path) as conn:
        uv = conn.execute("PRAGMA user_version;").fetchone()[0]
    assert int(uv) == 1

    exp_ab = ledger.record_experiment(
        _make_report(
            primary_score=0.40,
            code_commit=_COMMIT_A,
            island_id="island-ab",
            ab_arm="cand",
            meta_revision_id=7,
        ),
        axis_id="local_prompt_harness",
    )
    ledger.record_experiment(
        _make_report(
            primary_score=0.95,
            code_commit=_COMMIT_B,
            island_id="island-ab",
            ab_arm="none",
        ),
        axis_id="local_prompt_harness",
    )
    pending_state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="PENDING_AB_EVAL",
        active_harness_commit=_HARNESS_A,
        pending_revision_id=7,
        ab_benchmark_id="ci_mock_a",
        base_harness_commit=_HARNESS_A,
        cand_harness_commit=_HARNESS_B,
        anchor_code_commit=_COMMIT_A,
        anchor_frontier=0.4,
    )
    ledger.upsert_fsm_state(pending_state)

    ab_dir = ws / "runs" / f"exp_{exp_ab}"
    ab_dir.mkdir(parents=True)
    ledger.prune_non_frontier_artifacts(ws, protected_paths=[])
    assert ab_dir.exists()

    states = ledger.list_fsm_states()
    assert states[TrackId.TRACK_A] == pending_state
