"""L2 adapter for mounting and iteratively training external GitHub training repositories."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.interfaces.s6_runtime import HardwareMonitorProtocol
from src.contracts.redactor import contains_sensitive_data, redact_text
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.eval_report import HardwareTelemetry
from src.contracts.schemas.external_repo import (
    ExternalMetricsMapping,
    ExternalRepoMountSpec,
    ExternalTrainingMetrics,
    GenerationComparisonResult,
)
from src.contracts.schemas.hypothesis import FileEditProposal
from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env

_BOT_GIT_NAME: str = "rsi-bot"
_BOT_GIT_EMAIL: str = "rsi-bot@users.noreply.github.com"
_IGNORE_COPY_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        "__pycache__",
        ".venv",
        "node_modules",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "datasets",
        "outputs",
        "runs",
    }
)
_IGNORE_COPY_SUFFIXES: frozenset[str] = frozenset(
    {".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".bin", ".gguf", ".engine"}
)
_MD_START: str = "<!-- EVOLVE-BLOCK-START -->"
_MD_END: str = "<!-- EVOLVE-BLOCK-END -->"
_PY_START: str = "# EVOLVE-BLOCK-START"
_PY_END: str = "# EVOLVE-BLOCK-END"


def _nvml_available() -> bool:
    return importlib.util.find_spec("pynvml") is not None


def _run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
    )


def _git_stdout(cwd: Path, *args: str) -> str:
    return _run_git(cwd, *args, check=True).stdout.strip()


def _resolve_mount_path(raw_path: str, repo_root: Path) -> Path:
    candidate = Path(raw_path)
    return candidate if candidate.is_absolute() else (repo_root / candidate)


def _extract_number(
    raw: Mapping[str, object],
    key: str | None,
    *,
    allow_aux_fallback: bool = False,
) -> float | None:
    if not key:
        return None
    val: object = raw.get(key)
    if val is None and "." in key:
        cursor: object = raw
        for part in key.split("."):
            if isinstance(cursor, Mapping) and part in cursor:
                cursor = cursor[part]
            else:
                cursor = None
                break
        val = cursor
    if val is None and allow_aux_fallback:
        nested_aux = raw.get("aux_metrics")
        if isinstance(nested_aux, Mapping):
            val = nested_aux.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return float(val)


def _read_redacted_log_tail(log_path: Path, max_lines: int = 20) -> str:
    if not log_path.is_file():
        return ""
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    tail = "\n".join(lines[-max_lines:]).strip()
    if not tail:
        return ""
    return redact_text(tail)[:1200]


def _map_metrics_dict(
    raw: Mapping[str, object],
    mapping: ExternalMetricsMapping,
) -> ExternalTrainingMetrics:
    primary = _extract_number(raw, mapping.primary_score_key)
    if primary is None:
        raise ValueError(
            f"External metrics JSON missing numeric primary key {mapping.primary_score_key!r}"
        )
    train_loss = _extract_number(raw, mapping.train_loss_key)
    val_loss = _extract_number(raw, mapping.val_loss_key)
    fps = _extract_number(raw, mapping.effective_fps_key)
    vram = _extract_number(raw, mapping.peak_vram_mb_key)

    buckets: dict[str, int] = {}
    raw_buckets = raw.get(mapping.error_buckets_key)
    if isinstance(raw_buckets, Mapping):
        for k, v in raw_buckets.items():
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                buckets[str(k)] = v

    aux: dict[str, float] = {}
    for aux_key in mapping.aux_metric_keys:
        num = _extract_number(raw, aux_key, allow_aux_fallback=True)
        if num is not None:
            aux[aux_key] = num

    return ExternalTrainingMetrics(
        primary_score=primary,
        train_loss=train_loss,
        val_loss=val_loss,
        effective_fps=max(0.0, fps) if fps is not None else 0.0,
        peak_vram_mb=max(0.0, vram) if vram is not None else 0.0,
        error_buckets=buckets,
        aux_metrics=aux,
    )


def _replace_marker_block(
    original: str,
    new_body: str,
    start_marker: str,
    end_marker: str,
) -> str | None:
    lines = original.splitlines(keepends=True)
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker:
            start_idx = idx
        elif stripped == end_marker:
            end_idx = idx
    if start_idx is None or end_idx is None or start_idx >= end_idx:
        return None
    normalized = new_body if (not new_body or new_body.endswith("\n")) else f"{new_body}\n"
    return "".join(lines[:start_idx]) + normalized + "".join(lines[end_idx - 1 :])


def _format_entrypoint_argv(
    argv: Sequence[str],
    *,
    metrics_path: Path,
    worktree_dir: Path,
    run_dir: Path,
) -> list[str]:
    out: list[str] = []
    for token in argv:
        rendered = (
            token.replace("{metrics_path}", str(metrics_path))
            .replace("{worktree_dir}", str(worktree_dir))
            .replace("{run_dir}", str(run_dir))
        )
        out.append(rendered)
    return out


class ExternalRepoAdapter:
    """Manages isolated Git mirroring, training runs, and generational ratcheting."""

    def __init__(
        self,
        *,
        hardware_monitor: HardwareMonitorProtocol | None = None,
        train_timeout_sec: float = 120.0,
        poll_interval_sec: float = 0.1,
    ) -> None:
        self._monitor: HardwareMonitorProtocol = (
            hardware_monitor if hardware_monitor is not None else HardwareMonitor()
        )
        self._train_timeout_sec = train_timeout_sec
        self._poll_interval_sec = poll_interval_sec

    def _adapter_root(self, workspace_root: Path, repo_id: str) -> Path:
        return workspace_root / "external_repos" / repo_id

    def _mirror_dir(self, workspace_root: Path, repo_id: str) -> Path:
        return self._adapter_root(workspace_root, repo_id) / "mirror_repo"

    def _generations_dir(self, workspace_root: Path, repo_id: str) -> Path:
        return self._adapter_root(workspace_root, repo_id) / "generations"

    def _ensure_bot_identity(self, git_dir: Path) -> None:
        _run_git(git_dir, "config", "user.name", _BOT_GIT_NAME)
        _run_git(git_dir, "config", "user.email", _BOT_GIT_EMAIL)

    def validate_mount(
        self,
        spec: ExternalRepoMountSpec,
        repo_root: Path,
    ) -> tuple[bool, bool, tuple[str, ...]]:
        """Validate mount configuration and local filesystem availability."""
        issues: list[str] = []
        mount_path = _resolve_mount_path(spec.local_path, repo_root)
        eval_dir = (repo_root / "eval_readonly").resolve()
        resolved_mount = mount_path.resolve()

        if "eval_readonly" in mount_path.parts or (
            eval_dir.exists() and resolved_mount.is_relative_to(eval_dir)
        ):
            issues.append("local_path must not point inside eval_readonly")
            return False, False, tuple(issues)

        if spec.track_id == TrackId.TRACK_B and len(spec.mutable_axes) > 2:
            issues.append("Track B supports at most 2 training layers without prompt layer")

        if not mount_path.exists():
            issues.append(f"local_path does not exist yet: {spec.local_path}")
            return False, False, tuple(issues)

        if not mount_path.is_dir():
            issues.append(f"local_path is not a directory: {spec.local_path}")
            return False, False, tuple(issues)

        for axis in spec.mutable_axes:
            for rel_file in axis.mutable_files:
                target = mount_path / rel_file
                if not target.is_file():
                    issues.append(f"Missing mutable file for axis {axis.axis_id}: {rel_file}")

        return True, (len(issues) == 0), tuple(issues)

    def _copy_source_tree(self, src_root: Path, dst_root: Path) -> None:
        for item in src_root.iterdir():
            if item.name in _IGNORE_COPY_NAMES or item.is_symlink():
                continue
            dst_item = dst_root / item.name
            if item.is_dir():
                dst_item.mkdir(parents=True, exist_ok=True)
                self._copy_source_tree(item, dst_item)
            elif item.is_file():
                if item.suffix.lower() in _IGNORE_COPY_SUFFIXES:
                    continue
                dst_item.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dst_item)

    def _seed_mock_repo(self, spec: ExternalRepoMountSpec, mirror_dir: Path) -> None:
        for axis in spec.mutable_axes:
            for rel_file in axis.mutable_files:
                target = mirror_dir / rel_file
                target.parent.mkdir(parents=True, exist_ok=True)
                if rel_file.endswith(".md"):
                    content = (
                        f"# {spec.display_name} ({axis.axis_id})\n\n"
                        f"{_MD_START}\n"
                        "- Optimize task grounding and concise structured responses.\n"
                        f"{_MD_END}\n"
                    )
                else:
                    content = (
                        f'"""Mock training recipe for {spec.repo_id} ({axis.axis_id})."""\n\n'
                        f"{_PY_START}\n"
                        "LEARNING_RATE_SCALE = 0.50\n"
                        "WEIGHT_DECAY = 0.01\n"
                        f"{_PY_END}\n"
                    )
                target.write_text(content, encoding="utf-8", newline="\n")

    def init_or_mirror_repo(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        repo_root: Path,
    ) -> str:
        """Create or open an isolated Git mirror repo with refs/heads/baseline."""
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        gens_dir = self._generations_dir(workspace_root, spec.repo_id)
        gens_dir.mkdir(parents=True, exist_ok=True)

        if not (mirror_dir / ".git").exists():
            mirror_dir.mkdir(parents=True, exist_ok=True)
            _run_git(mirror_dir, "init")
            _run_git(mirror_dir, "checkout", "-B", "baseline")
            self._ensure_bot_identity(mirror_dir)
            mount_path = _resolve_mount_path(spec.local_path, repo_root)
            if mount_path.is_dir():
                self._copy_source_tree(mount_path, mirror_dir)
            else:
                self._seed_mock_repo(spec, mirror_dir)
            _run_git(mirror_dir, "add", "-A")
            _run_git(
                mirror_dir,
                "commit",
                "--allow-empty",
                "-m",
                f"mirror {spec.repo_id} baseline",
            )
        else:
            self._ensure_bot_identity(mirror_dir)
            if _run_git(
                mirror_dir, "show-ref", "--verify", "--quiet", "refs/heads/baseline", check=False
            ).returncode != 0:
                head_sha = _git_stdout(mirror_dir, "rev-parse", "HEAD")
                _run_git(mirror_dir, "update-ref", "refs/heads/baseline", head_sha)
        return _git_stdout(mirror_dir, "rev-parse", "refs/heads/baseline")

    def get_baseline_commit(self, spec: ExternalRepoMountSpec, workspace_root: Path) -> str:
        """Return the current refs/heads/baseline commit SHA for a mirrored repo."""
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        return _git_stdout(mirror_dir, "rev-parse", "refs/heads/baseline")

    def prepare_generation_worktree(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        generation: int,
        base_commit: str,
    ) -> Path:
        """Create or reset a detached worktree for a candidate training generation."""
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        gens_dir = self._generations_dir(workspace_root, spec.repo_id)
        gens_dir.mkdir(parents=True, exist_ok=True)
        wt_dir = gens_dir / f"gen-{generation}"
        verified_sha = _git_stdout(mirror_dir, "rev-parse", "--verify", f"{base_commit}^{{commit}}")

        if (wt_dir / ".git").exists():
            _run_git(wt_dir, "reset", "--hard", verified_sha)
            _run_git(wt_dir, "clean", "-fd")
        else:
            if wt_dir.exists():
                shutil.rmtree(wt_dir)
            _run_git(mirror_dir, "worktree", "prune")
            _run_git(mirror_dir, "worktree", "add", "--detach", str(wt_dir), verified_sha)
        return wt_dir

    def apply_file_edit(
        self,
        worktree_dir: Path,
        edit: FileEditProposal,
        allowed_files: Sequence[str],
    ) -> str:
        """Apply a whitelisted single-file edit inside worktree_dir and commit it."""
        if edit.target_file not in allowed_files:
            raise ReadOnlyViolationError(
                f"External edit target {edit.target_file!r} not in allowed_files"
            )
        posix = PurePosixPath(edit.target_file)
        if posix.is_absolute() or ".." in posix.parts or "eval_readonly" in posix.parts:
            raise ReadOnlyViolationError(f"Unsafe external target path: {edit.target_file!r}")
        if "\x00" in edit.evolve_block_content:
            raise ReadOnlyViolationError("Binary NUL byte forbidden in external edit payload")
        sensitive_hits = contains_sensitive_data(edit.evolve_block_content)
        if sensitive_hits:
            raise ReadOnlyViolationError(
                f"Blocked sensitive data in external edit: {sensitive_hits}"
            )

        target_path = (worktree_dir / posix.as_posix()).resolve()
        if not target_path.is_relative_to(worktree_dir.resolve()):
            raise ReadOnlyViolationError(f"Target escaped worktree: {edit.target_file!r}")
        if not target_path.is_file():
            raise FileNotFoundError(f"Target file not found in worktree: {edit.target_file!r}")

        original = target_path.read_text(encoding="utf-8")
        replaced: str | None = None
        if posix.as_posix().endswith(".md"):
            replaced = _replace_marker_block(
                original, edit.evolve_block_content, _MD_START, _MD_END
            )
        elif posix.as_posix().endswith(".py"):
            replaced = _replace_marker_block(
                original, edit.evolve_block_content, _PY_START, _PY_END
            )
        new_content = replaced if replaced is not None else edit.evolve_block_content
        if new_content and not new_content.endswith("\n"):
            new_content += "\n"

        backup_bytes = target_path.read_bytes()
        try:
            target_path.write_text(new_content, encoding="utf-8", newline="\n")
            _run_git(worktree_dir, "add", "--", posix.as_posix())
            self._ensure_bot_identity(worktree_dir)
            _run_git(
                worktree_dir,
                "commit",
                "--allow-empty",
                "-m",
                f"ext-edit: {posix.as_posix()}",
            )
            return _git_stdout(worktree_dir, "rev-parse", "HEAD")
        except Exception:
            target_path.write_bytes(backup_bytes)
            _run_git(worktree_dir, "checkout", "--", posix.as_posix(), check=False)
            raise

    def _compute_mock_metrics(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        metrics_path: Path,
    ) -> ExternalTrainingMetrics:
        hasher = hashlib.sha256()
        hasher.update(spec.repo_id.encode("utf-8"))
        for axis in spec.mutable_axes:
            for rel_file in sorted(axis.mutable_files):
                fpath = worktree_dir / rel_file
                if fpath.is_file():
                    hasher.update(rel_file.encode("utf-8"))
                    hasher.update(fpath.read_bytes())
        digest = hasher.digest()
        unit = float(int.from_bytes(digest[:4], "big")) / float(0xFFFFFFFF)
        primary = round(0.55 + 0.35 * unit, 6)
        train_loss = round(max(0.05, 1.0 - primary * 0.75), 6)
        val_loss = round(train_loss + 0.04, 6)
        payload: dict[str, object] = {
            spec.metrics_mapping.primary_score_key: primary,
            spec.metrics_mapping.train_loss_key: train_loss,
            spec.metrics_mapping.val_loss_key: val_loss,
            spec.metrics_mapping.effective_fps_key or "effective_fps": round(40.0 + 60.0 * unit, 2),
            spec.metrics_mapping.peak_vram_mb_key or "peak_vram_mb": 0.0,
            spec.metrics_mapping.error_buckets_key: {"hard_case": 1 if primary < 0.75 else 0},
        }
        metrics_path.parent.mkdir(parents=True, exist_ok=True)
        metrics_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return _map_metrics_dict(payload, spec.metrics_mapping)

    def run_training_entrypoint(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        run_dir: Path,
        *,
        mock: bool = False,
        workspace_root: Path | None = None,
    ) -> tuple[HardwareTelemetry, ExternalTrainingMetrics]:
        """Execute mounted repo training (and optional eval) entrypoint and parse metrics."""
        run_dir.mkdir(parents=True, exist_ok=True)
        run_tmp = run_dir / "tmp"
        run_tmp.mkdir(parents=True, exist_ok=True)
        log_path = run_dir / "train.log"
        metrics_path = (run_dir / spec.metrics_output_path).resolve()
        metrics_path.parent.mkdir(parents=True, exist_ok=True)

        if mock:
            metrics = self._compute_mock_metrics(spec, worktree_dir, metrics_path)
            telemetry = HardwareTelemetry(
                peak_vram_mb=metrics.peak_vram_mb,
                vram_scope="cpu_mock_zero",
                elapsed_sec=0.01,
                effective_fps=metrics.effective_fps,
                exit_code=0,
                timed_out=False,
                oom=False,
                sample_count=1,
            )
            return telemetry, metrics

        extra_env: dict[str, str] = {}
        if spec.shared_cache_subdirs:
            resolved_ws = workspace_root
            if resolved_ws is None and len(worktree_dir.parents) >= 4:
                resolved_ws = worktree_dir.parents[3]
            if resolved_ws is not None:
                cache_base = (resolved_ws / "cache").resolve()
                for env_key, rel_sub in spec.shared_cache_subdirs.items():
                    target_cache = (cache_base / rel_sub).resolve()
                    target_cache.mkdir(parents=True, exist_ok=True)
                    extra_env[env_key] = str(target_cache)

        env = build_sanitized_env(worktree_dir, run_tmp, extra_env=extra_env or None)
        timeout_sec = (
            spec.train_timeout_sec
            if spec.train_timeout_sec is not None
            else self._train_timeout_sec
        )
        train_cmd = _format_entrypoint_argv(
            spec.train_entrypoint,
            metrics_path=metrics_path,
            worktree_dir=worktree_dir,
            run_dir=run_dir,
        )
        telemetry = self._monitor.measure_subprocess(
            train_cmd,
            cwd=worktree_dir,
            env=env,
            timeout_sec=timeout_sec,
            poll_interval_sec=self._poll_interval_sec,
            sample_count=1,
            use_nvml=_nvml_available(),
            log_path=log_path,
        )
        if telemetry.exit_code != 0 or telemetry.timed_out or telemetry.oom:
            tail = _read_redacted_log_tail(log_path)
            tail_suffix = f"; log_tail={tail}" if tail else ""
            raise RuntimeError(
                f"External training entrypoint failed for {spec.repo_id!r} "
                f"(exit={telemetry.exit_code}, timed_out={telemetry.timed_out}, "
                f"oom={telemetry.oom}){tail_suffix}"
            )

        if spec.eval_entrypoint:
            eval_log_path = run_dir / "eval.log"
            eval_cmd = _format_entrypoint_argv(
                spec.eval_entrypoint,
                metrics_path=metrics_path,
                worktree_dir=worktree_dir,
                run_dir=run_dir,
            )
            eval_tel = self._monitor.measure_subprocess(
                eval_cmd,
                cwd=worktree_dir,
                env=env,
                timeout_sec=timeout_sec,
                poll_interval_sec=self._poll_interval_sec,
                sample_count=1,
                use_nvml=_nvml_available(),
                log_path=eval_log_path,
            )
            if eval_tel.exit_code != 0 or eval_tel.timed_out or eval_tel.oom:
                tail = _read_redacted_log_tail(eval_log_path)
                tail_suffix = f"; log_tail={tail}" if tail else ""
                raise RuntimeError(
                    f"External eval entrypoint failed for {spec.repo_id!r} "
                    f"(exit={eval_tel.exit_code}){tail_suffix}"
                )
            telemetry = HardwareTelemetry(
                peak_vram_mb=max(telemetry.peak_vram_mb, eval_tel.peak_vram_mb),
                vram_scope=eval_tel.vram_scope,
                elapsed_sec=telemetry.elapsed_sec + eval_tel.elapsed_sec,
                effective_fps=eval_tel.effective_fps,
                exit_code=eval_tel.exit_code,
                timed_out=False,
                oom=False,
                sample_count=eval_tel.sample_count,
            )

        if not metrics_path.is_file():
            fallback_path = worktree_dir / spec.metrics_output_path
            if fallback_path.is_file():
                metrics_path = fallback_path
            else:
                raise FileNotFoundError(
                    f"External repo {spec.repo_id!r} did not emit metrics file at {metrics_path}"
                )

        raw_obj = json.loads(metrics_path.read_text(encoding="utf-8"))
        if not isinstance(raw_obj, Mapping):
            raise ValueError(f"External metrics JSON must be an object: {metrics_path}")
        metrics = _map_metrics_dict({str(k): v for k, v in raw_obj.items()}, spec.metrics_mapping)
        return telemetry, metrics

    def compare_and_ratchet(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        *,
        generation: int,
        axis_id: str,
        candidate_commit: str,
        candidate_metrics: ExternalTrainingMetrics,
        baseline_metrics: ExternalTrainingMetrics,
        valid: bool,
    ) -> GenerationComparisonResult:
        """Compare candidate generation against baseline; promote iff objectively better."""
        higher_is_better = spec.metrics_mapping.higher_is_better
        raw_delta = candidate_metrics.primary_score - baseline_metrics.primary_score
        effective_delta = raw_delta if higher_is_better else -raw_delta

        better_tie = False
        if (
            abs(effective_delta) <= 1e-12
            and candidate_metrics.val_loss is not None
            and baseline_metrics.val_loss is not None
        ):
            better_tie = candidate_metrics.val_loss < baseline_metrics.val_loss

        promoted = valid and (effective_delta > 0.0 or better_tie)
        rolled_back = not promoted

        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        if promoted:
            verified_sha = _git_stdout(
                mirror_dir, "rev-parse", "--verify", f"{candidate_commit}^{{commit}}"
            )
            _run_git(mirror_dir, "update-ref", "refs/heads/baseline", verified_sha)
            reason = (
                f"Promoted generation {generation} ({axis_id}): "
                f"score {baseline_metrics.primary_score:.6f} -> "
                f"{candidate_metrics.primary_score:.6f} (delta={raw_delta:+.6f})"
            )
        else:
            if not valid:
                reason = f"Rolled back generation {generation} ({axis_id}): invalid candidate run"
            else:
                reason = (
                    f"Rolled back generation {generation} ({axis_id}): "
                    f"candidate {candidate_metrics.primary_score:.6f} did not beat baseline "
                    f"{baseline_metrics.primary_score:.6f} (delta={raw_delta:+.6f})"
                )

        return GenerationComparisonResult(
            generation=generation,
            repo_id=spec.repo_id,
            track_id=spec.track_id,
            axis_id=axis_id,
            baseline_score=baseline_metrics.primary_score,
            candidate_score=candidate_metrics.primary_score,
            score_delta=round(raw_delta, 6),
            promoted=promoted,
            rolled_back=rolled_back,
            commit_hash=candidate_commit,
            metrics=candidate_metrics,
            reason=reason,
        )


__all__ = ["ExternalRepoAdapter"]
