"""M17 judge adapter invoking pure-stdlib L1 judges and enforcing Pareto hard vetoes."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from src.contracts.exceptions import (
    IntegrityViolationError,
    ReadOnlyViolationError,
    SandboxExecutionError,
)
from src.contracts.redactor import redact_exception_message
from src.contracts.schemas.common import ReproQuadruple
from src.contracts.schemas.config import BenchmarkSpec, SystemConfig
from src.contracts.schemas.eval_report import EvalReport, HardwareTelemetry, JudgeOutput
from src.runtime.hardware_monitor import build_sanitized_env


def _canonical_constraints(benchmark: BenchmarkSpec) -> tuple[str, str]:
    payload = {
        "benchmark_id": benchmark.benchmark_id,
        "max_vram_mb": benchmark.max_vram_mb,
        "min_fps": benchmark.min_fps,
    }
    constraints_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(constraints_json.encode("utf-8")).hexdigest()
    return constraints_json, digest


def _load_truth_sample_ids(truth_path: Path) -> tuple[str, ...]:
    sample_ids: list[str] = []
    for raw_line in truth_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        row = json.loads(stripped)
        if not isinstance(row, dict) or not isinstance(row.get("sample_id"), str):
            raise SandboxExecutionError(f"Invalid truth JSONL row in {truth_path}")
        sample_ids.append(row["sample_id"])
    return tuple(sample_ids)


class JudgeAdapter:
    """Adapter running pure-stdlib judges in isolation and enforcing hard Pareto vetoes."""

    def __init__(
        self,
        system_config: SystemConfig | None = None,
        *,
        judge_timeout_sec: float = 30.0,
        max_predictions_bytes: int = 20 * 1024 * 1024,
        repo_root: Path | None = None,
    ) -> None:
        if system_config is not None:
            self._judge_timeout_sec = system_config.judge_timeout_sec
            self._max_predictions_bytes = system_config.max_predictions_bytes
        else:
            self._judge_timeout_sec = judge_timeout_sec
            self._max_predictions_bytes = max_predictions_bytes
        self._repo_root = (
            repo_root.resolve()
            if repo_root is not None
            else Path(__file__).resolve().parents[2]
        )

    def _validate_predictions_file(self, predictions_path: Path) -> Path:
        if predictions_path.is_symlink():
            raise ReadOnlyViolationError(
                f"predictions_path must not be a symlink: {predictions_path}"
            )
        if not predictions_path.is_file():
            raise SandboxExecutionError(
                f"predictions_path must be a regular file: {predictions_path}"
            )
        size = predictions_path.stat().st_size
        if size > self._max_predictions_bytes:
            raise SandboxExecutionError(
                f"predictions_path size {size} exceeds cap {self._max_predictions_bytes}"
            )
        return predictions_path.resolve()

    def _resolve_truth_file(self, benchmark: BenchmarkSpec) -> Path:
        candidate = Path(benchmark.truth_path)
        if not candidate.is_absolute():
            candidate = self._repo_root / candidate
        if candidate.is_symlink() or not candidate.is_file():
            raise SandboxExecutionError(f"Truth dataset missing or invalid: {candidate}")
        return candidate.resolve()

    def evaluate(
        self,
        *,
        benchmark: BenchmarkSpec,
        predictions_path: Path,
        telemetry: HardwareTelemetry,
        repro: ReproQuadruple,
        island_id: str,
        judge_module: str,
    ) -> EvalReport:
        """Invoke pure-stdlib judge subprocess and return validated EvalReport."""
        resolved_preds = self._validate_predictions_file(predictions_path)
        resolved_truth = self._resolve_truth_file(benchmark)
        truth_sample_ids = _load_truth_sample_ids(resolved_truth)
        constraints_json, expected_sha = _canonical_constraints(benchmark)

        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            env = build_sanitized_env(self._repo_root, tmp_dir)
            cmd = [
                sys.executable,
                "-B",
                "-m",
                judge_module,
                "--predictions",
                str(resolved_preds),
                "--truth",
                str(resolved_truth),
                "--constraints-json",
                constraints_json,
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=tmp_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=self._judge_timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise SandboxExecutionError(
                    f"Judge {judge_module} timed out after {self._judge_timeout_sec}s"
                ) from exc
            except OSError as exc:
                raise SandboxExecutionError(
                    f"Judge invocation failed: {redact_exception_message(exc)}"
                ) from exc

        if proc.returncode != 0:
            raise SandboxExecutionError(
                f"Judge {judge_module} exited with {proc.returncode}: "
                f"{redact_exception_message(RuntimeError(proc.stderr.strip()))}"
            )

        try:
            judge_output = JudgeOutput.model_validate_json(proc.stdout)
        except Exception as exc:
            raise SandboxExecutionError(
                f"Malformed JudgeOutput JSON from {judge_module}: {redact_exception_message(exc)}"
            ) from exc

        if judge_output.applied_constraints_sha256 != expected_sha:
            raise IntegrityViolationError(
                "Judge applied_constraints_sha256 mismatch: "
                f"expected {expected_sha}, got {judge_output.applied_constraints_sha256}"
            )

        veto_reasons: list[str] = []
        if telemetry.peak_vram_mb > benchmark.max_vram_mb:
            veto_reasons.append(
                f"vram_exceeded:{telemetry.peak_vram_mb:.2f}>{benchmark.max_vram_mb:.2f}"
            )
        if telemetry.effective_fps < benchmark.min_fps:
            veto_reasons.append(
                f"fps_below_min:{telemetry.effective_fps:.2f}<{benchmark.min_fps:.2f}"
            )
        if telemetry.exit_code != 0:
            veto_reasons.append(f"nonzero_exit:{telemetry.exit_code}")
        if telemetry.timed_out:
            veto_reasons.append("timed_out")
        if telemetry.oom:
            veto_reasons.append("oom")

        pred_ids = judge_output.sample_ids
        sample_ids_match = (
            len(pred_ids) == len(truth_sample_ids)
            and len(set(pred_ids)) == len(truth_sample_ids)
            and set(pred_ids) == set(truth_sample_ids)
        )
        if not sample_ids_match:
            veto_reasons.append("sample_id_mismatch")

        details = judge_output.details
        if (
            benchmark.max_hallucination_rate is not None
            and isinstance((raw_hall := details.get("hallucination_rate")), (int, float))
            and not isinstance(raw_hall, bool)
            and float(raw_hall) > benchmark.max_hallucination_rate
        ):
            veto_reasons.append(
                f"hallucination_exceeded:{float(raw_hall):.4f}"
                f">{benchmark.max_hallucination_rate:.4f}"
            )
        if (
            benchmark.min_format_compliance_rate is not None
            and isinstance((raw_fmt := details.get("format_compliance_rate")), (int, float))
            and not isinstance(raw_fmt, bool)
            and float(raw_fmt) < benchmark.min_format_compliance_rate
        ):
            veto_reasons.append(
                f"format_compliance_below_min:{float(raw_fmt):.4f}"
                f"<{benchmark.min_format_compliance_rate:.4f}"
            )
        if (
            benchmark.min_general_retention_score is not None
            and isinstance((raw_ret := details.get("general_retention_score")), (int, float))
            and not isinstance(raw_ret, bool)
            and float(raw_ret) < benchmark.min_general_retention_score
        ):
            veto_reasons.append(
                f"general_retention_below_min:{float(raw_ret):.4f}"
                f"<{benchmark.min_general_retention_score:.4f}"
            )

        return EvalReport(
            track_id=benchmark.track_id,
            benchmark_id=benchmark.benchmark_id,
            island_id=island_id,
            primary_score=judge_output.primary_score,
            effective_fps=telemetry.effective_fps,
            peak_vram_mb=telemetry.peak_vram_mb,
            vram_scope=telemetry.vram_scope,
            valid=len(veto_reasons) == 0,
            veto_reasons=tuple(veto_reasons),
            error_buckets=judge_output.error_buckets,
            applied_constraints_sha256=judge_output.applied_constraints_sha256,
            repro=repro,
        )


__all__ = ["JudgeAdapter"]
