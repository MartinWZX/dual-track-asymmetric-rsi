"""PS1 blind contract tests for Docker sandbox, HardwareMonitor, runners, and CLI/M1/M9 edges."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from src import cli as cli_mod
from src.contracts.exceptions import (
    CloudEgressPrivacyError,
    IntegrityViolationError,
    PatchValidationError,
    ReadOnlyViolationError,
    RsiBaseError,
    SandboxExecutionError,
)
from src.contracts.redactor import (
    REDACTED_PLACEHOLDER,
    contains_sensitive_data,
    redact_exception_message,
    redact_mapping,
    redact_text,
    redact_url,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import (
    BenchmarkSpec,
    ExtrapolationBenchConfig,
    PricingConfig,
    SystemConfig,
    TrackSpec,
    load_pricing_config,
    load_system_config,
)
from src.contracts.schemas.eval_report import HardwareTelemetry
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import FailureSliceSummary, FileEditProposal
from src.orchestrator.patch_engine import PatchEngine
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.planner import CloudPlanner
from src.runtime.hardware_monitor import (
    HardwareMonitor,
    _init_nvml,
    _sample_nvml_vram_mb,
    build_sanitized_env,
    terminate_process_tree,
)
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import (
    SandboxRunner,
    compute_eval_manifest,
    verify_eval_manifest,
    write_eval_manifest,
)
from tracks.track_a_llm import runner as track_a_runner
from tracks.track_a_llm.data_flywheel import (
    build_flywheel_recipe,
    compute_flywheel_gain,
    compute_sample_weights,
)
from tracks.track_a_llm.infra_config import InfraRecipe, compute_infra_efficiency
from tracks.track_a_llm.local_harness import (
    HarnessConfig,
    compute_harness_score,
    extract_structured_answer,
    prune_visual_tokens,
    should_retry_answer,
)
from tracks.track_a_llm.proxy_arch import (
    ProxyArchConfig,
    ProxyAttentionMixer,
    compute_proxy_capacity_factor,
)
from tracks.track_a_llm.train_lora import LoraTrainRecipe, run_lora_training_loop
from tracks.track_b_vision import runner as track_b_runner
from tracks.track_b_vision.data_augment import (
    augment_sample_features,
    build_augment_recipe,
    compute_augment_gain,
)
from tracks.track_b_vision.export_and_kernel import (
    KernelRecipe,
    apply_soft_nms,
    decode_and_calibrate_boxes,
)
from tracks.track_b_vision.loss_and_optim import (
    LossAndOptimConfig,
    compute_focal_box_loss,
    compute_optim_alignment,
    cosine_lr_schedule,
)
from tracks.track_b_vision.model_blocks import (
    DepthwiseMixBlock,
    VisionBlockConfig,
    compute_block_capacity_factor,
)
from tracks.track_b_vision.train_vision import TrainRecipe, run_vision_training_loop

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_system_config(root: Path, *, sandbox_mode: str = "subprocess_pgroup") -> SystemConfig:
    base = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    mode = "docker" if sandbox_mode == "docker" else "subprocess_pgroup"
    return base.model_copy(
        update={
            "sandbox_mode": mode,
            "workspace_root": str(root / "workspace"),
            "ledger_db_path": str(root / "workspace" / "ledger.sqlite"),
            "eval_manifest_path": str(root / "eval_readonly" / "integrity_manifest.sha256"),
            "tracks": {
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
            },
        }
    )


def _setup_minimal_eval(root: Path) -> Path:
    eval_dir = root / "eval_readonly"
    (eval_dir / "baselines").mkdir(parents=True, exist_ok=True)
    (eval_dir / "datasets").mkdir(parents=True, exist_ok=True)
    (eval_dir / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (eval_dir / "baselines" / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (eval_dir / "baselines" / "vision_baseline_runner.py").write_text(
        "print('baseline')\n", encoding="utf-8", newline="\n"
    )
    inputs_path = eval_dir / "datasets" / "ci_mock_inputs.jsonl"
    inputs_path.write_text('{"sample_id": "s1", "payload": {}}\n', encoding="utf-8", newline="\n")
    (eval_dir / "datasets" / "ci_mock_truth.jsonl").write_text(
        '{"sample_id": "s1", "target": {"label": "car"}}\n', encoding="utf-8", newline="\n"
    )
    return inputs_path


# ---------------------------------------------------------------------------
# Docker Sandbox & Manifest Verification Edge Coverage (M16)
# ---------------------------------------------------------------------------


def test_docker_command_dir_and_file_mounts_and_phase2_staging(tmp_path: Path) -> None:
    inputs_path = _setup_minimal_eval(tmp_path)
    cfg = _make_system_config(tmp_path, sandbox_mode="docker")
    runner = SandboxRunner(cfg)

    worktree = tmp_path / "worktree"
    worktree.mkdir()
    run_dir = tmp_path / "run_docker"
    train_dir = tmp_path / "train_dir"
    train_dir.mkdir()
    slices_dir = tmp_path / "slices_dir"
    slices_dir.mkdir()

    # Phase 1 with directory train_data and directory slices_path
    cmd_dirs = runner.build_docker_command(
        phase="train",
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_path,
        train_data=train_dir,
        slices_path=slices_dir,
        mock=True,
    )
    assert "--read-only" in cmd_dirs
    assert "--network=none" in cmd_dirs
    assert f"{train_dir.resolve()}:/train_data:ro" in cmd_dirs
    assert f"{slices_dir.resolve()}:/slices:ro" in cmd_dirs
    assert "--train-data" in cmd_dirs and "/train_data" in cmd_dirs
    assert "--slices" in cmd_dirs and "/slices" in cmd_dirs

    # Phase 1 with file train_data and file slices_path
    train_file = tmp_path / "train.jsonl"
    train_file.write_text("{}\n", encoding="utf-8")
    slices_file = tmp_path / "slices.json"
    slices_file.write_text('{"error_buckets": {"blur": 2}}\n', encoding="utf-8")
    cmd_files = runner.build_docker_command(
        phase="train",
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_path,
        train_data=train_file,
        slices_path=slices_file,
        mock=False,
    )
    assert f"{train_file.parent.resolve()}:/train_data:ro" in cmd_files
    assert f"/train_data/{train_file.name}" in cmd_files
    assert f"{slices_file.parent.resolve()}:/slices:ro" in cmd_files
    assert f"/slices/{slices_file.name}" in cmd_files

    # Phase 2 cleans pre-existing stale files/dirs in phase2_inputs and stages only inputs_path
    p2_stage = run_dir / "phase2_inputs"
    p2_stage.mkdir(parents=True, exist_ok=True)
    (p2_stage / "stale_file.txt").write_text("stale", encoding="utf-8")
    (p2_stage / "stale_dir").mkdir()
    (p2_stage / "stale_dir" / "nested.txt").write_text("x", encoding="utf-8")
    cmd_infer = runner.build_docker_command(
        phase="infer",
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=worktree,
        run_dir=run_dir,
        inputs_path=inputs_path,
        mock=True,
    )
    assert f"{p2_stage.resolve()}:/inputs:ro" in cmd_infer
    assert (p2_stage / inputs_path.name).is_file()
    assert not (p2_stage / "stale_file.txt").exists()
    assert not (p2_stage / "stale_dir").exists()
    assert not (p2_stage / "ci_mock_truth.jsonl").exists()


def test_docker_phase2_symlink_and_truth_rejections(tmp_path: Path) -> None:
    inputs_path = _setup_minimal_eval(tmp_path)
    cfg = _make_system_config(tmp_path, sandbox_mode="docker")
    runner = SandboxRunner(cfg)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    run_dir = tmp_path / "run_bad"
    run_dir.mkdir()

    # Symlink phase2_inputs must fail closed
    outside = tmp_path / "outside"
    outside.mkdir()
    (run_dir / "phase2_inputs").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ReadOnlyViolationError):
        runner.build_docker_command(
            phase="infer",
            runner_module="tracks.track_b_vision.runner",
            workspace_worktree=worktree,
            run_dir=run_dir,
            inputs_path=inputs_path,
        )

    # _truth path in infer inputs_path must fail closed
    truth_path = tmp_path / "eval_readonly" / "datasets" / "ci_mock_truth.jsonl"
    with pytest.raises(ReadOnlyViolationError):
        runner.build_docker_command(
            phase="infer",
            runner_module="tracks.track_b_vision.runner",
            workspace_worktree=worktree,
            run_dir=tmp_path / "run_truth",
            inputs_path=truth_path,
        )


def test_sandbox_run_two_phase_docker_mode_with_recording_monitor(tmp_path: Path) -> None:
    inputs_path = _setup_minimal_eval(tmp_path)
    cfg = _make_system_config(tmp_path, sandbox_mode="docker")

    class _RecordingMonitor:
        def __init__(self, fail_phase1: bool = False) -> None:
            self.cmds: list[list[str]] = []
            self._fail_phase1 = fail_phase1

        def measure_subprocess(
            self,
            cmd: Any,
            *,
            cwd: Path,
            env: Any,
            timeout_sec: float,
            poll_interval_sec: float,
            sample_count: int,
            use_nvml: bool,
        ) -> HardwareTelemetry:
            self.cmds.append(list(cmd))
            assert cwd.is_dir()
            assert env["PYTHONUTF8"] == "1"
            assert timeout_sec > 0.0 and poll_interval_sec > 0.0
            assert use_nvml is False
            if self._fail_phase1 and len(self.cmds) == 1:
                return HardwareTelemetry(
                    peak_vram_mb=0.0,
                    vram_scope="cpu_mock_zero",
                    elapsed_sec=0.05,
                    effective_fps=0.0,
                    exit_code=2,
                    timed_out=False,
                    oom=False,
                    sample_count=sample_count,
                )
            return HardwareTelemetry(
                peak_vram_mb=0.0,
                vram_scope="cpu_mock_zero",
                elapsed_sec=0.05,
                effective_fps=20.0,
                exit_code=0,
                timed_out=False,
                oom=False,
                sample_count=sample_count,
            )

    worktree = tmp_path / "worktree"
    worktree.mkdir()

    # Success path executes both docker Phase 1 and Phase 2 commands
    mon_ok = _RecordingMonitor(fail_phase1=False)
    runner_ok = SandboxRunner(cfg, hardware_monitor=mon_ok)
    tel_ok, preds_ok = runner_ok.run_two_phase(
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=worktree,
        run_dir=tmp_path / "docker_exec_ok",
        inputs_path=inputs_path,
        mock=True,
    )
    assert len(mon_ok.cmds) == 2
    assert mon_ok.cmds[0][0] == "docker" and "--phase" in mon_ok.cmds[0]
    assert "train" in mon_ok.cmds[0] and "infer" in mon_ok.cmds[1]
    assert tel_ok.exit_code == 0
    assert (tmp_path / "docker_exec_ok" / "m16_telemetry.json").is_file()
    assert preds_ok.name == "predictions.jsonl"

    # Phase 1 failure stops before Phase 2
    mon_fail = _RecordingMonitor(fail_phase1=True)
    runner_fail = SandboxRunner(cfg, hardware_monitor=mon_fail)
    tel_fail, _ = runner_fail.run_two_phase(
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=worktree,
        run_dir=tmp_path / "docker_exec_fail",
        inputs_path=inputs_path,
        mock=True,
    )
    assert len(mon_fail.cmds) == 1
    assert tel_fail.exit_code == 2
    assert (tmp_path / "docker_exec_fail" / "m16_telemetry.json").is_file()


def test_manifest_verification_edge_errors(tmp_path: Path) -> None:
    with pytest.raises(IntegrityViolationError):
        compute_eval_manifest(tmp_path / "missing_eval")

    eval_dir = tmp_path / "eval_readonly"
    eval_dir.mkdir()
    assert compute_eval_manifest(eval_dir) == ""

    # Symlink file and symlink dir inside eval_readonly are rejected
    target_file = tmp_path / "external.txt"
    target_file.write_text("hi", encoding="utf-8")
    link_file = eval_dir / "link.txt"
    link_file.symlink_to(target_file)
    with pytest.raises(IntegrityViolationError):
        compute_eval_manifest(eval_dir)
    link_file.unlink()

    ext_dir = tmp_path / "ext_dir"
    ext_dir.mkdir()
    link_dir = eval_dir / "link_dir"
    link_dir.symlink_to(ext_dir, target_is_directory=True)
    with pytest.raises(IntegrityViolationError):
        compute_eval_manifest(eval_dir)
    link_dir.unlink()

    # Valid manifest checks + CRLF + unset anchor
    (eval_dir / "data.jsonl").write_text("{}\n", encoding="utf-8", newline="\n")
    manifest_path = eval_dir / "integrity_manifest.sha256"
    anchor = write_eval_manifest(eval_dir, manifest_path)
    assert verify_eval_manifest(tmp_path, manifest_path, anchor) == anchor

    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(tmp_path, manifest_path, None)

    crlf_manifest = manifest_path.read_text(encoding="utf-8").replace("\n", "\r\n")
    manifest_path.write_bytes(crlf_manifest.encode("utf-8"))
    with pytest.raises(IntegrityViolationError):
        verify_eval_manifest(tmp_path, manifest_path, anchor)


# ---------------------------------------------------------------------------
# HardwareMonitor Process Tree Kill, Timeout, OOM & NVML Paths (M16)
# ---------------------------------------------------------------------------


def test_hardware_monitor_env_timeout_oom_and_nvml_mock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = build_sanitized_env(tmp_path, tmp_path / "tmp", extra_env={"PYTHONPATH": "extra_mod"})
    assert env["PYTHONPATH"].startswith(str(tmp_path.resolve()))
    assert "extra_mod" in env["PYTHONPATH"]

    monitor = HardwareMonitor()

    # Timeout triggers terminate_process_tree and sets timed_out=True, exit_code=-1
    timed_tel = monitor.measure_subprocess(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        cwd=tmp_path,
        env=env,
        timeout_sec=0.08,
        poll_interval_sec=0.02,
        sample_count=4,
        use_nvml=False,
    )
    assert timed_tel.timed_out is True
    assert timed_tel.exit_code != 0
    assert timed_tel.vram_scope == "cpu_mock_zero"

    # OOM marker in stderr triggers oom=True
    oom_tel = monitor.measure_subprocess(
        [
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('CUDA error: out of memory'); sys.exit(1)",
        ],
        cwd=tmp_path,
        env=env,
        timeout_sec=5.0,
        poll_interval_sec=0.02,
        sample_count=2,
        use_nvml=False,
    )
    assert oom_tel.oom is True
    assert oom_tel.exit_code == 1

    # terminate_process_tree SIGKILL escalation when SIGTERM is ignored
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(10)",
        ],
        start_new_session=True,
    )
    try:
        terminate_process_tree(proc)
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)

    # _sample_nvml_vram_mb: process_nvml vs device_fallback
    proc_item = types.SimpleNamespace(pid=999999, usedGpuMemory=512 * 1024 * 1024)
    mem_info = types.SimpleNamespace(used=256 * 1024 * 1024)
    fake_nvml_proc = types.SimpleNamespace(
        nvmlInit=lambda: None,
        nvmlShutdown=lambda: None,
        nvmlDeviceGetCount=lambda: 1,
        nvmlDeviceGetHandleByIndex=lambda _i: "h0",
        nvmlDeviceGetComputeRunningProcesses=lambda _h: [proc_item],
        nvmlDeviceGetGraphicsRunningProcesses=lambda _h: [],
        nvmlDeviceGetMemoryInfo=lambda _h: mem_info,
    )
    mb_proc, scope_proc = _sample_nvml_vram_mb(fake_nvml_proc, 999999)
    assert scope_proc == "process_nvml"
    assert mb_proc == pytest.approx(512.0)

    mb_dev, scope_dev = _sample_nvml_vram_mb(fake_nvml_proc, 123456)
    assert scope_dev == "device_fallback"
    assert mb_dev == pytest.approx(256.0)

    # Missing nvmlInit raises SandboxExecutionError
    monkeypatch.setattr(importlib, "import_module", lambda _name: types.SimpleNamespace())
    with pytest.raises(SandboxExecutionError):
        _init_nvml()

    # Failing nvmlInit raises SandboxExecutionError
    def _bad_init() -> None:
        raise RuntimeError("driver unavailable")

    monkeypatch.setattr(
        importlib, "import_module", lambda _name: types.SimpleNamespace(nvmlInit=_bad_init)
    )
    with pytest.raises(SandboxExecutionError):
        _init_nvml()

    # Full measure_subprocess with mocked pynvml
    shutdown_called = {"count": 0}

    def _shutdown() -> None:
        shutdown_called["count"] += 1

    fake_nvml_run = types.SimpleNamespace(
        nvmlInit=lambda: None,
        nvmlShutdown=_shutdown,
        nvmlDeviceGetCount=lambda: 1,
        nvmlDeviceGetHandleByIndex=lambda _i: "h0",
        nvmlDeviceGetComputeRunningProcesses=lambda _h: [],
        nvmlDeviceGetGraphicsRunningProcesses=lambda _h: [],
        nvmlDeviceGetMemoryInfo=lambda _h: types.SimpleNamespace(used=128 * 1024 * 1024),
    )
    monkeypatch.setattr(importlib, "import_module", lambda _name: fake_nvml_run)
    nvml_tel = monitor.measure_subprocess(
        [sys.executable, "-c", "import time; time.sleep(0.06)"],
        cwd=tmp_path,
        env=env,
        timeout_sec=5.0,
        poll_interval_sec=0.01,
        sample_count=3,
        use_nvml=True,
    )
    assert nvml_tel.exit_code == 0
    assert nvml_tel.vram_scope == "device_fallback"
    assert nvml_tel.peak_vram_mb == pytest.approx(128.0)
    assert shutdown_called["count"] == 1


# ---------------------------------------------------------------------------
# In-Process Track A & Track B Two-Phase Runner & Compute Modules (M11-M15)
# ---------------------------------------------------------------------------


def test_track_a_runner_inprocess_and_compute_helpers(tmp_path: Path) -> None:
    inputs = _REPO_ROOT / "eval_readonly" / "datasets" / "ood_bench_llm_inputs.jsonl"
    slices = tmp_path / "slices_a.json"
    slices.write_text(
        json.dumps({"error_buckets": {"tool-parse-error": 4, "quant-drop": 2}}),
        encoding="utf-8",
    )
    train_data = tmp_path / "train_a.jsonl"
    train_data.write_text('{"sample_id": "t1", "error_bucket": "quant-drop"}\n', encoding="utf-8")

    art_dir = tmp_path / "art_a"
    preds_path = tmp_path / "preds_a.jsonl"

    assert (
        track_a_runner.main(
            [
                "--phase",
                "train",
                "--expected-root",
                str(_REPO_ROOT),
                "--artifact-out",
                str(art_dir),
                "--train-data",
                str(train_data),
                "--slices",
                str(slices),
                "--mock",
            ]
        )
        == 0
    )
    assert (art_dir / "manifest.json").is_file()
    assert (art_dir / "adapter_state.json").is_file()

    assert (
        track_a_runner.main(
            [
                "--phase",
                "infer",
                "--expected-root",
                str(_REPO_ROOT),
                "--artifact-in",
                str(art_dir),
                "--inputs",
                str(inputs),
                "--output",
                str(preds_path),
            ]
        )
        == 0
    )
    lines = preds_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 12

    # Anti-shadowing and eval_readonly train_data protections
    with pytest.raises(PermissionError):
        track_a_runner.run_train(expected_root=tmp_path, artifact_out=tmp_path / "x")
    with pytest.raises(PermissionError):
        track_a_runner.run_train(
            expected_root=_REPO_ROOT,
            artifact_out=tmp_path / "x",
            train_data=_REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl",
        )
    with pytest.raises(FileNotFoundError):
        track_a_runner.run_infer(
            expected_root=_REPO_ROOT,
            artifact_in=tmp_path / "no_art",
            inputs_path=inputs,
            output_path=tmp_path / "o.jsonl",
        )

    # Pure compute helpers
    h_cfg = HarnessConfig()
    assert compute_harness_score(h_cfg, "verify exact count and negation") > 0.0
    assert extract_structured_answer('```json\n{"answer_text": "three cones"}\n```', h_cfg) == (
        "three cones"
    )
    assert should_retry_answer("", 0.2, 0, h_cfg) is True
    assert len(prune_visual_tokens([[0.1, 0.2, 0.3, 0.4]] * 10, h_cfg)) <= 10
    recipe = build_flywheel_recipe({"quant-drop": 1.0})
    weights = compute_sample_weights([{"error_bucket": "quant-drop"}], {"quant-drop": 1.0}, recipe)
    assert len(weights) == 1 and weights[0] > 0.0
    assert compute_flywheel_gain(recipe, {"quant-drop": 1.0}) > 0.0
    assert compute_infra_efficiency(InfraRecipe()) > 0.0
    assert compute_proxy_capacity_factor(ProxyArchConfig()) > 0.0
    assert len(ProxyAttentionMixer().forward_vector([0.2, 0.4, 0.6, 0.8])) > 0
    assert "adapter_scale" in run_lora_training_loop([], {"quant-drop": 1.0}, LoraTrainRecipe())


def test_track_b_runner_inprocess_and_onnx_and_compute_helpers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = _REPO_ROOT / "eval_readonly" / "datasets" / "ood_bench_vision_inputs.jsonl"
    slices = tmp_path / "slices_b.json"
    slices.write_text(json.dumps({"error_buckets": {"small-object-miss": 3}}), encoding="utf-8")
    train_data = tmp_path / "train_b.jsonl"
    train_data.write_text(
        '{"sample_id": "v1", "error_bucket": "small-object-miss"}\n', encoding="utf-8"
    )

    art_dir = tmp_path / "art_b"
    preds_path = tmp_path / "preds_b.jsonl"

    assert (
        track_b_runner.main(
            [
                "--phase",
                "train",
                "--expected-root",
                str(_REPO_ROOT),
                "--artifact-out",
                str(art_dir),
                "--train-data",
                str(train_data),
                "--slices",
                str(slices),
                "--mock",
            ]
        )
        == 0
    )
    assert (art_dir / "manifest.json").is_file()
    assert (art_dir / "weights.json").is_file()

    assert (
        track_b_runner.main(
            [
                "--phase",
                "infer",
                "--expected-root",
                str(_REPO_ROOT),
                "--artifact-in",
                str(art_dir),
                "--inputs",
                str(inputs),
                "--output",
                str(preds_path),
                "--mock",
            ]
        )
        == 0
    )
    assert len(preds_path.read_text(encoding="utf-8").strip().splitlines()) == 12

    # Mocked torch + onnx path in _try_optional_onnx_export
    exported_files: list[str] = []

    class _FakeLinear:
        def __init__(self, _in: int, _out: int) -> None:
            pass

    def _fake_export(_m: Any, _x: Any, path_str: str, **_kw: Any) -> None:
        Path(path_str).write_bytes(b"fake-onnx")
        exported_files.append(path_str)

    fake_torch = types.SimpleNamespace(
        nn=types.SimpleNamespace(Linear=_FakeLinear),
        onnx=types.SimpleNamespace(export=_fake_export),
        zeros=lambda *shape: shape,
    )
    fake_onnx = types.SimpleNamespace(checker=types.SimpleNamespace(check_model=lambda _p: None))

    def _fake_import(name: str) -> object:
        if name == "torch":
            return fake_torch
        if name == "onnx":
            return fake_onnx
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", _fake_import)
    export_res = track_b_runner._try_optional_onnx_export(tmp_path, KernelRecipe(), mock=False)
    assert export_res["onnx_exported"] is True
    assert (tmp_path / "model.onnx").is_file()

    # Pure compute helpers
    aug_recipe = build_augment_recipe({"small-object-miss": 1.0})
    assert compute_augment_gain(aug_recipe, {"small-object-miss": 1.0}) > 0.0
    assert len(augment_sample_features([[0.3, 0.4, 0.2, 0.2]], 64, 64, aug_recipe, seed=42)) == 1
    blk_cfg = VisionBlockConfig()
    assert compute_block_capacity_factor(blk_cfg) > 0.0
    assert len(DepthwiseMixBlock(blk_cfg).forward_vector([0.1, 0.2, 0.3, 0.4])) >= 4
    loss_cfg = LossAndOptimConfig()
    assert compute_optim_alignment(loss_cfg) > 0.0
    assert cosine_lr_schedule(3, 10, 0.01) > 0.0
    assert (
        compute_focal_box_loss(
            [0.4, 0.3, 0.1, 0.1],
            0,
            [0.1, 0.1, 0.5, 0.5],
            [0.1, 0.1, 0.5, 0.5],
            loss_cfg,
        )
        >= 0.0
    )
    assert "box_scale" in run_vision_training_loop([], {"small-object-miss": 1.0}, TrainRecipe())
    boxes = decode_and_calibrate_boxes(
        [(32.0, 32.0, 12.0, 12.0)], [0.85], 64.0, 64.0, KernelRecipe()
    )
    assert len(boxes) == 1
    nms_res = apply_soft_nms([(1.0, 1.0, 10.0, 10.0)], [0.9], KernelRecipe())
    assert len(nms_res) == 1

    b_spec = BenchmarkSpec(
        benchmark_id="ci_mock_b",
        track_id=TrackId.TRACK_B,
        tier="ci_mock",
        inputs_path="eval_readonly/datasets/ci_mock_inputs.jsonl",
        truth_path="eval_readonly/datasets/ci_mock_truth.jsonl",
        max_vram_mb=4096.0,
        min_fps=5.0,
    )
    assert b_spec.min_fps == 5.0


# ---------------------------------------------------------------------------
# M1 ApiRouter, M2 HarnessRegistry, M4 Planner, M9 PatchEngine, Redactor, CLI
# ---------------------------------------------------------------------------


def test_api_router_anthropic_retries_and_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _make_system_config(tmp_path)
    pricing: PricingConfig = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")

    # Anthropic normalization + x-api-key header + no secret in URL
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-" + "ant-secret-999999")
    captured_headers: dict[str, str] = {}

    def _anth_handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": '{"ok": true}'}],
                "usage": {
                    "input_tokens": 120,
                    "cache_read_input_tokens": 40,
                    "cache_creation_input_tokens": 20,
                    "output_tokens": 30,
                },
            },
        )

    router_anth = ApiRouter(
        cfg,
        pricing,
        ledger,
        transport=httpx.MockTransport(_anth_handler),
        base_urls={"anthropic": "https://api.anthropic.com"},
    )
    parsed_anth = router_anth.complete_json(
        model="claude-sonnet-4-20250514",
        system_prompt="sys",
        user_prompt="test",
        max_output_tokens=128,
    )
    assert parsed_anth == {"ok": True}
    assert captured_headers["x-api-key"] == "sk-" + "ant-secret-999999"
    assert router_anth.get_run_spent_usd() > 0.0

    # 500 HTTP retry exhaustion redacts error and raises SandboxExecutionError
    attempts = {"n": 0}

    def _err_handler(_request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(503, text="Bearer " + "sk-" + "leaked-token-123456")

    cfg_fast = cfg.model_copy(update={"max_http_retries": 1, "max_schema_retries": 1})
    router_err = ApiRouter(
        cfg_fast,
        pricing,
        ledger,
        transport=httpx.MockTransport(_err_handler),
        base_urls={"anthropic": "https://api.anthropic.com"},
    )
    with pytest.raises(RsiBaseError) as exc_info:
        router_err.complete_json(
            model="claude-sonnet-4-20250514",
            system_prompt="sys",
            user_prompt="fail",
            max_output_tokens=64,
        )
    assert attempts["n"] == 2
    assert "leaked-token" not in str(exc_info.value)

    # Malformed JSON 200 exhausts schema retries and records estimated usage per attempt
    bad_json_attempts = {"n": 0}

    def _bad_json_handler(_request: httpx.Request) -> httpx.Response:
        bad_json_attempts["n"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})

    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "openai-secret-99999")
    router_schema = ApiRouter(
        cfg_fast,
        pricing,
        ledger,
        transport=httpx.MockTransport(_bad_json_handler),
        base_urls={"openai": "https://api.openai.com/v1"},
    )
    with pytest.raises(RsiBaseError):
        router_schema.complete_json(
            model="gpt-4o-mini",
            system_prompt="sys",
            user_prompt="schema fail",
            max_output_tokens=64,
        )
    assert bad_json_attempts["n"] == 2


def test_harness_registry_planner_patch_engine_and_redactor_edges(tmp_path: Path) -> None:
    # HarnessRegistry error paths
    empty_src = tmp_path / "empty_src"
    empty_src.mkdir()
    reg_bad = HarnessRegistry(tmp_path / "ws_bad", empty_src)
    with pytest.raises(FileNotFoundError):
        reg_bad.init_or_open(TrackId.TRACK_A)

    reg = HarnessRegistry(tmp_path / "ws_ok", _REPO_ROOT)
    active_sha = reg.init_or_open(TrackId.TRACK_A)
    assert len(active_sha) == 40
    with pytest.raises(subprocess.CalledProcessError):
        reg.load_harness(TrackId.TRACK_A, "deadbeef" * 5)

    # CloudPlanner validation paths
    cfg = _make_system_config(tmp_path)
    pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    ledger = SqliteLedger(tmp_path / "ledger_p.sqlite")
    router = ApiRouter(cfg, pricing, ledger)
    planner = CloudPlanner(router, model="mock-coding")
    slices = FailureSliceSummary(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        total_samples=2,
        error_buckets={"format": 1},
        avg_primary_score=0.5,
    )
    with pytest.raises(PatchValidationError):
        planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            axis_id="harness_prompt",
            parent_commit="a" * 40,
            allowed_files=[],
            file_contents={},
            slice_summary=slices,
            retrieved_triplets=[],
            harness_files={},
        )

    # Leakage in EvolutionDiffTriplet rejected by CloudPlanner
    bad_triplet = EvolutionDiffTriplet(
        triplet_id="bad_t",
        parent_node_id="p0",
        child_node_id="p1",
        track_id=TrackId.TRACK_A,
        axis_hint="harness_prompt",
        problem_slice="format",
        mechanism_delta="read /Users/" + "alice/secret.txt",
        expected_tradeoff="none",
        published_date="2025-11-01",
    )
    with pytest.raises(CloudEgressPrivacyError):
        planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            axis_id="harness_prompt",
            parent_commit="a" * 40,
            allowed_files=["tracks/track_a_llm/local_harness.py"],
            file_contents={
                "tracks/track_a_llm/local_harness.py": (
                    "# EVOLVE-BLOCK-START\nX=1\n# EVOLVE-BLOCK-END\n"
                )
            },
            slice_summary=slices,
            retrieved_triplets=[bad_triplet],
            harness_files={"system_prompt.md": "ok"},
        )

    # PatchEngine .md edge cases and .py traversal/syntax cases
    engine = PatchEngine()
    island = tmp_path / "island"
    island.mkdir()
    md_file = island / "tracks" / "track_a_llm" / "local_prompt.md"
    md_file.parent.mkdir(parents=True, exist_ok=True)
    md_file.write_text(
        "# Header\n"
        "<!-- EVOLVE-BLOCK-START -->\n"
        "- Keep concise\n"
        "<!-- EVOLVE-BLOCK-END -->\n"
        "# Footer\n",
        encoding="utf-8",
    )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island_root=island,
            edit=FileEditProposal(
                target_file="../escape.md",
                evolve_block_content="x",
                rationale="escape test",
            ),
            allowed_files=["../escape.md"],
        )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island_root=island,
            edit=FileEditProposal(
                target_file="tracks/track_a_llm/local_prompt.md",
                evolve_block_content="token=" + "sk-" + "secretkey1234567890",
                rationale="secret test",
            ),
            allowed_files=["tracks/track_a_llm/local_prompt.md"],
        )

    # Redactor helpers
    secret_q = "sk-" + "test-12345"
    sample_url = "https://" + "user" + ":" + "pass123" + "@example.com/v1?api_key=" + secret_q
    masked_url = redact_url(sample_url)
    assert "pass123" not in masked_url and secret_q not in masked_url
    masked_map = redact_mapping({"token": "sk-" + "abc-99999999", "nested": [{"password": "xyz"}]})
    assert masked_map["token"] == REDACTED_PLACEHOLDER
    assert redact_text("Bearer " + "tok-999999999") != ""
    assert contains_sensitive_data("api_key=" + "sk-" + "proj-" + "abcdef123456")
    assert redact_exception_message(RuntimeError("key=" + "sk-" + "abc-12345678"))


def test_cli_error_exit_codes_and_report_filtering(tmp_path: Path) -> None:
    runner = CliRunner()

    # verify with missing config fails with exit code 1
    res_verify = runner.invoke(
        cli_mod.app,
        ["verify", "--repo-root", str(tmp_path), "--config", "missing.yaml"],
    )
    assert res_verify.exit_code == 1

    # ingest with missing seed dir fails with exit code 1
    res_ingest = runner.invoke(
        cli_mod.app,
        ["ingest", "--repo-root", str(tmp_path), "--seed-dir", "no_seeds"],
    )
    assert res_ingest.exit_code == 1

    # baseline with unknown benchmark and track mismatch fails with exit code 1
    res_base_bad = runner.invoke(
        cli_mod.app,
        [
            "baseline",
            "--track",
            "a",
            "--benchmark",
            "ood_bench_vision",
            "--mock",
            "--repo-root",
            str(_REPO_ROOT),
        ],
    )
    assert res_base_bad.exit_code == 1

    res_run_bad = runner.invoke(
        cli_mod.app,
        [
            "run",
            "--track",
            "z",
            "--benchmark",
            "ci_mock_a",
            "--mock",
            "--repo-root",
            str(_REPO_ROOT),
        ],
    )
    assert res_run_bad.exit_code == 1

    # report filtering on empty/matching sections
    ledger_db = tmp_path / "report_ledger.sqlite"
    SqliteLedger(ledger_db)
    res_rep = runner.invoke(
        cli_mod.app,
        [
            "report",
            "--track",
            "track_a",
            "--benchmark",
            "ci_mock_a",
            "--ledger-db",
            str(ledger_db),
            "--repo-root",
            str(_REPO_ROOT),
        ],
    )
    assert res_rep.exit_code == 0

    filtered_none = cli_mod._filter_dashboard_sections(
        "# Pareto Frontier Dashboard\n\n## track_b / ci_mock_b\n| id |\n",
        track_id=TrackId.TRACK_A,
        benchmark="ci_mock_a",
    )
    assert "No matching experiments recorded." in filtered_none


def test_benches_config_load_sanity() -> None:
    benches = ExtrapolationBenchConfig.model_validate(
        {
            "benchmarks": {
                "lineage_bench_llm": {
                    "benchmark_id": "lineage_bench_llm",
                    "track_id": "track_a",
                    "tier": "layer_a_lineage",
                    "inputs_path": "eval_readonly/datasets/lineage_bench_llm_inputs.jsonl",
                    "truth_path": "eval_readonly/datasets/lineage_bench_llm_truth.jsonl",
                    "max_vram_mb": 8192.0,
                    "min_fps": 10.0,
                }
            }
        }
    )
    assert benches.benchmarks["lineage_bench_llm"].tier == "layer_a_lineage"
