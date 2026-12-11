"""PS2b contract tests for RTX GPU/NVML telemetry, non-mock ONNX export, and live agy CLI."""

from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from scripts import smoke_live_check
from src.contracts.schemas.config import load_pricing_config, load_system_config
from src.outer.local_cli_provider import LocalCliProvider, _extract_cli_usage
from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env
from src.runtime.sandbox_runner import SandboxRunner
from tracks.track_b_vision import runner as track_b_runner
from tracks.track_b_vision.export_and_kernel import KernelRecipe

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ps2b_agy_arg_mode_usage_cache_read_and_onnx_dynamo_compat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offline unit checks for PS2b contract amendments."""
    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    pricing_cfg = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    agy_spec = sys_cfg.local_cli_agents["agy"]
    assert agy_spec.prompt_mode == "arg"
    assert agy_spec.args[-1] == "--print"
    assert "--disable-slash-commands" in agy_spec.disable_tools_args

    # agy emits cache_read_tokens instead of cache_read_input_tokens
    usage, cost = _extract_cli_usage(
        {
            "usage": {
                "input_tokens": 1200,
                "output_tokens": 48,
                "cache_read_tokens": 300,
            }
        }
    )
    assert usage is not None
    assert usage.uncached_input_tokens == 1200
    assert usage.cache_read_tokens == 300
    assert usage.output_tokens == 48
    assert cost is None

    # LocalCliProvider accepts subscription_local_cli pricing at $0.0
    agy_pricing = pricing_cfg.get_model_pricing("local-cli/agy")
    assert agy_pricing.billing_mode == "subscription_local_cli"
    assert agy_pricing.input_usd_per_1m_tokens == 0.0
    assert agy_pricing.output_usd_per_1m_tokens == 0.0
    assert LocalCliProvider is not None

    # _try_optional_onnx_export passes dynamo=False only when export signature supports it
    seen_kwargs: list[dict[str, Any]] = []

    class _FakeLinear:
        def __init__(self, _in: int, _out: int) -> None:
            pass

    def _dynamo_export(
        _m: Any,
        _x: Any,
        path_str: str,
        *,
        opset_version: int = 17,
        input_names: list[str] | None = None,
        output_names: list[str] | None = None,
        dynamo: bool = True,
    ) -> None:
        seen_kwargs.append(
            {
                "opset_version": opset_version,
                "input_names": input_names,
                "output_names": output_names,
                "dynamo": dynamo,
            }
        )
        Path(path_str).write_bytes(b"fake-onnx-dynamo-false")

    fake_torch = types.SimpleNamespace(
        nn=types.SimpleNamespace(Linear=_FakeLinear),
        onnx=types.SimpleNamespace(export=_dynamo_export),
        zeros=lambda *shape: shape,
    )
    fake_onnx = types.SimpleNamespace(
        checker=types.SimpleNamespace(check_model=lambda _p: None),
    )

    def _fake_import(name: str) -> object:
        if name == "torch":
            return fake_torch
        if name == "onnx":
            return fake_onnx
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", _fake_import)
    export_res = track_b_runner._try_optional_onnx_export(tmp_path, KernelRecipe(), mock=False)
    assert export_res["onnx_exported"] is True
    assert seen_kwargs == [
        {
            "opset_version": KernelRecipe().opset_version,
            "input_names": ["features"],
            "output_names": ["logits"],
            "dynamo": False,
        }
    ]


@pytest.mark.hardware
def test_ps2b_rtx_cuda_and_pynvml_telemetry(tmp_path: Path) -> None:
    """Verify CUDA GPU execution and real NVML VRAM telemetry via HardwareMonitor."""
    torch_mod = importlib.import_module("torch")
    pynvml_mod = importlib.import_module("pynvml")
    assert torch_mod.cuda.is_available()
    assert torch_mod.cuda.device_count() >= 1
    pynvml_mod.nvmlInit()
    try:
        assert pynvml_mod.nvmlDeviceGetCount() >= 1
    finally:
        pynvml_mod.nvmlShutdown()

    cuda_script = (
        "import time, torch\n"
        "x = torch.randn(2048, 2048, device='cuda')\n"
        "y = x @ x.T\n"
        "torch.cuda.synchronize()\n"
        "time.sleep(0.25)\n"
        "assert float(y.abs().sum().item()) > 0.0\n"
    )
    tel = HardwareMonitor().measure_subprocess(
        [sys.executable, "-c", cuda_script],
        cwd=tmp_path,
        env=build_sanitized_env(_REPO_ROOT, tmp_path / "hm_tmp"),
        timeout_sec=30.0,
        poll_interval_sec=0.05,
        sample_count=4,
        use_nvml=True,
    )
    assert tel.exit_code == 0
    assert tel.timed_out is False
    assert tel.oom is False
    assert tel.vram_scope in {"process_nvml", "device_fallback"}
    assert tel.peak_vram_mb > 0.0


@pytest.mark.hardware
def test_ps2b_track_b_runner_non_mock_onnx_export_and_infer(tmp_path: Path) -> None:
    """Verify non-mock Track B Phase 1 ONNX export and Phase 2 inference with real torch/onnx."""
    onnx_mod = importlib.import_module("onnx")
    artifact_dir = tmp_path / "artifact"
    preds_path = tmp_path / "predictions.jsonl"
    inputs_path = _REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl"

    track_b_runner.run_train(
        expected_root=_REPO_ROOT,
        artifact_out=artifact_dir,
        mock=False,
    )
    manifest = json.loads((artifact_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["export_status"]["onnx_exported"] is True
    onnx_file = artifact_dir / "model.onnx"
    assert onnx_file.is_file()
    onnx_mod.checker.check_model(str(onnx_file))

    track_b_runner.run_infer(
        expected_root=_REPO_ROOT,
        artifact_in=artifact_dir,
        inputs_path=inputs_path,
        output_path=preds_path,
        mock=False,
    )
    pred_lines = [
        line for line in preds_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    input_lines = [
        line for line in inputs_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    assert len(pred_lines) == len(input_lines)


@pytest.mark.hardware
def test_ps2b_sandbox_runner_non_mock_two_phase_live_gpu(tmp_path: Path) -> None:
    """Verify SandboxRunner two-phase non-mock execution under runtime_profile='live_gpu'."""
    base_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    live_cfg = base_cfg.model_copy(
        update={
            "runtime_profile": "live_gpu",
            "sandbox_mode": "subprocess_pgroup",
            "min_trials": 5,
            "workspace_root": str(tmp_path / "ws"),
            "ledger_db_path": str(tmp_path / "ws" / "ledger.sqlite"),
        }
    )
    runner = SandboxRunner(live_cfg)
    tel, preds_path = runner.run_two_phase(
        runner_module="tracks.track_b_vision.runner",
        workspace_worktree=_REPO_ROOT,
        run_dir=tmp_path / "run_live",
        inputs_path=_REPO_ROOT / "eval_readonly" / "datasets" / "ci_mock_inputs.jsonl",
        mock=False,
    )
    assert tel.exit_code == 0
    assert tel.timed_out is False
    assert tel.vram_scope in {"process_nvml", "device_fallback"}
    assert preds_path.is_file()


@pytest.mark.hardware
@pytest.mark.live_cli
def test_ps2b_live_cli_agy_smoke_check() -> None:
    """Verify live authenticated agy CLI + NVML smoke check under $0.10 / 2-call caps."""
    res = smoke_live_check.run_smoke_check(
        dry_run=False,
        provider="local_cli",
        cli_agent="agy",
        repo_root=_REPO_ROOT,
    )
    assert res["passed"] is True
    assert res["provider"] == "local_cli"
    assert res["cli_agent"] == "agy"
    assert res["cli_calls_used"] == 1
    assert res["run_spent_usd"] == 0.0
    assert res["nvml_available"] is True
    assert res["vram_scope"] in {"process_nvml", "device_fallback"}
