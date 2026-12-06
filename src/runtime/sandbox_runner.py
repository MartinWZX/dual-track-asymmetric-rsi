"""M16 manifest integrity SSOT and two-phase isolated sandbox runner."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import Literal

from src.contracts.exceptions import IntegrityViolationError, ReadOnlyViolationError
from src.contracts.interfaces.s6_runtime import HardwareMonitorProtocol
from src.contracts.schemas.config import SystemConfig
from src.contracts.schemas.eval_report import HardwareTelemetry
from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env

_MANIFEST_FILENAME: str = "integrity_manifest.sha256"


def compute_eval_manifest(eval_dir: Path) -> str:
    """Compute LF-normalized deterministic SHA256 manifest text for eval_dir."""
    if not eval_dir.is_dir():
        raise IntegrityViolationError(f"eval_readonly directory does not exist: {eval_dir}")

    entries: list[tuple[PurePosixPath, str]] = []
    for root, dirnames, filenames in os.walk(eval_dir, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        root_path = Path(root)
        for dirname in dirnames:
            dir_path = root_path / dirname
            if dir_path.is_symlink():
                raise IntegrityViolationError(
                    f"Symlink directory forbidden inside eval_readonly: {dir_path}"
                )
        for fname in sorted(filenames):
            file_path = root_path / fname
            if file_path.is_symlink():
                raise IntegrityViolationError(
                    f"Symlink file forbidden inside eval_readonly: {file_path}"
                )
            rel_posix = PurePosixPath(file_path.relative_to(eval_dir).as_posix())
            if "__pycache__" in rel_posix.parts:
                continue
            if rel_posix == PurePosixPath(_MANIFEST_FILENAME):
                continue
            digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
            entries.append((rel_posix, digest))

    entries.sort(key=lambda item: item[0])
    if not entries:
        return ""
    lines = [f"{digest}  {rel_posix.as_posix()}" for rel_posix, digest in entries]
    return "\n".join(lines) + "\n"


def write_eval_manifest(eval_dir: Path, manifest_path: Path) -> str:
    """Write eval_readonly integrity manifest with LF endings and return its SHA256 anchor."""
    manifest_text = compute_eval_manifest(eval_dir)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(manifest_text, encoding="utf-8", newline="\n")
    return hashlib.sha256(manifest_path.read_bytes()).hexdigest()


def verify_eval_manifest(
    repo_root: Path,
    manifest_path: Path,
    anchor_sha256: str | None,
) -> str:
    """Verify eval_readonly manifest against anchor_sha256 and live filesystem contents."""
    if anchor_sha256 is None or not anchor_sha256.strip():
        raise IntegrityViolationError(
            "eval_manifest_anchor_sha256 is unset; failing closed on integrity check"
        )
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise IntegrityViolationError(f"Missing or invalid eval manifest: {manifest_path}")

    raw_bytes = manifest_path.read_bytes()
    if b"\r\n" in raw_bytes:
        raise IntegrityViolationError("Eval manifest contains CRLF line endings")

    actual_anchor = hashlib.sha256(raw_bytes).hexdigest()
    if actual_anchor != anchor_sha256:
        raise IntegrityViolationError(
            f"Eval manifest anchor mismatch: expected {anchor_sha256}, got {actual_anchor}"
        )

    eval_dir = repo_root / "eval_readonly"
    if not eval_dir.is_dir():
        eval_dir = manifest_path.parent

    expected_manifest = compute_eval_manifest(eval_dir)
    actual_manifest = raw_bytes.decode("utf-8")
    if actual_manifest != expected_manifest:
        raise IntegrityViolationError(
            "eval_readonly contents do not match recorded integrity_manifest.sha256"
        )
    return actual_anchor


def _count_jsonl_samples(inputs_path: Path) -> int:
    if not inputs_path.is_file():
        return 0
    return sum(
        1 for line in inputs_path.read_text(encoding="utf-8").splitlines() if line.strip()
    )


class SandboxRunner:
    """M16 manifest SSOT and two-phase isolated train/infer sandbox runner."""

    def __init__(
        self,
        system_config: SystemConfig,
        hardware_monitor: HardwareMonitorProtocol | None = None,
    ) -> None:
        self._config = system_config
        self._monitor: HardwareMonitorProtocol = (
            hardware_monitor if hardware_monitor is not None else HardwareMonitor()
        )

    def verify_eval_manifest(
        self,
        repo_root: Path,
        manifest_path: Path,
        anchor_sha256: str | None,
    ) -> str:
        """Verify eval_readonly manifest via the single-source-of-truth verifier."""
        return verify_eval_manifest(repo_root, manifest_path, anchor_sha256)

    def _resolve_eval_readonly_root(self, workspace_worktree: Path) -> Path:
        manifest_cfg = Path(self._config.eval_manifest_path)
        if manifest_cfg.is_absolute():
            return manifest_cfg.resolve().parent
        cwd_candidate = (Path.cwd() / manifest_cfg).resolve().parent
        if cwd_candidate.is_dir():
            return cwd_candidate
        for parent in workspace_worktree.resolve().parents:
            candidate = parent / "eval_readonly"
            if candidate.is_dir():
                return candidate
        return cwd_candidate

    def _validate_train_data_path(
        self,
        train_data: Path | None,
        workspace_worktree: Path,
    ) -> None:
        if train_data is None:
            return
        eval_dir = self._resolve_eval_readonly_root(workspace_worktree)
        resolved_train = train_data.resolve()
        if "eval_readonly" in train_data.parts or "eval_readonly" in resolved_train.parts:
            raise ReadOnlyViolationError(
                f"train_data cannot reference eval_readonly: {train_data}"
            )
        if eval_dir.exists() and resolved_train.is_relative_to(eval_dir.resolve()):
            raise ReadOnlyViolationError(
                f"train_data resolves inside eval_readonly: {train_data}"
            )

    def build_docker_command(
        self,
        *,
        phase: Literal["train", "infer"],
        runner_module: str,
        workspace_worktree: Path,
        run_dir: Path,
        inputs_path: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
        docker_image: str = "python:3.11-slim",
    ) -> list[str]:
        """Build an isolated --read-only --network=none docker invocation for Phase 1 or 2."""
        self._validate_train_data_path(train_data, workspace_worktree)

        cmd: list[str] = [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--network=none",
            "-e",
            "PYTHONPATH=/workspace",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONUTF8=1",
            "-e",
            "PYTHONIOENCODING=utf-8",
            "-v",
            f"{workspace_worktree.resolve()}:/workspace:ro",
        ]

        if runner_module.startswith("eval_readonly."):
            eval_dir = self._resolve_eval_readonly_root(workspace_worktree)
            init_mount = (
                f"{(eval_dir / '__init__.py').resolve()}:/workspace/eval_readonly/__init__.py:ro"
            )
            baselines_mount = (
                f"{(eval_dir / 'baselines').resolve()}:/workspace/eval_readonly/baselines:ro"
            )
            cmd.extend(["-v", init_mount, "-v", baselines_mount])

        if phase == "train":
            phase1_out = (run_dir / "phase1_out").resolve()
            phase1_out.mkdir(parents=True, exist_ok=True)
            cmd.extend(["-v", f"{phase1_out}:/outputs"])

            container_args: list[str] = [
                "python",
                "-B",
                "-m",
                runner_module,
                "--phase",
                "train",
                "--expected-root",
                "/workspace",
                "--artifact-out",
                "/outputs/artifact",
            ]

            if train_data is not None:
                resolved_td = train_data.resolve()
                if resolved_td.is_dir():
                    cmd.extend(["-v", f"{resolved_td}:/train_data:ro"])
                    container_args.extend(["--train-data", "/train_data"])
                else:
                    cmd.extend(["-v", f"{resolved_td.parent}:/train_data:ro"])
                    container_args.extend(["--train-data", f"/train_data/{resolved_td.name}"])

            if slices_path is not None:
                resolved_slices = slices_path.resolve()
                if resolved_slices.is_dir():
                    cmd.extend(["-v", f"{resolved_slices}:/slices:ro"])
                    container_args.extend(["--slices", "/slices"])
                else:
                    cmd.extend(["-v", f"{resolved_slices.parent}:/slices:ro"])
                    container_args.extend(["--slices", f"/slices/{resolved_slices.name}"])

            if mock:
                container_args.append("--mock")

            cmd.append(docker_image)
            cmd.extend(container_args)
            return cmd

        artifact_dir = (run_dir / "phase1_out" / "artifact").resolve()
        phase2_out = (run_dir / "phase2_out").resolve()
        phase2_out.mkdir(parents=True, exist_ok=True)
        resolved_inputs = inputs_path.resolve()
        if "_truth" in resolved_inputs.name or "_truth" in inputs_path.name:
            raise ReadOnlyViolationError(
                f"Infer inputs_path cannot reference truth file: {inputs_path}"
            )

        raw_phase2_inputs = run_dir / "phase2_inputs"
        if raw_phase2_inputs.is_symlink():
            raise ReadOnlyViolationError(
                f"phase2_inputs staging directory cannot be a symlink: {raw_phase2_inputs}"
            )
        phase2_inputs = raw_phase2_inputs.resolve()
        phase2_inputs.mkdir(parents=True, exist_ok=True)
        for existing in list(phase2_inputs.iterdir()):
            if existing.is_symlink() or not existing.is_dir():
                existing.unlink()
            else:
                shutil.rmtree(existing)
        if resolved_inputs.is_file():
            shutil.copy2(resolved_inputs, phase2_inputs / resolved_inputs.name)

        cmd.extend(
            [
                "-v",
                f"{artifact_dir}:/artifact:ro",
                "-v",
                f"{phase2_inputs}:/inputs:ro",
                "-v",
                f"{phase2_out}:/outputs",
                docker_image,
                "python",
                "-B",
                "-m",
                runner_module,
                "--phase",
                "infer",
                "--expected-root",
                "/workspace",
                "--artifact-in",
                "/artifact",
                "--inputs",
                f"/inputs/{resolved_inputs.name}",
                "--output",
                "/outputs/predictions.jsonl",
            ]
        )
        if mock:
            cmd.append("--mock")
        return cmd

    def _write_telemetry(self, run_dir: Path, telemetry: HardwareTelemetry) -> None:
        telemetry_path = run_dir / "m16_telemetry.json"
        telemetry_path.write_text(
            telemetry.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def run_two_phase(
        self,
        *,
        runner_module: str,
        workspace_worktree: Path,
        run_dir: Path,
        inputs_path: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> tuple[HardwareTelemetry, Path]:
        """Execute Phase 1 train and Phase 2 infer in isolation and persist telemetry."""
        self._validate_train_data_path(train_data, workspace_worktree)

        run_dir.mkdir(parents=True, exist_ok=True)
        run_tmp = run_dir / "tmp"
        run_tmp.mkdir(parents=True, exist_ok=True)
        phase1_out = run_dir / "phase1_out"
        phase1_out.mkdir(parents=True, exist_ok=True)
        artifact_dir = phase1_out / "artifact"
        phase2_out = run_dir / "phase2_out"
        phase2_out.mkdir(parents=True, exist_ok=True)
        predictions_path = phase2_out / "predictions.jsonl"

        sample_count = _count_jsonl_samples(inputs_path)
        use_nvml = (self._config.runtime_profile == "live_gpu") and (not mock)

        if runner_module.startswith("eval_readonly."):
            expected_root = self._resolve_eval_readonly_root(workspace_worktree).parent.resolve()
        else:
            expected_root = workspace_worktree.resolve()

        env = build_sanitized_env(expected_root, run_tmp)

        if self._config.sandbox_mode == "docker":
            p1_cmd = self.build_docker_command(
                phase="train",
                runner_module=runner_module,
                workspace_worktree=workspace_worktree,
                run_dir=run_dir,
                inputs_path=inputs_path,
                train_data=train_data,
                slices_path=slices_path,
                mock=mock,
            )
        else:
            p1_cmd = [
                sys.executable,
                "-B",
                "-m",
                runner_module,
                "--phase",
                "train",
                "--expected-root",
                str(expected_root),
                "--artifact-out",
                str(artifact_dir),
            ]
            if train_data is not None:
                p1_cmd.extend(["--train-data", str(train_data.resolve())])
            if slices_path is not None:
                p1_cmd.extend(["--slices", str(slices_path.resolve())])
            if mock:
                p1_cmd.append("--mock")

        p1_tel = self._monitor.measure_subprocess(
            p1_cmd,
            cwd=expected_root,
            env=env,
            timeout_sec=self._config.sandbox_train_timeout_sec,
            poll_interval_sec=self._config.hardware_poll_interval_sec,
            sample_count=sample_count,
            use_nvml=use_nvml,
        )

        if p1_tel.exit_code != 0 or p1_tel.timed_out or p1_tel.oom:
            self._write_telemetry(run_dir, p1_tel)
            return p1_tel, predictions_path

        if self._config.sandbox_mode == "docker":
            p2_cmd = self.build_docker_command(
                phase="infer",
                runner_module=runner_module,
                workspace_worktree=workspace_worktree,
                run_dir=run_dir,
                inputs_path=inputs_path,
                mock=mock,
            )
        else:
            p2_cmd = [
                sys.executable,
                "-B",
                "-m",
                runner_module,
                "--phase",
                "infer",
                "--expected-root",
                str(expected_root),
                "--artifact-in",
                str(artifact_dir),
                "--inputs",
                str(inputs_path.resolve()),
                "--output",
                str(predictions_path),
            ]
            if mock:
                p2_cmd.append("--mock")

        p2_tel = self._monitor.measure_subprocess(
            p2_cmd,
            cwd=expected_root,
            env=env,
            timeout_sec=self._config.sandbox_infer_timeout_sec,
            poll_interval_sec=self._config.hardware_poll_interval_sec,
            sample_count=sample_count,
            use_nvml=use_nvml,
        )

        combined_tel = HardwareTelemetry(
            peak_vram_mb=max(p1_tel.peak_vram_mb, p2_tel.peak_vram_mb),
            vram_scope=p2_tel.vram_scope,
            elapsed_sec=p2_tel.elapsed_sec,
            effective_fps=p2_tel.effective_fps,
            exit_code=p2_tel.exit_code,
            timed_out=p2_tel.timed_out,
            oom=p1_tel.oom or p2_tel.oom,
            sample_count=sample_count,
        )
        self._write_telemetry(run_dir, combined_tel)
        return combined_tel, predictions_path


__all__ = [
    "SandboxRunner",
    "compute_eval_manifest",
    "verify_eval_manifest",
    "write_eval_manifest",
]
