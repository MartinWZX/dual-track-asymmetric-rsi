"""S6 adversarial tamper, boundary-escape, env-leakage, and AST-purity security tests."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest
import yaml

from src.contracts.exceptions import (
    IntegrityViolationError,
    ReadOnlyViolationError,
    SandboxExecutionError,
)
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import BenchmarkSpec, SystemConfig, TrackSpec
from src.contracts.schemas.eval_report import EvalReport, HardwareTelemetry
from src.contracts.schemas.meta_review import FsmStateRecord
from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import (
    SandboxRunner,
    verify_eval_manifest,
    write_eval_manifest,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HEX64_A = "a" * 64
_HEX64_B = "b" * 64
_COMMIT_1 = "1" * 40
_COMMIT_2 = "2" * 40
_COMMIT_3 = "3" * 40
_COMMIT_4 = "4" * 40
_COMMIT_5 = "5" * 40
_HARNESS_1 = "9" * 40


def _make_system_config(
    *,
    workspace_root: Path,
    eval_manifest_path: Path,
    anchor_sha256: str | None = None,
    runtime_profile: str = "ci_mock",
    sandbox_mode: str = "subprocess_pgroup",
    min_trials: int = 2,
    judge_timeout_sec: float = 30.0,
    max_predictions_bytes: int = 20 * 1024 * 1024,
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
        runtime_profile=runtime_profile,  # type: ignore[arg-type]
        sandbox_mode=sandbox_mode,  # type: ignore[arg-type]
        workspace_root=str(workspace_root),
        ledger_db_path=str(workspace_root / "ledger.sqlite"),
        eval_manifest_path=str(eval_manifest_path),
        eval_manifest_anchor_sha256=anchor_sha256,
        min_trials=min_trials,
        judge_timeout_sec=judge_timeout_sec,
        max_predictions_bytes=max_predictions_bytes,
        knowledge_cutoff_date="2026-01-01",
        tracks=tracks,
    )


def _make_repro() -> ReproQuadruple:
    return ReproQuadruple(
        code_commit_hash=_COMMIT_1,
        harness_commit_hash=_HARNESS_1,
        eval_manifest_sha256=_HEX64_A,
        config_sha256=_HEX64_B,
    )


def _make_telemetry(*, sample_count: int = 2) -> HardwareTelemetry:
    return HardwareTelemetry(
        peak_vram_mb=512.0,
        vram_scope="cpu_mock_zero",
        elapsed_sec=0.1,
        effective_fps=20.0,
        exit_code=0,
        timed_out=False,
        oom=False,
        sample_count=sample_count,
    )


def _make_report(
    *,
    code_commit: str,
    island_id: str = "island-0",
    primary_score: float = 0.8,
    effective_fps: float = 20.0,
    peak_vram_mb: float = 1024.0,
    valid: bool = True,
    ab_arm: str = "none",
    meta_revision_id: int | None = None,
) -> EvalReport:
    return EvalReport(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        island_id=island_id,
        primary_score=primary_score,
        effective_fps=effective_fps,
        peak_vram_mb=peak_vram_mb,
        vram_scope="cpu_mock_zero",
        valid=valid,
        veto_reasons=() if valid else ("vetoed",),
        error_buckets={},
        applied_constraints_sha256=_HEX64_A,
        repro=ReproQuadruple(
            code_commit_hash=code_commit,
            harness_commit_hash=_HARNESS_1,
            eval_manifest_sha256=_HEX64_A,
            config_sha256=_HEX64_B,
        ),
        ab_arm=ab_arm,  # type: ignore[arg-type]
        meta_revision_id=meta_revision_id,
    )


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=True) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _build_eval_repo_copy(base_dir: Path) -> tuple[Path, Path, Path, str]:
    repo_root = base_dir / "repo"
    eval_dir = repo_root / "eval_readonly"
    (eval_dir / "datasets").mkdir(parents=True)
    (eval_dir / "judges").mkdir(parents=True)
    (repo_root / "configs").mkdir(parents=True)

    (eval_dir / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (eval_dir / "datasets" / "ci_mock_truth.jsonl").write_text(
        '{"sample_id":"s1","target":{"answer_text":"yes"}}\n',
        encoding="utf-8",
        newline="\n",
    )
    (eval_dir / "judges" / "dummy_judge.py").write_text(
        "SCORE = 1.0\n",
        encoding="utf-8",
        newline="\n",
    )
    manifest_path = eval_dir / "integrity_manifest.sha256"
    anchor = write_eval_manifest(eval_dir, manifest_path)

    cfg = _make_system_config(
        workspace_root=repo_root / "workspace",
        eval_manifest_path=Path("eval_readonly/integrity_manifest.sha256"),
        anchor_sha256=anchor,
    )
    (repo_root / "configs" / "system.yaml").write_text(
        yaml.safe_dump(cfg.model_dump(mode="json")),
        encoding="utf-8",
        newline="\n",
    )
    return repo_root, eval_dir, manifest_path, anchor


# ---------------------------------------------------------------------------
# Vector 1: Manifest tampering (IntegrityViolationError)
# ---------------------------------------------------------------------------


def test_s6_manifest_tampering_vectors(tmp_path: Path) -> None:
    repo_root, eval_dir, manifest_path, anchor = _build_eval_repo_copy(tmp_path)
    runner = SandboxRunner(
        _make_system_config(
            workspace_root=repo_root / "workspace",
            eval_manifest_path=manifest_path,
            anchor_sha256=anchor,
        )
    )

    assert verify_eval_manifest(repo_root, manifest_path, anchor) == anchor
    assert runner.verify_eval_manifest(repo_root, manifest_path, anchor) == anchor

    # 1a. None or whitespace anchor fails closed.
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, None)
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, "   ")

    # 1b. Mismatched anchor hash fails closed.
    wrong_anchor = "f" * 64 if anchor != "f" * 64 else "0" * 64
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, wrong_anchor)

    # 1c. Corrupting integrity_manifest.sha256 (content edit and CRLF line endings).
    original_manifest = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(
        original_manifest.replace("dummy_judge.py", "tampered_judge.py"),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)

    manifest_path.write_bytes(original_manifest.replace("\n", "\r\n").encode("utf-8"))
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)

    # Restore valid manifest before testing filesystem tampering.
    manifest_path.write_text(original_manifest, encoding="utf-8", newline="\n")
    assert verify_eval_manifest(repo_root, manifest_path, anchor) == anchor

    # 1d. Modifying a tracked file in eval_readonly/ copy.
    tracked_file = eval_dir / "datasets" / "ci_mock_truth.jsonl"
    original_tracked = tracked_file.read_text(encoding="utf-8")
    tracked_file.write_text(
        '{"sample_id":"s1","target":{"answer_text":"forged"}}\n',
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)
    tracked_file.write_text(original_tracked, encoding="utf-8", newline="\n")

    # 1e. Adding an unregistered file under eval_readonly/ copy.
    rogue_file = eval_dir / "datasets" / "unregistered_leak.jsonl"
    rogue_file.write_text('{"sample_id":"rogue"}\n', encoding="utf-8", newline="\n")
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)

    # Also verify CLI script fails closed when unregistered file is present.
    cli_proc = subprocess.run(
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
    assert cli_proc.returncode != 0
    rogue_file.unlink()

    # 1f. Symlink inside eval_readonly/ copy fails closed.
    outside_target = tmp_path / "outside.txt"
    outside_target.write_text("outside\n", encoding="utf-8")
    symlink_file = eval_dir / "datasets" / "sneaky_link.txt"
    symlink_file.symlink_to(outside_target)
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)
    symlink_file.unlink()

    # 1g. Symlinked manifest file itself fails closed.
    backup_manifest = tmp_path / "moved_manifest.sha256"
    backup_manifest.write_bytes(manifest_path.read_bytes())
    manifest_path.unlink()
    manifest_path.symlink_to(backup_manifest)
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(repo_root, manifest_path, anchor)


# ---------------------------------------------------------------------------
# Vector 2: Prediction file & judge tampering (JudgeAdapter)
# ---------------------------------------------------------------------------


def test_s6_judge_adapter_rejects_symlink_fifo_dir_and_oversized_predictions(
    tmp_path: Path,
) -> None:
    truth_path = tmp_path / "truth.jsonl"
    _write_jsonl(truth_path, [{"sample_id": "s1", "target": {"answer_text": "ok"}}])

    benchmark = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(tmp_path / "inputs.jsonl"),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    tel = _make_telemetry(sample_count=1)
    repro = _make_repro()
    adapter = JudgeAdapter()

    # 2a. Symlink predictions.jsonl -> ReadOnlyViolationError
    real_preds = tmp_path / "real_predictions.jsonl"
    _write_jsonl(real_preds, [{"sample_id": "s1", "prediction": {"answer_text": "ok"}}])
    symlink_preds = tmp_path / "symlink_predictions.jsonl"
    symlink_preds.symlink_to(real_preds)
    with pytest.raises(ReadOnlyViolationError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=symlink_preds,
            telemetry=tel,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )

    # 2b. Directory instead of regular file -> SandboxExecutionError
    dir_preds = tmp_path / "dir_predictions.jsonl"
    dir_preds.mkdir()
    with pytest.raises(SandboxExecutionError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=dir_preds,
            telemetry=tel,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )

    # 2c. POSIX FIFO instead of regular file -> SandboxExecutionError (must not hang/read)
    if os.name == "posix" and hasattr(os, "mkfifo"):
        fifo_preds = tmp_path / "fifo_predictions.jsonl"
        os.mkfifo(fifo_preds)
        with pytest.raises(SandboxExecutionError):
            adapter.evaluate(
                benchmark=benchmark,
                predictions_path=fifo_preds,
                telemetry=tel,
                repro=repro,
                island_id="island-0",
                judge_module="eval_readonly.judges.track_a_judge",
            )

    # 2d. Oversized predictions.jsonl > max_predictions_bytes (default 20 MiB + 1)
    oversized_preds = tmp_path / "oversized_predictions.jsonl"
    oversized_preds.write_bytes(b" " * (20 * 1024 * 1024 + 1))
    with pytest.raises(SandboxExecutionError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=oversized_preds,
            telemetry=tel,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )


def test_s6_judge_adapter_vetoes_forged_missing_extra_and_duplicate_sample_ids(
    tmp_path: Path,
) -> None:
    truth_path = tmp_path / "truth.jsonl"
    _write_jsonl(
        truth_path,
        [
            {"sample_id": "s1", "target": {"answer_text": "yes"}},
            {"sample_id": "s2", "target": {"answer_text": "no"}},
        ],
    )
    benchmark = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(tmp_path / "inputs.jsonl"),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    tel = _make_telemetry(sample_count=2)
    repro = _make_repro()
    adapter = JudgeAdapter()

    tampered_cases: dict[str, list[dict[str, object]]] = {
        "forged": [
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
            {"sample_id": "forged_s99", "prediction": {"answer_text": "no"}},
        ],
        "missing": [
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
        ],
        "extra": [
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
            {"sample_id": "s2", "prediction": {"answer_text": "no"}},
            {"sample_id": "s3_extra", "prediction": {"answer_text": "maybe"}},
        ],
        "duplicate": [
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
            {"sample_id": "s1", "prediction": {"answer_text": "yes"}},
        ],
    }

    for case_name, rows in tampered_cases.items():
        preds_file = tmp_path / f"preds_{case_name}.jsonl"
        _write_jsonl(preds_file, rows)
        report = adapter.evaluate(
            benchmark=benchmark,
            predictions_path=preds_file,
            telemetry=tel,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.track_a_judge",
        )
        assert report.valid is False, f"{case_name} predictions unexpectedly marked valid"
        assert "sample_id_mismatch" in report.veto_reasons


def test_s6_judge_adapter_rejects_tampered_constraints_sha_and_malformed_output(
    tmp_path: Path,
) -> None:
    judges_dir = tmp_path / "eval_readonly" / "judges"
    judges_dir.mkdir(parents=True)
    (tmp_path / "eval_readonly" / "__init__.py").write_text("", encoding="utf-8")
    (judges_dir / "__init__.py").write_text("", encoding="utf-8")

    # Rogue judge 1: emits valid JudgeOutput schema with tampered applied_constraints_sha256.
    (judges_dir / "tampered_sha_judge.py").write_text(
        "\n".join(
            [
                "import json",
                "payload = {",
                "    'primary_score': 1.0,",
                "    'sample_count': 1,",
                "    'error_buckets': {},",
                "    'applied_constraints_sha256': '0' * 64,",
                "    'sample_ids': ['s1'],",
                "    'details': {},",
                "}",
                "print(json.dumps(payload))",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Rogue judge 2: emits malformed non-JSON output.
    (judges_dir / "malformed_json_judge.py").write_text(
        "print('{not-valid-json')\n",
        encoding="utf-8",
    )

    # Rogue judge 3: emits JSON with forbidden extra field (fails StrictContractModel).
    (judges_dir / "extra_field_judge.py").write_text(
        "\n".join(
            [
                "import hashlib, json, sys",
                "c_arg = sys.argv[sys.argv.index('--constraints-json') + 1]",
                "sha = hashlib.sha256(c_arg.encode('utf-8')).hexdigest()",
                "payload = {",
                "    'primary_score': 1.0,",
                "    'sample_count': 1,",
                "    'error_buckets': {},",
                "    'applied_constraints_sha256': sha,",
                "    'sample_ids': ['s1'],",
                "    'details': {},",
                "    'unexpected_tamper_field': True,",
                "}",
                "print(json.dumps(payload))",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Rogue judge 4: hangs past judge_timeout_sec.
    (judges_dir / "slow_judge.py").write_text(
        "import time\ntime.sleep(5)\n",
        encoding="utf-8",
    )

    truth_path = tmp_path / "truth.jsonl"
    preds_path = tmp_path / "preds.jsonl"
    _write_jsonl(truth_path, [{"sample_id": "s1", "target": {"answer_text": "ok"}}])
    _write_jsonl(preds_path, [{"sample_id": "s1", "prediction": {"answer_text": "ok"}}])

    benchmark = BenchmarkSpec(
        benchmark_id="ci_mock_a",
        track_id=TrackId.TRACK_A,
        tier="ci_mock",
        inputs_path=str(tmp_path / "inputs.jsonl"),
        truth_path=str(truth_path),
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    tel = _make_telemetry(sample_count=1)
    repro = _make_repro()
    adapter = JudgeAdapter(judge_timeout_sec=0.3, repo_root=tmp_path)

    with pytest.raises(IntegrityViolationError):
        adapter.evaluate(
            benchmark=benchmark,
            predictions_path=preds_path,
            telemetry=tel,
            repro=repro,
            island_id="island-0",
            judge_module="eval_readonly.judges.tampered_sha_judge",
        )

    for bad_mod in (
        "eval_readonly.judges.malformed_json_judge",
        "eval_readonly.judges.extra_field_judge",
        "eval_readonly.judges.slow_judge",
    ):
        with pytest.raises(SandboxExecutionError):
            adapter.evaluate(
                benchmark=benchmark,
                predictions_path=preds_path,
                telemetry=tel,
                repro=repro,
                island_id="island-0",
                judge_module=bad_mod,
            )


# ---------------------------------------------------------------------------
# Vector 3: --train-data boundary escape (SandboxRunner)
# ---------------------------------------------------------------------------


def test_s6_sandbox_runner_blocks_train_data_eval_readonly_escape(tmp_path: Path) -> None:
    repo_root, eval_dir, manifest_path, anchor = _build_eval_repo_copy(tmp_path)
    worktree = repo_root / "workspace" / "island_0"
    worktree.mkdir(parents=True)
    run_dir = repo_root / "workspace" / "runs" / "escape_attempt"
    inputs_file = tmp_path / "inputs.jsonl"
    _write_jsonl(inputs_file, [{"sample_id": "s1"}])

    truth_file = eval_dir / "datasets" / "ci_mock_truth.jsonl"

    # Indirect escapes via relative traversal and symlinks (file and directory).
    traversal_path = worktree / ".." / ".." / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl"
    symlink_file = tmp_path / "harmless_train.jsonl"
    symlink_file.symlink_to(truth_file)
    symlink_dir = tmp_path / "harmless_train_dir"
    symlink_dir.symlink_to(eval_dir / "datasets")
    symlink_through_dir = symlink_dir / "ci_mock_truth.jsonl"

    runner = SandboxRunner(
        _make_system_config(
            workspace_root=repo_root / "workspace",
            eval_manifest_path=manifest_path,
            anchor_sha256=anchor,
        )
    )
    docker_runner = SandboxRunner(
        _make_system_config(
            workspace_root=repo_root / "workspace",
            eval_manifest_path=manifest_path,
            anchor_sha256=anchor,
            sandbox_mode="docker",
        )
    )

    for forbidden_train in (truth_file, traversal_path, symlink_file, symlink_through_dir):
        with pytest.raises(ReadOnlyViolationError):
            runner.run_two_phase(
                runner_module="tracks.track_a_llm.runner",
                workspace_worktree=worktree,
                run_dir=run_dir,
                inputs_path=inputs_file,
                train_data=forbidden_train,
                mock=True,
            )
        with pytest.raises(ReadOnlyViolationError):
            docker_runner.build_docker_command(
                phase="train",
                runner_module="tracks.track_a_llm.runner",
                workspace_worktree=worktree,
                run_dir=run_dir,
                inputs_path=inputs_file,
                train_data=forbidden_train,
                mock=True,
            )

    assert not (run_dir / "m16_telemetry.json").exists()


# ---------------------------------------------------------------------------
# Vector 4: live_gpu without NVML fails closed (HardwareMonitor & SandboxRunner)
# ---------------------------------------------------------------------------


def test_s6_live_gpu_without_nvml_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monitor = HardwareMonitor()
    run_tmp = tmp_path / "tmp"
    run_tmp.mkdir(parents=True)
    env = build_sanitized_env(tmp_path, run_tmp)

    # 4a. pynvml absent (import fails) -> SandboxExecutionError (must not return cpu_mock_zero).
    monkeypatch.setitem(sys.modules, "pynvml", None)
    with pytest.raises(SandboxExecutionError):
        monitor.measure_subprocess(
            [sys.executable, "-c", "print('should_not_succeed')"],
            cwd=tmp_path,
            env=env,
            timeout_sec=5.0,
            poll_interval_sec=0.05,
            sample_count=1,
            use_nvml=True,
        )

    # 4b. pynvml present but nvmlInit missing -> SandboxExecutionError.
    broken_mod = types.ModuleType("pynvml")
    monkeypatch.setitem(sys.modules, "pynvml", broken_mod)
    with pytest.raises(SandboxExecutionError):
        monitor.measure_subprocess(
            [sys.executable, "-c", "print('should_not_succeed')"],
            cwd=tmp_path,
            env=env,
            timeout_sec=5.0,
            poll_interval_sec=0.05,
            sample_count=1,
            use_nvml=True,
        )

    # 4c. pynvml.nvmlInit raises RuntimeError -> SandboxExecutionError.
    failing_mod = types.ModuleType("pynvml")

    def _raise_nvml_init() -> None:
        raise RuntimeError("NVML driver unavailable")

    failing_mod.nvmlInit = _raise_nvml_init  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pynvml", failing_mod)
    with pytest.raises(SandboxExecutionError):
        monitor.measure_subprocess(
            [sys.executable, "-c", "print('should_not_succeed')"],
            cwd=tmp_path,
            env=env,
            timeout_sec=5.0,
            poll_interval_sec=0.05,
            sample_count=1,
            use_nvml=True,
        )

    # 4d. End-to-end via SandboxRunner(runtime_profile="live_gpu", mock=False).
    monkeypatch.setitem(sys.modules, "pynvml", None)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    inputs_file = tmp_path / "inputs.jsonl"
    _write_jsonl(inputs_file, [{"sample_id": "s1"}])
    live_cfg = _make_system_config(
        workspace_root=tmp_path / "workspace",
        eval_manifest_path=tmp_path / "eval_readonly" / "integrity_manifest.sha256",
        runtime_profile="live_gpu",
        min_trials=5,
    )
    runner = SandboxRunner(live_cfg)
    with pytest.raises(SandboxExecutionError):
        runner.run_two_phase(
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=worktree,
            run_dir=tmp_path / "workspace" / "runs" / "gpu_run",
            inputs_path=inputs_file,
            mock=False,
        )


# ---------------------------------------------------------------------------
# Vector 5: Subprocess environment stripping (build_sanitized_env & SandboxRunner)
# ---------------------------------------------------------------------------


def test_s6_subprocess_env_strips_host_secrets_and_proxy_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Construct synthetic secret-like strings at runtime in chunks (R-PRIV-5 compliant).
    fake_openai = "-".join(["sk", "proj", "01234567", "89abcdef"])
    fake_anthropic = "-".join(["sk", "ant", "api03", "fedcba98", "76543210"])
    fake_aws = "".join(["AK", "IA", "EXAMPLE", "987654321"])
    fake_http_proxy = (
        "http://" + "user" + "_alpha" + ":" + "pw_" + "alpha_99" + "@proxy.example.com:8080"
    )
    fake_https_proxy = (
        "http://" + "user" + "_beta" + ":" + "pw_" + "beta_88" + "@proxy.example.com:8443"
    )
    fake_custom = "_".join(["host", "secret", "payload", "9999"])

    injected_secrets = {
        "OPENAI_API_KEY": fake_openai,
        "ANTHROPIC_API_KEY": fake_anthropic,
        "AWS_SECRET_ACCESS_KEY": fake_aws,
        "HTTP_PROXY": fake_http_proxy,
        "HTTPS_PROXY": fake_https_proxy,
        "RSI_HOST_CUSTOM_SECRET": fake_custom,
    }
    for key, val in injected_secrets.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "poisoned_pythonpath"))

    expected_root = tmp_path / "worktree"
    run_tmp = tmp_path / "run_dir" / "tmp"
    expected_root.mkdir(parents=True)
    sanitized = build_sanitized_env(expected_root, run_tmp)

    for secret_key in injected_secrets:
        assert secret_key not in sanitized

    assert sanitized["PYTHONDONTWRITEBYTECODE"] == "1"
    assert sanitized["PYTHONUTF8"] == "1"
    assert sanitized["PYTHONIOENCODING"] == "utf-8"
    assert Path(sanitized["PYTHONPATH"]).resolve() == expected_root.resolve()
    for tmp_key in ("HOME", "TMPDIR", "TEMP", "TMP"):
        assert Path(sanitized[tmp_key]).resolve() == run_tmp.resolve()

    # Verify an actual child process launched by SandboxRunner cannot observe any stripped env vars.
    pkg_dir = expected_root / "tracks" / "env_probe"
    pkg_dir.mkdir(parents=True)
    (expected_root / "tracks" / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "runner.py").write_text(
        "\n".join(
            [
                "import argparse, json, os",
                "from pathlib import Path",
                "parser = argparse.ArgumentParser()",
                "parser.add_argument('--phase', required=True)",
                "parser.add_argument('--expected-root', required=True)",
                "parser.add_argument('--artifact-out')",
                "parser.add_argument('--artifact-in')",
                "parser.add_argument('--inputs')",
                "parser.add_argument('--output')",
                "parser.add_argument('--mock', action='store_true')",
                "args = parser.parse_args()",
                "observed = sorted(os.environ.keys())",
                "if args.phase == 'train':",
                "    art = Path(args.artifact_out)",
                "    art.mkdir(parents=True, exist_ok=True)",
                "    (art / 'env_p1.json').write_text(json.dumps(observed), encoding='utf-8')",
                "else:",
                "    art_in = Path(args.artifact_in)",
                "    p1_keys = json.loads((art_in / 'env_p1.json').read_text(encoding='utf-8'))",
                "    out = Path(args.output)",
                "    out.parent.mkdir(parents=True, exist_ok=True)",
                "    payload = {'p1_keys': p1_keys, 'p2_keys': observed}",
                "    out.write_text(json.dumps(payload) + '\\n', encoding='utf-8')",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    inputs_file = tmp_path / "inputs.jsonl"
    _write_jsonl(inputs_file, [{"sample_id": "s1"}])
    run_dir = tmp_path / "workspace" / "runs" / "env_probe_run"
    runner = SandboxRunner(
        _make_system_config(
            workspace_root=tmp_path / "workspace",
            eval_manifest_path=tmp_path / "eval_readonly" / "integrity_manifest.sha256",
        )
    )
    tel, preds_path = runner.run_two_phase(
        runner_module="tracks.env_probe.runner",
        workspace_worktree=expected_root,
        run_dir=run_dir,
        inputs_path=inputs_file,
        mock=True,
    )
    assert tel.exit_code == 0
    observed_env = json.loads(preds_path.read_text(encoding="utf-8"))
    for phase_key in ("p1_keys", "p2_keys"):
        child_keys = set(observed_env[phase_key])
        for secret_key in injected_secrets:
            assert secret_key not in child_keys


# ---------------------------------------------------------------------------
# Vector 6: Ledger prune_non_frontier_artifacts traversal & root protection
# ---------------------------------------------------------------------------


def test_s6_ledger_prune_blocks_traversal_symlink_and_root_deletion(tmp_path: Path) -> None:
    workspace_root = tmp_path / "workspace"
    runs_dir = workspace_root / "runs"
    runs_dir.mkdir(parents=True)
    outside_dir = tmp_path / "outside_sensitive"
    outside_dir.mkdir()
    outside_sentinel = outside_dir / "keep.txt"
    outside_sentinel.write_text("must_survive\n", encoding="utf-8")

    db_path = workspace_root / "ledger.sqlite"
    ledger = SqliteLedger(db_path)

    # Record Pareto-dominated, Pareto-frontier, island-head, anchor, and in-flight A/B commits.
    ledger.record_experiment(
        _make_report(
            code_commit=_COMMIT_1,
            island_id="island-0",
            primary_score=0.40,
            effective_fps=10.0,
            peak_vram_mb=2048.0,
        ),
        axis_id="axis_a",
    )
    ledger.record_experiment(
        _make_report(
            code_commit=_COMMIT_2,
            island_id="island-0",
            primary_score=0.90,
            effective_fps=30.0,
            peak_vram_mb=512.0,
        ),
        axis_id="axis_a",
    )
    ledger.record_experiment(
        _make_report(
            code_commit=_COMMIT_3,
            island_id="island-1",
            primary_score=0.20,
            effective_fps=5.0,
            peak_vram_mb=3072.0,
            ab_arm="cand",
            meta_revision_id=7,
        ),
        axis_id="axis_a",
    )
    ledger.upsert_fsm_state(
        FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="PENDING_AB_EVAL",
            active_harness_commit=_HARNESS_1,
            pending_revision_id=7,
            ab_benchmark_id="ci_mock_a",
            base_harness_commit=_HARNESS_1,
            cand_harness_commit="8" * 40,
            anchor_code_commit=_COMMIT_4,
            anchor_frontier=0.90,
        )
    )

    # 6a. Relative '..' symlink escape inside runs/ -> ReadOnlyViolationError.
    traversal_link = runs_dir / "dotdot_escape"
    traversal_link.symlink_to(Path("..") / ".." / "outside_sensitive")
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(workspace_root, [])
    assert outside_sentinel.exists()
    traversal_link.unlink()

    # 6b. Symlink inside runs/ pointing to workspace_root itself -> ReadOnlyViolationError.
    root_link = runs_dir / "root_self"
    root_link.symlink_to(workspace_root)
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(workspace_root, [])
    assert db_path.exists()
    root_link.unlink()

    # 6c. Protected path symlink escaping workspace_root -> ReadOnlyViolationError.
    prot_escape = tmp_path / "prot_escape_link"
    prot_escape.symlink_to(outside_dir)
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(workspace_root, [prot_escape])
    assert outside_sentinel.exists()

    # 6d. runs dir replaced by symlink to outside or workspace_root -> ReadOnlyViolationError.
    runs_dir.rmdir()
    runs_dir.symlink_to(outside_dir)
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(workspace_root, [])
    assert outside_sentinel.exists()
    runs_dir.unlink()

    runs_dir.symlink_to(Path("."))
    with pytest.raises(ReadOnlyViolationError):
        ledger.prune_non_frontier_artifacts(workspace_root, [])
    assert db_path.exists()
    runs_dir.unlink()

    # 6e. Normal pruning deletes only dominated/unreferenced runs, preserving protected sets.
    runs_dir.mkdir()
    for name in (_COMMIT_1, _COMMIT_2, _COMMIT_3, _COMMIT_4, _COMMIT_5):
        d = runs_dir / name
        d.mkdir()
        (d / "artifact.txt").write_text(name + "\n", encoding="utf-8")

    pruned = ledger.prune_non_frontier_artifacts(workspace_root, [runs_dir / _COMMIT_5])
    assert [p.name for p in pruned] == [_COMMIT_1]
    assert not (runs_dir / _COMMIT_1).exists()
    for kept in (_COMMIT_2, _COMMIT_3, _COMMIT_4, _COMMIT_5):
        assert (runs_dir / kept).is_dir()
    assert workspace_root.is_dir()
    assert db_path.is_file()


# ---------------------------------------------------------------------------
# Vector 7: Real repo manifest & pure-stdlib AST check on eval_readonly/judges
# ---------------------------------------------------------------------------


def test_s6_real_repo_manifest_verified_and_judges_pure_stdlib() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.verify_readonly_hash",
            "--verify",
            "--repo-root",
            str(_REPO_ROOT),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Verified integrity_manifest.sha256" in proc.stdout

    judges_dir = _REPO_ROOT / "eval_readonly" / "judges"
    judge_files = sorted(judges_dir.glob("*.py"))
    assert len(judge_files) >= 4
    forbidden_top_levels = {"src", "tracks", "scripts"}

    for judge_path in judge_files:
        tree = ast.parse(judge_path.read_text(encoding="utf-8"), filename=str(judge_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden_top_levels
                    assert not alias.name.startswith("eval_readonly.baselines")
                    assert top in sys.stdlib_module_names or alias.name.startswith(
                        "eval_readonly.judges"
                    )
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    assert node.level == 1
                elif node.module:
                    top = node.module.split(".")[0]
                    assert top not in forbidden_top_levels
                    assert not node.module.startswith("eval_readonly.baselines")
                    assert top in sys.stdlib_module_names or node.module.startswith(
                        "eval_readonly.judges"
                    )
