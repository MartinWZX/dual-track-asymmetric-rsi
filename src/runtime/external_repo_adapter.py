"""L2 adapter for mounting and iteratively training external GitHub training repositories."""

from __future__ import annotations

import ast
import contextlib
import csv
import hashlib
import importlib
import importlib.util
import io
import json
import math
import re
import shutil
import subprocess
import threading
import time
import tomllib
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

import yaml

from src.contracts.exceptions import (
    IntegrityViolationError,
    PatchValidationError,
    ReadOnlyViolationError,
    SandboxExecutionError,
)
from src.contracts.interfaces.s6_runtime import HardwareMonitorProtocol
from src.contracts.redactor import contains_sensitive_data, redact_text
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.eval_report import HardwareTelemetry
from src.contracts.schemas.external_repo import (
    ExternalMetricsMapping,
    ExternalRepoInspectionSummary,
    ExternalRepoMountSpec,
    ExternalTrainingMetrics,
    GenerationComparisonResult,
    HardCaseFeedbackItem,
    HardCaseFeedbackSummary,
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
_HASH_MARKER_SUFFIXES: frozenset[str] = frozenset(
    {".py", ".yaml", ".yml", ".toml", ".sh", ".cfg", ".ini", ".txt"}
)
_FORBIDDEN_README_TOKENS_RE = re.compile(
    r"(?i)\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"
)
_DEP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,40}")
_OOM_TEXT_RE = re.compile(
    r"(?i)(?:cuda out of memory|outofmemoryerror|out of memory|oom-kill|cublas_status_alloc_failed)"
)
_EXPORT_ARTIFACT_SUFFIXES: frozenset[str] = frozenset(
    {".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".bin", ".gguf", ".json", ".yaml", ".yml"}
)
_EGRESS_FORBIDDEN_TAIL_RE = re.compile(
    r"(?i)(?:\b(?:ground_truth|truth_path|expected_answer|raw_sample|sample_text|sample_id)\b"
    r"|_truth\.jsonl|eval_readonly[/\\]datasets[/\\]|data:image/[a-z0-9.+-]+;base64,)"
)
_FORBIDDEN_LICENSE_RE = re.compile(
    r"(?i)(?:^|\b)(?:a?gpl|lgpl|sspl|busl)(?:\b|[-_\d])"
)
_INTERPRETER_BASENAMES: frozenset[str] = frozenset(
    {"python", "python3", "uv", "bash", "sh", "env", "accelerate", "torchrun"}
)
_BOOL_INTERPRETER_FLAGS: frozenset[str] = frozenset(
    {"-B", "-u", "-O", "-OO", "-E", "-s", "-S", "-I", "-q", "-v"}
)
_PLACEHOLDER_TOKEN_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_SAFE_GIT_COMMIT_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_GIT_TIMEOUT_SEC: float = 60.0
_MIRROR_REPO_LOCKS_GUARD = threading.Lock()
_MIRROR_REPO_LOCKS: dict[Path, threading.RLock] = {}


def _get_mirror_repo_lock(mirror_dir: Path) -> threading.RLock:
    key = mirror_dir.resolve()
    with _MIRROR_REPO_LOCKS_GUARD:
        lock = _MIRROR_REPO_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _MIRROR_REPO_LOCKS[key] = lock
        return lock


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _has_symlink_component(path: Path, root: Path) -> bool:
    """Return True if path or any component between root and path is a symlink."""
    if path.is_symlink():
        return True
    try:
        rel_parts = path.relative_to(root).parts
    except ValueError:
        return path.parent.is_symlink()
    cursor = root
    for part in rel_parts:
        cursor = cursor / part
        if cursor.is_symlink():
            return True
    return False


def _resolve_entrypoint_script(argv: Sequence[str], base_dir: Path) -> Path | None:
    """Return the first local non-symlink .py/.sh script path referenced by argv."""
    base_resolved = base_dir.resolve()
    skip_next = False
    for token in argv:
        stripped = token.strip()
        if not stripped:
            continue
        if skip_next:
            skip_next = False
            continue
        if stripped.startswith("-"):
            if "=" not in stripped and stripped not in _BOOL_INTERPRETER_FLAGS:
                skip_next = True
            continue
        if stripped.startswith("{") and stripped.endswith("}"):
            continue
        name = Path(stripped).name.lower()
        if name in _INTERPRETER_BASENAMES or name.startswith("python3."):
            continue
        if not name.endswith((".py", ".sh")):
            continue
        cand = Path(stripped)
        full = cand if cand.is_absolute() else (base_dir / cand)
        if _has_symlink_component(full, base_dir):
            return None
        resolved = full.resolve()
        if resolved.is_relative_to(base_resolved) and resolved.is_file():
            return resolved
    return None


class ExternalTrainingFailure(SandboxExecutionError, RuntimeError):
    """Structured failure raised when an external training/eval run crashes or fails parsing."""

    def __init__(
        self,
        message: str,
        *,
        category: str,
        exit_code: int = -1,
        peak_vram_mb: float = 0.0,
        elapsed_sec: float = 0.0,
        redacted_log_tail: str = "",
        recovery_hint: str = "",
    ) -> None:
        super().__init__(message)
        self.category = category
        self.exit_code = exit_code
        self.peak_vram_mb = max(0.0, peak_vram_mb)
        self.elapsed_sec = max(0.0, elapsed_sec)
        self.redacted_log_tail = redacted_log_tail
        self.recovery_hint = recovery_hint


def _sanitize_egress_failure_tail(raw_tail: str, max_chars: int = 400) -> str:
    if not raw_tail:
        return ""
    cleaned = redact_text(raw_tail.replace("\x00", " "))
    cleaned = _EGRESS_FORBIDDEN_TAIL_RE.sub("[REDACTED]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_chars]


def _classify_training_failure(
    telemetry: HardwareTelemetry,
    log_tail: str,
) -> tuple[str, str]:
    if telemetry.oom or _OOM_TEXT_RE.search(log_tail):
        return (
            "oom",
            "Reduce batch_size, enable gradient_checkpointing/AMP(bf16/fp16), "
            "increase grad_accum_steps, or switch to PEFT(LoRA/QLoRA).",
        )
    if telemetry.timed_out:
        return (
            "timeout",
            "Reduce epochs/max_steps, tighten input resolution/context length, "
            "or lower data augmentation overhead.",
        )
    return (
        "nonzero_exit",
        "Inspect failure log tail and revert risky hyperparameter/architecture changes.",
    )


def _nvml_available() -> bool:
    """Return True only when pynvml is importable, initializes cleanly, and sees >=1 GPU."""
    if importlib.util.find_spec("pynvml") is None:
        return False
    try:
        nvml = importlib.import_module("pynvml")
    except Exception:
        return False
    init_fn = getattr(nvml, "nvmlInit", None)
    if not callable(init_fn):
        return False
    try:
        init_fn()
    except Exception:
        return False
    try:
        count_fn = getattr(nvml, "nvmlDeviceGetCount", None)
        if callable(count_fn):
            raw_count = count_fn()
            if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count <= 0:
                return False
        return True
    except Exception:
        return False
    finally:
        shutdown_fn = getattr(nvml, "nvmlShutdown", None)
        if callable(shutdown_fn):
            with contextlib.suppress(Exception):
                shutdown_fn()


def _run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "core.quotepath=false", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_GIT_TIMEOUT_SEC,
    )


def _git_stdout(cwd: Path, *args: str) -> str:
    return _run_git(cwd, *args, check=True).stdout.strip()


def _verify_commit_ref(git_dir: Path, commit_ref: str) -> str:
    if not _SAFE_GIT_COMMIT_RE.fullmatch(commit_ref):
        raise ReadOnlyViolationError(f"Invalid commit reference: {commit_ref!r}")
    return _git_stdout(
        git_dir, "rev-parse", "--verify", "--end-of-options", f"{commit_ref}^{{commit}}"
    )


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


def _extract_unit_float(
    raw: Mapping[str, object],
    key: str | None,
) -> float | None:
    val = _extract_number(raw, key, allow_aux_fallback=True)
    if val is None or not math.isfinite(val):
        return None
    if val < 0.0 or val > 1.0:
        return None
    return val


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
    elapsed = _extract_number(raw, "elapsed_sec")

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
        elapsed_sec=max(0.0, elapsed) if elapsed is not None else 0.0,
        format_compliance_rate=_extract_unit_float(raw, mapping.format_compliance_key),
        hallucination_rate=_extract_unit_float(raw, mapping.hallucination_rate_key),
        general_retention_score=_extract_unit_float(raw, mapping.general_retention_key),
        visual_grounding_acc=_extract_unit_float(raw, mapping.grounding_acc_metric),
        concept_presence_acc=_extract_unit_float(raw, mapping.concept_presence_acc_metric),
        retrieval_recall_at_k=_extract_unit_float(raw, mapping.retrieval_recall_at_k_metric),
        map_50=_extract_unit_float(raw, mapping.map50_key),
        map_50_95=_extract_unit_float(raw, mapping.map50_95_key),
        miou=_extract_unit_float(raw, mapping.miou_key),
        dice=_extract_unit_float(raw, mapping.dice_key),
        top1_accuracy=_extract_unit_float(raw, mapping.top1_acc_key),
        top5_accuracy=_extract_unit_float(raw, mapping.top5_acc_key),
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
    start_indices: list[int] = []
    end_indices: list[int] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker:
            start_indices.append(idx)
        elif stripped == end_marker:
            end_indices.append(idx)
    if not start_indices and not end_indices:
        return None
    if len(start_indices) != 1 or len(end_indices) != 1 or start_indices[0] >= end_indices[0]:
        raise ReadOnlyViolationError(
            "Malformed or duplicate EVOLVE-BLOCK markers; refusing full-file overwrite"
        )
    start_idx = start_indices[0]
    end_idx = end_indices[0]
    normalized = new_body if (not new_body or new_body.endswith("\n")) else f"{new_body}\n"
    return "".join(lines[:start_idx]) + normalized + "".join(lines[end_idx - 1 :])


def _detect_license_spdx(mount_path: Path) -> str:
    mount_resolved = mount_path.resolve()
    for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        lic_file = mount_path / name
        if _has_symlink_component(lic_file, mount_path):
            continue
        resolved = lic_file.resolve()
        if not resolved.is_relative_to(mount_resolved) or not resolved.is_file():
            continue
        header = resolved.read_text(encoding="utf-8", errors="replace")[:2000]
        low = header.lower()
        if "affero general public license" in low or "agpl" in low:
            return "AGPL-3.0"
        if "lesser general public license" in low or "lgpl" in low:
            return "LGPL-3.0"
        if "server side public license" in low or "sspl" in low:
            return "SSPL-1.0"
        if "business source license" in low or "busl" in low:
            return "BUSL-1.1"
        if "gnu general public license" in low:
            return "GPL-3.0"
        if "apache license" in low and "2.0" in low:
            return "Apache-2.0"
        if "mit license" in low or "permission is hereby granted, free of charge" in low:
            return "MIT"
        if "sam license" in low:
            return "SAM-License"
        if "bsd" in low:
            return "BSD-3-Clause"
    return "Unknown"


def _parse_dependency_hints(mount_path: Path) -> tuple[str, ...]:
    mount_resolved = mount_path.resolve()
    hints: list[str] = []
    priority_hints: list[str] = []
    seen: set[str] = set()

    def _push(token: str) -> None:
        cleaned = token.strip().lower().strip("\"'")
        if not cleaned or len(cleaned) < 2 or cleaned in seen:
            return
        seen.add(cleaned)
        if "ultralytics" in cleaned:
            priority_hints.append(cleaned)
        elif len(hints) < 30:
            hints.append(cleaned)

    req_file = mount_path / "requirements.txt"
    if not _has_symlink_component(req_file, mount_path):
        resolved_req = req_file.resolve()
        if resolved_req.is_relative_to(mount_resolved) and resolved_req.is_file():
            for raw in resolved_req.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()[:2000]:
                line = raw.strip()
                if not line or line.startswith(("#", "-")):
                    continue
                m = _DEP_NAME_RE.match(line)
                if m:
                    _push(m.group(0))

    pyproject = mount_path / "pyproject.toml"
    if not _has_symlink_component(pyproject, mount_path):
        resolved_pyp = pyproject.resolve()
        if resolved_pyp.is_relative_to(mount_resolved) and resolved_pyp.is_file():
            text = resolved_pyp.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r'name\s*=\s*["\']([A-Za-z0-9_.-]+)["\']', text):
                _push(m.group(1))
            for m in re.finditer(r'["\']([A-Za-z][A-Za-z0-9_.-]{1,40})(?:[<>=!~\[;])', text):
                _push(m.group(1))

    setup_cfg = mount_path / "setup.cfg"
    if not _has_symlink_component(setup_cfg, mount_path):
        resolved_cfg = setup_cfg.resolve()
        if resolved_cfg.is_relative_to(mount_resolved) and resolved_cfg.is_file():
            cfg_text = resolved_cfg.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(
                r"(?m)^\s*([A-Za-z][A-Za-z0-9_.-]{1,40})\s*(?:[<>=!~\[;]|$)",
                cfg_text,
            ):
                if "ultralytics" in m.group(1).lower():
                    _push(m.group(1))

    if priority_hints:
        merged = [*priority_hints, *hints]
        return tuple(merged[: max(30, len(priority_hints))])
    return tuple(hints)


def _sanitize_excerpt(raw: str, max_chars: int = 1200) -> str:
    clipped = raw[:max_chars]
    redacted = redact_text(clipped)
    redacted = re.sub(
        r"(?i)data:image/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]*",
        "[image]",
        redacted,
    )
    redacted = _FORBIDDEN_README_TOKENS_RE.sub("[term]", redacted)
    redacted = redacted.replace("_truth.jsonl", "[dataset]")
    redacted = redacted.replace("eval_readonly/datasets/", "[dataset]")
    return redacted.strip()


def _sanitize_readme_excerpt(mount_path: Path) -> str:
    mount_resolved = mount_path.resolve()
    for name in ("README.md", "README.rst", "README.txt"):
        readme = mount_path / name
        if _has_symlink_component(readme, mount_path):
            continue
        resolved = readme.resolve()
        if not resolved.is_relative_to(mount_resolved) or not resolved.is_file():
            continue
        raw = resolved.read_text(encoding="utf-8", errors="replace")[:2400]
        return _sanitize_excerpt(raw, max_chars=1200)
    return ""


def _sanitize_file_excerpt(
    file_path: Path,
    max_chars: int = 800,
    *,
    root: Path | None = None,
) -> str:
    if root is not None and _has_symlink_component(file_path, root):
        return ""
    if file_path.is_symlink():
        return ""
    try:
        resolved = file_path.resolve()
        if root is not None and not resolved.is_relative_to(root.resolve()):
            return ""
        raw = resolved.read_text(encoding="utf-8", errors="replace")[: max_chars * 2]
    except OSError:
        return ""
    return _sanitize_excerpt(raw, max_chars=max_chars)


def _parse_cli_entry_points(mount_path: Path) -> tuple[str, ...]:
    mount_resolved = mount_path.resolve()
    names: set[str] = set()
    pyproject = mount_path / "pyproject.toml"
    if not _has_symlink_component(pyproject, mount_path):
        resolved_pyp = pyproject.resolve()
        if resolved_pyp.is_relative_to(mount_resolved) and resolved_pyp.is_file():
            try:
                data = tomllib.loads(resolved_pyp.read_text(encoding="utf-8", errors="replace"))
            except (OSError, tomllib.TOMLDecodeError):
                data = {}
            project_tbl = data.get("project")
            if isinstance(project_tbl, Mapping):
                scripts_tbl = project_tbl.get("scripts")
                if isinstance(scripts_tbl, Mapping):
                    for key in scripts_tbl:
                        if isinstance(key, str) and key.strip():
                            names.add(key.strip())
    setup_cfg = mount_path / "setup.cfg"
    if not _has_symlink_component(setup_cfg, mount_path):
        resolved_cfg = setup_cfg.resolve()
        if resolved_cfg.is_relative_to(mount_resolved) and resolved_cfg.is_file():
            try:
                cfg_text = resolved_cfg.read_text(encoding="utf-8", errors="replace")
            except OSError:
                cfg_text = ""
            in_console = False
            for raw_line in cfg_text.splitlines():
                stripped = raw_line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    in_console = False
                    continue
                if stripped.startswith("console_scripts"):
                    in_console = True
                    continue
                if in_console and "=" in stripped:
                    ep = stripped.split("=", 1)[0].strip()
                    if ep and re.match(r"^[A-Za-z0-9_.-]+$", ep):
                        names.add(ep)
    return tuple(sorted(names)[:15])


def _coerce_float(val: object) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped:
            return None
        try:
            fval = float(stripped)
        except ValueError:
            return None
        return fval if math.isfinite(fval) else None
    return None


def _resolve_metrics_file(
    pattern: str,
    run_dir: Path,
    worktree_dir: Path,
    *,
    min_mtime_ns: int | None = None,
) -> Path:
    has_glob = any(ch in pattern for ch in ("*", "?", "["))
    if not has_glob:
        for base in (run_dir, worktree_dir):
            base_resolved = base.resolve()
            cand = base / pattern
            if _has_symlink_component(cand, base):
                continue
            resolved = cand.resolve()
            if not resolved.is_relative_to(base_resolved) or not resolved.is_file():
                continue
            if min_mtime_ns is not None and base == worktree_dir:
                try:
                    if resolved.stat().st_mtime_ns < min_mtime_ns:
                        continue
                except OSError:
                    continue
            return resolved
        raise FileNotFoundError(
            f"Metrics file not found for pattern {pattern!r} under {run_dir} or {worktree_dir}"
        )

    for base in (run_dir, worktree_dir):
        base_resolved = base.resolve()
        matches: list[tuple[int, str, Path]] = []
        for cand in base.glob(pattern):
            if _has_symlink_component(cand, base):
                continue
            resolved = cand.resolve()
            if not resolved.is_relative_to(base_resolved) or not resolved.is_file():
                continue
            try:
                mtime_ns = resolved.stat().st_mtime_ns
            except OSError:
                continue
            if min_mtime_ns is not None and base == worktree_dir and mtime_ns < min_mtime_ns:
                continue
            matches.append((mtime_ns, resolved.as_posix(), resolved))
        if matches:
            matches.sort(key=lambda item: (item[0], item[1]))
            return matches[-1][2]

    raise FileNotFoundError(
        f"No metrics file matched glob {pattern!r} under {run_dir} or {worktree_dir}"
    )


def _read_output_source_text(
    spec: ExternalRepoMountSpec,
    *,
    run_dir: Path,
    worktree_dir: Path,
    train_log_path: Path,
    eval_log_path: Path,
    min_mtime_ns: int | None = None,
) -> tuple[str, str]:
    source = spec.output_parser.source
    if source == "train_log":
        if not train_log_path.is_file():
            raise FileNotFoundError(
                f"External repo {spec.repo_id!r} missing train log at {train_log_path}"
            )
        return train_log_path.read_text(encoding="utf-8", errors="replace"), str(train_log_path)
    if source == "eval_log":
        target_log = eval_log_path if eval_log_path.is_file() else train_log_path
        if not target_log.is_file():
            raise FileNotFoundError(
                f"External repo {spec.repo_id!r} missing eval/train log at {target_log}"
            )
        return target_log.read_text(encoding="utf-8", errors="replace"), str(target_log)
    if source == "combined_logs":
        parts: list[str] = []
        for lp in (train_log_path, eval_log_path):
            if lp.is_file():
                parts.append(lp.read_text(encoding="utf-8", errors="replace"))
        if not parts:
            raise FileNotFoundError(
                f"External repo {spec.repo_id!r} produced neither train.log nor eval.log"
            )
        return "\n".join(parts), f"{train_log_path}+{eval_log_path}"

    metrics_file = _resolve_metrics_file(
        spec.metrics_output_path,
        run_dir,
        worktree_dir,
        min_mtime_ns=min_mtime_ns,
    )
    return metrics_file.read_text(encoding="utf-8", errors="replace"), str(metrics_file)


def _parse_external_metrics(
    spec: ExternalRepoMountSpec,
    *,
    run_dir: Path,
    worktree_dir: Path,
    train_log_path: Path,
    eval_log_path: Path,
    min_mtime_ns: int | None = None,
) -> ExternalTrainingMetrics:
    parser = spec.output_parser
    text, origin = _read_output_source_text(
        spec,
        run_dir=run_dir,
        worktree_dir=worktree_dir,
        train_log_path=train_log_path,
        eval_log_path=eval_log_path,
        min_mtime_ns=min_mtime_ns,
    )
    fmt = parser.format
    parsed: dict[str, object]

    if fmt == "json":
        raw_obj = json.loads(text)
        if not isinstance(raw_obj, Mapping):
            raise ValueError(f"External metrics JSON must be an object: {origin}")
        parsed = {str(k): v for k, v in raw_obj.items()}
    elif fmt == "jsonl_last":
        merged: dict[str, object] = {}
        count = 0
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row_obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(row_obj, Mapping):
                for k, v in row_obj.items():
                    merged[str(k)] = v
                count += 1
        if count == 0:
            raise ValueError(f"No valid JSON object lines found in JSONL output: {origin}")
        parsed = merged
    elif fmt == "csv_last_row":
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=parser.csv_delimiter)
            last_row: dict[str, str] | None = None
            for row in reader:
                cleaned_row = {
                    str(k).strip(): (v.strip() if isinstance(v, str) else "")
                    for k, v in row.items()
                    if k is not None
                }
                if any(val for val in cleaned_row.values()):
                    last_row = cleaned_row
        except csv.Error as exc:
            raise ValueError(f"Malformed CSV metrics output in {origin}: {exc}") from exc
        if last_row is None:
            raise ValueError(f"No non-empty data rows found in CSV output: {origin}")
        parsed = {}
        for k, v in last_row.items():
            num = _coerce_float(v)
            parsed[k] = num if num is not None else v
    elif fmt == "yaml":
        try:
            raw_yaml = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"Malformed YAML metrics output in {origin}: {exc}") from exc
        if not isinstance(raw_yaml, Mapping):
            raise ValueError(f"External metrics YAML must be a mapping: {origin}")
        parsed = {str(k): v for k, v in raw_yaml.items()}
    else:
        parsed = {}
        for key, pattern in parser.regex_patterns.items():
            vals: list[float] = []
            for match in re.finditer(pattern, text):
                num = _coerce_float(match.group(1))
                if num is not None:
                    vals.append(num)
            if not vals:
                continue
            if parser.aggregation == "max":
                parsed[key] = max(vals)
            elif parser.aggregation == "min":
                parsed[key] = min(vals)
            else:
                parsed[key] = vals[-1]

    return _map_metrics_dict(parsed, spec.metrics_mapping)


def _format_entrypoint_argv(
    argv: Sequence[str],
    *,
    metrics_path: Path,
    worktree_dir: Path,
    run_dir: Path,
    log_path: Path | None = None,
    dataset_dir: str | None = None,
    config_path: Path | None = None,
    seed: int | None = None,
    extra_placeholders: Mapping[str, str] | None = None,
) -> list[str]:
    substitutions: dict[str, str] = {
        "metrics_path": str(metrics_path),
        "worktree_dir": str(worktree_dir),
        "run_dir": str(run_dir),
    }
    if log_path is not None:
        substitutions["log_path"] = str(log_path)
    if dataset_dir is not None:
        substitutions["dataset_dir"] = dataset_dir
    if config_path is not None:
        substitutions["config_path"] = str(config_path)
    if seed is not None:
        substitutions["seed"] = str(seed)
    if extra_placeholders:
        for key, val in extra_placeholders.items():
            substitutions[key] = val

    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        return substitutions.get(name, match.group(0))

    return [_PLACEHOLDER_TOKEN_RE.sub(_sub, token) for token in argv]


_OOM_BATCH_KEYS: tuple[str, ...] = (
    "per_device_train_batch_size",
    "micro_batch_size",
    "batch_size",
    "batch",
)
_OOM_ACCUM_KEYS: tuple[str, ...] = (
    "gradient_accumulation_steps",
    "grad_accum_steps",
)
_OOM_PIXEL_KEYS: tuple[str, ...] = (
    "max_image_pixels",
    "max_pixels",
)
_OOM_RES_KEYS: tuple[str, ...] = (
    "image_size",
    "resolution",
    "imgsz",
)
_OOM_TEXT_SUFFIXES: frozenset[str] = frozenset({".py", ".yaml", ".yml", ".json"})


def _apply_local_oom_backoff(
    worktree_dir: Path,
    target_files: Sequence[str],
) -> list[str]:
    """Deterministically halve batch, double grad_accum, and tighten resolution in-place."""
    wt_resolved = worktree_dir.resolve()
    changes: list[str] = []

    def _transform_key(key: str, old_val: int) -> int:
        if key in _OOM_BATCH_KEYS:
            return max(1, old_val // 2) if old_val > 1 else old_val
        if key in _OOM_ACCUM_KEYS:
            return min(64, old_val * 2) if old_val < 64 else old_val
        if key in _OOM_PIXEL_KEYS:
            scaled = max(65536, int(old_val * 0.75))
            return scaled if scaled < old_val else old_val
        if key in _OOM_RES_KEYS:
            scaled = max(128, (int(old_val * 0.75) // 16) * 16)
            return scaled if scaled < old_val else old_val
        return old_val

    all_keys = (*_OOM_BATCH_KEYS, *_OOM_ACCUM_KEYS, *_OOM_PIXEL_KEYS, *_OOM_RES_KEYS)
    key_alt = "|".join(re.escape(k) for k in all_keys)
    # Strict word-boundary match: prevents matching eval_batch_size or substrings.
    kv_pattern = re.compile(
        rf"""(?<![A-Za-z0-9_])((?:["'](?:{key_alt})["']|(?:{key_alt}))\s*[:=]\s*)(\d+)\b"""
    )

    for rel_file in target_files:
        posix = PurePosixPath(rel_file)
        if posix.suffix.lower() not in _OOM_TEXT_SUFFIXES:
            continue
        if posix.is_absolute() or ".." in posix.parts:
            continue
        raw_candidate = worktree_dir / posix.as_posix()
        if _has_symlink_component(raw_candidate, worktree_dir):
            continue
        candidate = raw_candidate.resolve()
        if not candidate.is_relative_to(wt_resolved) or not candidate.is_file():
            continue
        original = candidate.read_text(encoding="utf-8")

        def _replacer(match: re.Match[str]) -> str:
            prefix = match.group(1)
            raw_num = match.group(2)
            key_match = re.search(rf"(?<![A-Za-z0-9_])({key_alt})(?![A-Za-z0-9_])", prefix)
            if key_match is None:
                return match.group(0)
            key_name = key_match.group(1)
            old_val = int(raw_num)
            new_val = _transform_key(key_name, old_val)
            if new_val != old_val:
                changes.append(f"{key_name}: {old_val}->{new_val}")
                return f"{prefix}{new_val}"
            return match.group(0)

        new_lines: list[str] = []
        is_hash_comment_lang = posix.suffix.lower() in {".py", ".yaml", ".yml"}
        for line in original.splitlines(keepends=True):
            stripped = line.lstrip()
            if stripped.startswith("#") or stripped.startswith("//"):
                new_lines.append(line)
                continue
            if is_hash_comment_lang and "#" in line:
                code_part, hash_sep, comment_part = line.partition("#")
                new_lines.append(kv_pattern.sub(_replacer, code_part) + hash_sep + comment_part)
            else:
                new_lines.append(kv_pattern.sub(_replacer, line))
        updated = "".join(new_lines)
        if updated != original:
            candidate.write_text(updated, encoding="utf-8", newline="\n")
    return changes


def _recommendation_for_bucket(bucket: str) -> str:
    low = bucket.lower()
    if any(tok in low for tok in ("small_object", "tiny", "small_obj")):
        return "Collect higher-resolution crops and tight bounding boxes/masks for small objects."
    if any(tok in low for tok in ("occlusion", "boundary", "overlap", "low_iou")):
        return "Prioritize human relabeling of occluded/overlapping boundaries and edge masks."
    if any(tok in low for tok in ("hallucinat", "grounding", "ungrounded")):
        return "Add verified negative/rejection examples and grounded visual Q&A annotations."
    if any(tok in low for tok in ("format", "json", "parse", "schema")):
        return "Add strictly formatted schema examples and normalize instruction/output delimiters."
    if any(tok in low for tok in ("concept", "presence", "phrase")):
        return "Normalize atomic noun phrases and add balanced negative concept-image pairs."
    if any(tok in low for tok in ("negation", "count", "spatial")):
        return "Collect targeted counterfactual samples covering negation, counting, and layout."
    if "oom" in low:
        return "Reduce batch size/image resolution or enable gradient checkpointing and PEFT."
    if "timeout" in low:
        return "Tighten epoch/step budget or profile slow data-loading workers."
    return f"Review high-confidence failures in '{bucket}' and collect targeted human annotations."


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
        cur_name = _run_git(git_dir, "config", "--local", "--get", "user.name", check=False)
        if cur_name.returncode != 0 or cur_name.stdout.strip() != _BOT_GIT_NAME:
            _run_git(git_dir, "config", "user.name", _BOT_GIT_NAME)
        cur_email = _run_git(git_dir, "config", "--local", "--get", "user.email", check=False)
        if cur_email.returncode != 0 or cur_email.stdout.strip() != _BOT_GIT_EMAIL:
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

        detected_license = _detect_license_spdx(mount_path)
        if _FORBIDDEN_LICENSE_RE.search(detected_license):
            issues.append(f"Forbidden copyleft license detected on disk: {detected_license}")

        dep_hints = _parse_dependency_hints(mount_path)
        if any("ultralytics" in dep.lower() for dep in dep_hints):
            issues.append(
                "Forbidden dependency 'ultralytics' detected (AGPL-3.0 policy)"
            )

        eval_base = mount_path
        if spec.input_contract.working_subdir:
            cand_base = (mount_path / spec.input_contract.working_subdir).resolve()
            if cand_base.is_relative_to(resolved_mount) and cand_base.is_dir():
                eval_base = cand_base

        protected_scripts: set[Path] = set()
        for ep in (spec.eval_entrypoint, spec.sealed_holdout_entrypoint):
            if ep:
                ep_script = _resolve_entrypoint_script(ep, eval_base)
                if ep_script is None and eval_base != mount_path:
                    ep_script = _resolve_entrypoint_script(ep, mount_path)
                if ep_script is not None:
                    protected_scripts.add(ep_script)

        for axis in spec.mutable_axes:
            for rel_file in axis.mutable_files:
                target = mount_path / rel_file
                if _has_symlink_component(target, mount_path):
                    issues.append(f"Mutable file must not be a symlink: {rel_file}")
                elif not target.is_file():
                    issues.append(f"Missing mutable file for axis {axis.axis_id}: {rel_file}")
                elif protected_scripts and target.resolve() in protected_scripts:
                    issues.append(
                        f"Mutable file {rel_file!r} overlaps read-only evaluation/holdout script"
                    )

        return True, (len(issues) == 0), tuple(issues)

    def inspect_repo_structure(
        self,
        local_path: str,
        repo_root: Path,
        *,
        github_url: str | None = None,
        repo_id_hint: str | None = None,
    ) -> ExternalRepoInspectionSummary:
        """Inspect a local training repo and return privacy-safe structural metadata."""
        mount_path = _resolve_mount_path(local_path, repo_root)
        eval_dir = (repo_root / "eval_readonly").resolve()
        resolved_mount = mount_path.resolve()
        if "eval_readonly" in mount_path.parts or (
            eval_dir.exists() and resolved_mount.is_relative_to(eval_dir)
        ):
            raise ReadOnlyViolationError("local_path must not point inside eval_readonly")
        if not mount_path.is_dir():
            raise FileNotFoundError(f"Repository directory does not exist: {local_path}")

        top_level: list[str] = []
        for item in sorted(mount_path.iterdir(), key=lambda p: p.name):
            if item.name in _IGNORE_COPY_NAMES or item.is_symlink():
                continue
            top_level.append(item.name)
            if len(top_level) >= 40:
                break

        train_cands: list[str] = []
        cfg_cands: list[str] = []
        recipe_files: list[str] = []
        stack: list[tuple[Path, int]] = [(mount_path, 0)]
        while stack:
            cur_dir, depth = stack.pop()
            if depth > 4:
                continue
            try:
                children = sorted(cur_dir.iterdir(), key=lambda p: p.name)
            except OSError:
                continue
            for entry in children:
                if entry.name in _IGNORE_COPY_NAMES or entry.is_symlink():
                    continue
                rel = entry.relative_to(mount_path).as_posix()
                if entry.is_dir():
                    if depth < 4:
                        stack.append((entry, depth + 1))
                    continue
                low_name = entry.name.lower()
                if (
                    depth <= 3
                    and len(train_cands) < 25
                    and low_name.endswith(".py")
                    and (
                        low_name == "rsi_run.py"
                        or low_name == "main.py"
                        or low_name.startswith(("train", "finetune", "run_"))
                    )
                ):
                    train_cands.append(rel)
                if (
                    len(cfg_cands) < 25
                    and low_name.endswith((".yaml", ".yml"))
                    and (
                        any(
                            seg in rel.lower()
                            for seg in ("configs/", "cfg/", "conf/", "examples/")
                        )
                        or (depth <= 1 and low_name.startswith(("config", "train", "default")))
                    )
                ):
                    cfg_cands.append(rel)
                if (
                    len(recipe_files) < 20
                    and rel.startswith(("rsi_recipes/", "recipes/", "prompts/"))
                    and low_name.endswith((".py", ".md", ".yaml", ".yml", ".json"))
                ):
                    recipe_files.append(rel)

        sorted_train_cands = sorted(train_cands)
        sorted_cfg_cands = sorted(cfg_cands)
        preferred_scripts = sorted(
            sorted_train_cands,
            key=lambda rel: (
                0 if rel.endswith("rsi_run.py") else 1,
                0 if Path(rel).name.lower().startswith("train") else 1,
                rel,
            ),
        )
        entry_excerpts: dict[str, str] = {}
        for rel in preferred_scripts[:2]:
            excerpt = _sanitize_file_excerpt(mount_path / rel, max_chars=800, root=mount_path)
            if excerpt:
                entry_excerpts[rel] = excerpt

        config_excerpts: dict[str, str] = {}
        for rel in sorted_cfg_cands[:2]:
            excerpt = _sanitize_file_excerpt(mount_path / rel, max_chars=800, root=mount_path)
            if excerpt:
                config_excerpts[rel] = excerpt

        raw_id = repo_id_hint or mount_path.name.lower()
        safe_id = re.sub(r"[^a-z0-9_-]+", "_", raw_id).strip("_-") or "external_repo"
        return ExternalRepoInspectionSummary(
            repo_id_hint=safe_id,
            local_path=local_path,
            github_url=github_url,
            top_level_entries=tuple(top_level),
            cli_entry_points=_parse_cli_entry_points(mount_path),
            training_candidates=tuple(sorted_train_cands),
            config_candidates=tuple(sorted_cfg_cands),
            entry_script_excerpts=entry_excerpts,
            config_excerpts=config_excerpts,
            dependency_hints=_parse_dependency_hints(mount_path),
            detected_license=_detect_license_spdx(mount_path),
            readme_excerpt=_sanitize_readme_excerpt(mount_path),
            existing_recipe_files=tuple(sorted(recipe_files)),
        )

    def codify_repo_pipeline(
        self,
        spec: ExternalRepoMountSpec,
        repo_root: Path,
        *,
        scaffold_missing_recipes: bool = True,
    ) -> tuple[ExternalRepoMountSpec, tuple[str, ...]]:
        """Validate policy first, scaffold missing EVOLVE-BLOCK files, and lock SHA-256."""
        mount_path = _resolve_mount_path(spec.local_path, repo_root)
        eval_dir = (repo_root / "eval_readonly").resolve()
        resolved_mount = mount_path.resolve()
        if "eval_readonly" in mount_path.parts or (
            eval_dir.exists() and resolved_mount.is_relative_to(eval_dir)
        ):
            raise ReadOnlyViolationError("local_path must not point inside eval_readonly")
        if not mount_path.is_dir():
            raise FileNotFoundError(f"Repository directory does not exist: {spec.local_path}")

        # Pre-flight license/dependency/overlap check BEFORE writing any scaffold file to disk.
        detected_license = _detect_license_spdx(mount_path)
        if _FORBIDDEN_LICENSE_RE.search(detected_license):
            raise ReadOnlyViolationError(
                f"Forbidden copyleft license detected on disk: {detected_license}"
            )
        dep_hints = _parse_dependency_hints(mount_path)
        if any("ultralytics" in dep.lower() for dep in dep_hints):
            raise ReadOnlyViolationError(
                "Forbidden dependency 'ultralytics' detected (AGPL-3.0 policy)"
            )

        eval_base = mount_path
        if spec.input_contract.working_subdir:
            cand_base = (mount_path / spec.input_contract.working_subdir).resolve()
            if cand_base.is_relative_to(resolved_mount) and cand_base.is_dir():
                eval_base = cand_base

        protected_scripts: set[Path] = set()
        for ep in (spec.eval_entrypoint, spec.sealed_holdout_entrypoint):
            if ep:
                ep_script = _resolve_entrypoint_script(ep, eval_base)
                if ep_script is None and eval_base != mount_path:
                    ep_script = _resolve_entrypoint_script(ep, mount_path)
                if ep_script is not None:
                    protected_scripts.add(ep_script)

        created_files: list[str] = []
        if scaffold_missing_recipes:
            for axis in spec.mutable_axes:
                for rel_file in axis.mutable_files:
                    raw_target = mount_path / rel_file
                    if _has_symlink_component(raw_target, mount_path):
                        raise ReadOnlyViolationError(
                            f"Recipe file must not be or traverse a symlink: {rel_file!r}"
                        )
                    target = raw_target.resolve()
                    if not target.is_relative_to(resolved_mount):
                        raise ReadOnlyViolationError(
                            f"Recipe file escapes repository root: {rel_file!r}"
                        )
                    if protected_scripts and target in protected_scripts:
                        raise ReadOnlyViolationError(
                            f"Recipe file {rel_file!r} overlaps read-only eval/holdout script"
                        )
                    if target.is_file():
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if rel_file.endswith(".md"):
                        content = (
                            f"# {spec.display_name} ({axis.axis_id})\n\n"
                            f"{_MD_START}\n"
                            "- Return concise, well-structured outputs matching the task schema.\n"
                            f"{_MD_END}\n"
                        )
                    elif rel_file.endswith((".yaml", ".yml")):
                        content = (
                            f"# Codified EVOLVE-BLOCK config for {spec.repo_id} "
                            f"({axis.axis_id})\n"
                            f"{_PY_START}\n"
                            "learning_rate: 0.001\n"
                            "batch_size: 4\n"
                            "epochs: 3\n"
                            f"{_PY_END}\n"
                        )
                    elif rel_file.endswith(".json"):
                        content = (
                            json.dumps(
                                {"learning_rate": 0.001, "batch_size": 4, "epochs": 3},
                                indent=2,
                            )
                            + "\n"
                        )
                    else:
                        var_name = re.sub(r"[^A-Z0-9]+", "_", axis.axis_id.upper()).strip("_")
                        if not var_name or not var_name[0].isalpha():
                            var_name = f"AXIS_{var_name or 'RECIPE'}"
                        content = (
                            f'"""Codified EVOLVE-BLOCK recipe for {spec.repo_id} '
                            f'({axis.axis_id})."""\n\n'
                            f"{_PY_START}\n"
                            f"{var_name} = {{\n"
                            '    "learning_rate": 0.001,\n'
                            '    "batch_size": 4,\n'
                            '    "epochs": 3,\n'
                            "}\n"
                            f"{_PY_END}\n"
                        )
                    target.write_text(content, encoding="utf-8", newline="\n")
                    created_files.append(rel_file)

        _mounted, valid, issues = self.validate_mount(spec, repo_root)
        if not valid:
            raise ValueError(
                f"Cannot codify repo {spec.repo_id!r}; mount validation failed: {list(issues)}"
            )

        if spec.eval_entrypoint and spec.eval_script_sha256 is None:
            eval_script = _resolve_entrypoint_script(spec.eval_entrypoint, eval_base)
            if eval_script is None and eval_base != mount_path:
                eval_script = _resolve_entrypoint_script(spec.eval_entrypoint, mount_path)
            if (
                eval_script is not None
                and not _has_symlink_component(eval_script, mount_path)
                and eval_script.is_file()
            ):
                spec = spec.model_copy(
                    update={"eval_script_sha256": _sha256_file(eval_script)}
                )

        profile_sha = spec.compute_profile_sha256()
        locked_spec = spec.model_copy(
            update={
                "pipeline_status": "codified_locked",
                "codified_profile_sha256": profile_sha,
            }
        )
        return locked_spec, tuple(created_files)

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
                elif rel_file.endswith((".yaml", ".yml")):
                    content = (
                        f"# Mock config for {spec.repo_id} ({axis.axis_id})\n"
                        f"{_PY_START}\n"
                        "learning_rate_scale: 0.50\n"
                        "weight_decay: 0.01\n"
                        f"{_PY_END}\n"
                    )
                elif rel_file.endswith(".json"):
                    content = (
                        json.dumps({"learning_rate_scale": 0.50, "weight_decay": 0.01}, indent=2)
                        + "\n"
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
        *,
        allow_mock_seed: bool = True,
    ) -> str:
        """Create or open an isolated Git mirror repo with refs/heads/baseline."""
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        gens_dir = self._generations_dir(workspace_root, spec.repo_id)
        with _get_mirror_repo_lock(mirror_dir):
            gens_dir.mkdir(parents=True, exist_ok=True)

            if not (mirror_dir / ".git").exists():
                mount_path = _resolve_mount_path(spec.local_path, repo_root)
                if not mount_path.is_dir() and not allow_mock_seed:
                    raise FileNotFoundError(
                        f"External repository local_path does not exist: {spec.local_path}"
                    )
                mirror_dir.mkdir(parents=True, exist_ok=True)
                _run_git(mirror_dir, "init")
                _run_git(mirror_dir, "checkout", "-B", "baseline")
                self._ensure_bot_identity(mirror_dir)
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
                    mirror_dir,
                    "show-ref",
                    "--verify",
                    "--quiet",
                    "refs/heads/baseline",
                    check=False,
                ).returncode != 0:
                    head_sha = _git_stdout(mirror_dir, "rev-parse", "HEAD")
                    _run_git(mirror_dir, "update-ref", "refs/heads/baseline", head_sha)
            return _git_stdout(mirror_dir, "rev-parse", "refs/heads/baseline")

    def get_baseline_commit(self, spec: ExternalRepoMountSpec, workspace_root: Path) -> str:
        """Return the current refs/heads/baseline commit SHA for a mirrored repo."""
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        with _get_mirror_repo_lock(mirror_dir):
            return _git_stdout(mirror_dir, "rev-parse", "refs/heads/baseline")

    def _create_ephemeral_worktree(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        prefix: str,
        base_commit: str,
    ) -> Path:
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        gens_dir = self._generations_dir(workspace_root, spec.repo_id)
        with _get_mirror_repo_lock(mirror_dir):
            gens_dir.mkdir(parents=True, exist_ok=True)
            wt_dir = gens_dir / f"{prefix}-{uuid.uuid4().hex[:10]}"
            verified_sha = _verify_commit_ref(mirror_dir, base_commit)
            _run_git(mirror_dir, "worktree", "prune")
            _run_git(mirror_dir, "worktree", "add", "--detach", str(wt_dir), verified_sha)
            return wt_dir

    def _remove_ephemeral_worktree(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        wt_dir: Path,
    ) -> None:
        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        with _get_mirror_repo_lock(mirror_dir):
            with contextlib.suppress(Exception):
                _run_git(mirror_dir, "worktree", "remove", "--force", str(wt_dir), check=False)
            if wt_dir.exists():
                shutil.rmtree(wt_dir, ignore_errors=True)
            with contextlib.suppress(Exception):
                _run_git(mirror_dir, "worktree", "prune", check=False)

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
        with _get_mirror_repo_lock(mirror_dir):
            gens_dir.mkdir(parents=True, exist_ok=True)
            wt_dir = gens_dir / f"gen-{generation}"
            verified_sha = _verify_commit_ref(mirror_dir, base_commit)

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

        raw_target = worktree_dir / posix.as_posix()
        if _has_symlink_component(raw_target, worktree_dir):
            raise ReadOnlyViolationError(
                f"Target file must not be or traverse a symlink: {edit.target_file!r}"
            )
        target_path = raw_target.resolve()
        if not target_path.is_relative_to(worktree_dir.resolve()):
            raise ReadOnlyViolationError(f"Target escaped worktree: {edit.target_file!r}")
        if not target_path.is_file():
            raise FileNotFoundError(f"Target file not found in worktree: {edit.target_file!r}")

        original = target_path.read_text(encoding="utf-8")
        replaced: str | None = None
        posix_str = posix.as_posix()
        suffix = posix.suffix.lower()
        if posix_str.endswith(".md"):
            replaced = _replace_marker_block(
                original, edit.evolve_block_content, _MD_START, _MD_END
            )
        elif suffix in _HASH_MARKER_SUFFIXES:
            replaced = _replace_marker_block(
                original, edit.evolve_block_content, _PY_START, _PY_END
            )
        new_content = replaced if replaced is not None else edit.evolve_block_content
        if new_content and not new_content.endswith("\n"):
            new_content += "\n"

        if suffix == ".py":
            try:
                ast.parse(new_content, filename=posix_str)
            except SyntaxError as exc:
                raise PatchValidationError(
                    f"Python syntax error in external edit {posix_str} at line {exc.lineno}: "
                    f"{exc.msg}"
                ) from exc
        elif suffix in {".yaml", ".yml"}:
            try:
                yaml.safe_load(new_content)
            except yaml.YAMLError as exc:
                raise PatchValidationError(
                    f"YAML syntax error in external edit {posix_str}: {exc}"
                ) from exc
        elif suffix == ".json":
            try:
                json.loads(new_content)
            except json.JSONDecodeError as exc:
                raise PatchValidationError(
                    f"JSON syntax error in external edit {posix_str} at line {exc.lineno}: "
                    f"{exc.msg}"
                ) from exc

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
            _run_git(worktree_dir, "reset", "HEAD", "--", posix.as_posix(), check=False)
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

    def _prepare_runtime_context(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        run_dir: Path,
        *,
        workspace_root: Path | None = None,
        repo_root: Path | None = None,
        seed: int | None = None,
    ) -> tuple[Path, Path, dict[str, str], str | None, Path | None, float]:
        run_tmp = run_dir / "tmp"
        run_tmp.mkdir(parents=True, exist_ok=True)
        extra_env: dict[str, str] = dict(spec.input_contract.env_overrides)
        if seed is not None:
            extra_env["RSI_SEED"] = str(seed)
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

        effective_cwd = worktree_dir
        if spec.input_contract.working_subdir:
            wt_resolved = worktree_dir.resolve()
            cand_cwd = (worktree_dir / spec.input_contract.working_subdir).resolve()
            if not cand_cwd.is_relative_to(wt_resolved):
                raise ReadOnlyViolationError(
                    f"working_subdir escapes worktree: {spec.input_contract.working_subdir!r}"
                )
            if not cand_cwd.is_dir():
                raise FileNotFoundError(
                    f"working_subdir does not exist in worktree: "
                    f"{spec.input_contract.working_subdir!r}"
                )
            effective_cwd = cand_cwd

        dataset_dir_str: str | None = None
        if spec.input_contract.dataset_dir:
            raw_ds = Path(spec.input_contract.dataset_dir)
            if not raw_ds.is_absolute() and repo_root is not None:
                dataset_dir_str = str((repo_root / raw_ds).resolve())
            else:
                dataset_dir_str = spec.input_contract.dataset_dir

        config_path_resolved: Path | None = None
        if spec.input_contract.config_path:
            config_path_resolved = (worktree_dir / spec.input_contract.config_path).resolve()

        env = build_sanitized_env(worktree_dir, run_tmp, extra_env=extra_env or None)
        timeout_sec = (
            spec.train_timeout_sec
            if spec.train_timeout_sec is not None
            else self._train_timeout_sec
        )
        return effective_cwd, run_tmp, env, dataset_dir_str, config_path_resolved, timeout_sec

    def run_smoke_check(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        run_dir: Path,
        *,
        mock: bool = False,
        workspace_root: Path | None = None,
        repo_root: Path | None = None,
        seed: int | None = None,
    ) -> bool:
        """Execute optional pre-flight smoke dry-run before committing to full training."""
        if mock or not spec.smoke_entrypoint:
            return True
        run_dir.mkdir(parents=True, exist_ok=True)
        smoke_log_path = run_dir / "smoke.log"
        has_glob = any(ch in spec.metrics_output_path for ch in ("*", "?", "["))
        metrics_path = (
            (run_dir / "metrics.json").resolve()
            if has_glob
            else (run_dir / spec.metrics_output_path).resolve()
        )
        metrics_path.parent.mkdir(parents=True, exist_ok=True)

        effective_cwd, _run_tmp, env, dataset_dir_str, config_path_resolved, train_timeout = (
            self._prepare_runtime_context(
                spec,
                worktree_dir,
                run_dir,
                workspace_root=workspace_root,
                repo_root=repo_root,
                seed=seed,
            )
        )
        smoke_timeout = (
            spec.smoke_timeout_sec
            if spec.smoke_timeout_sec is not None
            else min(30.0, train_timeout)
        )
        smoke_cmd = _format_entrypoint_argv(
            spec.smoke_entrypoint,
            metrics_path=metrics_path,
            worktree_dir=worktree_dir,
            run_dir=run_dir,
            log_path=smoke_log_path,
            dataset_dir=dataset_dir_str,
            config_path=config_path_resolved,
            seed=seed,
            extra_placeholders=spec.input_contract.extra_placeholders or None,
        )
        telemetry = self._monitor.measure_subprocess(
            smoke_cmd,
            cwd=effective_cwd,
            env=env,
            timeout_sec=smoke_timeout,
            poll_interval_sec=self._poll_interval_sec,
            sample_count=0,
            use_nvml=_nvml_available(),
            log_path=smoke_log_path,
        )
        if telemetry.exit_code != 0 or telemetry.timed_out or telemetry.oom:
            raw_tail = _read_redacted_log_tail(smoke_log_path)
            safe_tail = _sanitize_egress_failure_tail(raw_tail)
            category, hint = _classify_training_failure(telemetry, raw_tail)
            if category == "nonzero_exit":
                category = "smoke_failed"
                hint = (
                    "Fix config/data/import error flagged during smoke dry-run before full "
                    "training."
                )
            tail_suffix = f"; log_tail={safe_tail}" if safe_tail else ""
            raise ExternalTrainingFailure(
                f"Smoke dry-run failed for {spec.repo_id!r} "
                f"(category={category}, exit={telemetry.exit_code}, "
                f"timed_out={telemetry.timed_out}, oom={telemetry.oom}){tail_suffix}",
                category=category,
                exit_code=telemetry.exit_code,
                peak_vram_mb=telemetry.peak_vram_mb,
                elapsed_sec=telemetry.elapsed_sec,
                redacted_log_tail=safe_tail,
                recovery_hint=hint,
            )
        return True

    def run_training_entrypoint(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        run_dir: Path,
        *,
        mock: bool = False,
        workspace_root: Path | None = None,
        repo_root: Path | None = None,
        seed: int | None = None,
        run_smoke: bool = True,
    ) -> tuple[HardwareTelemetry, ExternalTrainingMetrics]:
        """Execute mounted repo smoke (optional), training, and eval entrypoints."""
        run_dir.mkdir(parents=True, exist_ok=True)
        log_path = run_dir / "train.log"
        eval_log_path = run_dir / "eval.log"
        has_glob = any(ch in spec.metrics_output_path for ch in ("*", "?", "["))
        metrics_path = (
            (run_dir / "metrics.json").resolve()
            if has_glob
            else (run_dir / spec.metrics_output_path).resolve()
        )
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

        if run_smoke and spec.smoke_entrypoint:
            self.run_smoke_check(
                spec,
                worktree_dir,
                run_dir,
                mock=False,
                workspace_root=workspace_root,
                repo_root=repo_root,
                seed=seed,
            )

        effective_cwd, _run_tmp, env, dataset_dir_str, config_path_resolved, timeout_sec = (
            self._prepare_runtime_context(
                spec,
                worktree_dir,
                run_dir,
                workspace_root=workspace_root,
                repo_root=repo_root,
                seed=seed,
            )
        )
        train_cmd = _format_entrypoint_argv(
            spec.train_entrypoint,
            metrics_path=metrics_path,
            worktree_dir=worktree_dir,
            run_dir=run_dir,
            log_path=log_path,
            dataset_dir=dataset_dir_str,
            config_path=config_path_resolved,
            seed=seed,
            extra_placeholders=spec.input_contract.extra_placeholders or None,
        )
        run_start_ns = time.time_ns() - 5_000_000
        telemetry = self._monitor.measure_subprocess(
            train_cmd,
            cwd=effective_cwd,
            env=env,
            timeout_sec=timeout_sec,
            poll_interval_sec=self._poll_interval_sec,
            sample_count=0,
            use_nvml=_nvml_available(),
            log_path=log_path,
        )
        if telemetry.exit_code != 0 or telemetry.timed_out or telemetry.oom:
            raw_tail = _read_redacted_log_tail(log_path)
            safe_tail = _sanitize_egress_failure_tail(raw_tail)
            category, hint = _classify_training_failure(telemetry, raw_tail)
            tail_suffix = f"; log_tail={safe_tail}" if safe_tail else ""
            raise ExternalTrainingFailure(
                f"External training entrypoint failed for {spec.repo_id!r} "
                f"(category={category}, exit={telemetry.exit_code}, "
                f"timed_out={telemetry.timed_out}, oom={telemetry.oom}){tail_suffix}",
                category=category,
                exit_code=telemetry.exit_code,
                peak_vram_mb=telemetry.peak_vram_mb,
                elapsed_sec=telemetry.elapsed_sec,
                redacted_log_tail=safe_tail,
                recovery_hint=hint,
            )

        if spec.eval_entrypoint:
            if spec.eval_script_sha256 is not None:
                eval_script = _resolve_entrypoint_script(spec.eval_entrypoint, effective_cwd)
                if eval_script is None and effective_cwd != worktree_dir:
                    eval_script = _resolve_entrypoint_script(spec.eval_entrypoint, worktree_dir)
                if (
                    eval_script is None
                    or _has_symlink_component(eval_script, worktree_dir)
                    or not eval_script.is_file()
                    or _sha256_file(eval_script) != spec.eval_script_sha256
                ):
                    raise IntegrityViolationError(
                        f"Eval script SHA-256 verification failed for {spec.repo_id!r}"
                    )
            eval_cmd = _format_entrypoint_argv(
                spec.eval_entrypoint,
                metrics_path=metrics_path,
                worktree_dir=worktree_dir,
                run_dir=run_dir,
                log_path=eval_log_path,
                dataset_dir=dataset_dir_str,
                config_path=config_path_resolved,
                seed=seed,
                extra_placeholders=spec.input_contract.extra_placeholders or None,
            )
            eval_tel = self._monitor.measure_subprocess(
                eval_cmd,
                cwd=effective_cwd,
                env=env,
                timeout_sec=timeout_sec,
                poll_interval_sec=self._poll_interval_sec,
                sample_count=0,
                use_nvml=_nvml_available(),
                log_path=eval_log_path,
            )
            if eval_tel.exit_code != 0 or eval_tel.timed_out or eval_tel.oom:
                raw_tail = _read_redacted_log_tail(eval_log_path)
                safe_tail = _sanitize_egress_failure_tail(raw_tail)
                category, hint = _classify_training_failure(eval_tel, raw_tail)
                tail_suffix = f"; log_tail={safe_tail}" if safe_tail else ""
                raise ExternalTrainingFailure(
                    f"External eval entrypoint failed for {spec.repo_id!r} "
                    f"(category={category}, exit={eval_tel.exit_code}){tail_suffix}",
                    category=category,
                    exit_code=eval_tel.exit_code,
                    peak_vram_mb=max(telemetry.peak_vram_mb, eval_tel.peak_vram_mb),
                    elapsed_sec=telemetry.elapsed_sec + eval_tel.elapsed_sec,
                    redacted_log_tail=safe_tail,
                    recovery_hint=hint,
                )
            combined_scope = (
                telemetry.vram_scope
                if telemetry.peak_vram_mb > eval_tel.peak_vram_mb
                else eval_tel.vram_scope
            )
            telemetry = HardwareTelemetry(
                peak_vram_mb=max(telemetry.peak_vram_mb, eval_tel.peak_vram_mb),
                vram_scope=combined_scope,
                elapsed_sec=telemetry.elapsed_sec + eval_tel.elapsed_sec,
                effective_fps=eval_tel.effective_fps,
                exit_code=eval_tel.exit_code,
                timed_out=False,
                oom=False,
                sample_count=eval_tel.sample_count,
            )

        try:
            parsed_metrics = _parse_external_metrics(
                spec,
                run_dir=run_dir,
                worktree_dir=worktree_dir,
                train_log_path=log_path,
                eval_log_path=eval_log_path,
                min_mtime_ns=run_start_ns,
            )
        except (OSError, ValueError) as exc:
            safe_tail = _sanitize_egress_failure_tail(_read_redacted_log_tail(log_path))
            raise ExternalTrainingFailure(
                f"Failed to parse metrics for {spec.repo_id!r}: {redact_text(str(exc))}",
                category="metrics_parse_error",
                exit_code=telemetry.exit_code,
                peak_vram_mb=telemetry.peak_vram_mb,
                elapsed_sec=telemetry.elapsed_sec,
                redacted_log_tail=safe_tail,
                recovery_hint=(
                    "Ensure training script emits expected metrics output format and keys."
                ),
            ) from exc

        metrics = parsed_metrics.model_copy(
            update={
                "peak_vram_mb": max(parsed_metrics.peak_vram_mb, telemetry.peak_vram_mb),
                "elapsed_sec": (
                    telemetry.elapsed_sec
                    if telemetry.elapsed_sec > 0.0
                    else parsed_metrics.elapsed_sec
                ),
                "effective_fps": (
                    parsed_metrics.effective_fps
                    if parsed_metrics.effective_fps > 0.0
                    else telemetry.effective_fps
                ),
            }
        )
        return telemetry, metrics

    def run_training_with_oom_backoff(
        self,
        spec: ExternalRepoMountSpec,
        worktree_dir: Path,
        run_dir: Path,
        *,
        active_mutable_files: Sequence[str] = (),
        mock: bool = False,
        workspace_root: Path | None = None,
        repo_root: Path | None = None,
        seed: int | None = None,
        run_smoke: bool = True,
    ) -> tuple[HardwareTelemetry, ExternalTrainingMetrics, bool | None, int]:
        """Run training with optional smoke check and bounded local CUDA OOM backoff."""
        has_smoke = (not mock) and run_smoke and bool(spec.smoke_entrypoint)
        smoke_passed: bool | None = True if not has_smoke else None
        if not has_smoke:
            smoke_passed = None

        target_files: list[str] = list(active_mutable_files)
        if not target_files:
            for axis in spec.mutable_axes:
                target_files.extend(axis.mutable_files)

        max_retries = 0 if mock else spec.resource_constraints.max_oom_retries
        attempts = 0
        current_run_dir = run_dir
        while True:
            try:
                if has_smoke and not smoke_passed:
                    self.run_smoke_check(
                        spec,
                        worktree_dir,
                        current_run_dir,
                        mock=False,
                        workspace_root=workspace_root,
                        repo_root=repo_root,
                        seed=seed,
                    )
                    smoke_passed = True
                telemetry, metrics = self.run_training_entrypoint(
                    spec,
                    worktree_dir,
                    current_run_dir,
                    mock=mock,
                    workspace_root=workspace_root,
                    repo_root=repo_root,
                    seed=seed,
                    run_smoke=False,
                )
                if attempts > 0 and (worktree_dir / ".git").exists():
                    stageable = [
                        PurePosixPath(rel).as_posix()
                        for rel in dict.fromkeys(target_files)
                        if (worktree_dir / rel).is_file()
                        and not _has_symlink_component(worktree_dir / rel, worktree_dir)
                    ]
                    if stageable:
                        _run_git(worktree_dir, "add", "--", *stageable)
                        diff_cached = _run_git(
                            worktree_dir, "diff", "--cached", "--quiet", check=False
                        )
                        if diff_cached.returncode != 0:
                            self._ensure_bot_identity(worktree_dir)
                            _run_git(
                                worktree_dir,
                                "commit",
                                "--only",
                                "-m",
                                f"local-oom-backoff: attempt {attempts}",
                                "--",
                                *stageable,
                            )
                return telemetry, metrics, smoke_passed, attempts
            except ExternalTrainingFailure as exc:
                if exc.category != "oom" or attempts >= max_retries:
                    if attempts > 0 and (worktree_dir / ".git").exists():
                        restore_paths = [
                            PurePosixPath(rel).as_posix()
                            for rel in dict.fromkeys(target_files)
                            if (worktree_dir / rel).exists()
                        ]
                        if restore_paths:
                            _run_git(worktree_dir, "checkout", "--", *restore_paths, check=False)
                    raise
                changes = _apply_local_oom_backoff(worktree_dir, target_files)
                if not changes:
                    if attempts > 0 and (worktree_dir / ".git").exists():
                        restore_paths = [
                            PurePosixPath(rel).as_posix()
                            for rel in dict.fromkeys(target_files)
                            if (worktree_dir / rel).exists()
                        ]
                        if restore_paths:
                            _run_git(worktree_dir, "checkout", "--", *restore_paths, check=False)
                    raise
                attempts += 1
                current_run_dir = run_dir / f"oom_retry_{attempts}"

    def evaluate_resource_vetoes(
        self,
        spec: ExternalRepoMountSpec,
        metrics: ExternalTrainingMetrics,
    ) -> tuple[str, ...]:
        """Evaluate local VRAM/time/FPS and fail-closed quality hard vetoes."""
        rc = spec.resource_constraints
        vetoes: list[str] = []
        if rc.max_vram_mb is not None and metrics.peak_vram_mb > rc.max_vram_mb:
            vetoes.append(
                f"vram_exceeded:{metrics.peak_vram_mb:.1f}>{rc.max_vram_mb:.1f}"
            )
        if rc.max_train_time_sec is not None and metrics.elapsed_sec > rc.max_train_time_sec:
            vetoes.append(
                f"train_time_exceeded:{metrics.elapsed_sec:.2f}>{rc.max_train_time_sec:.2f}"
            )
        if (
            rc.min_effective_fps is not None
            and metrics.effective_fps < rc.min_effective_fps
        ):
            vetoes.append(
                f"fps_below_min:{metrics.effective_fps:.2f}<{rc.min_effective_fps:.2f}"
            )
        if rc.max_hallucination_rate is not None:
            if metrics.hallucination_rate is None:
                vetoes.append("hallucination_rate_missing")
            elif metrics.hallucination_rate > rc.max_hallucination_rate:
                vetoes.append(
                    f"hallucination_exceeded:{metrics.hallucination_rate:.4f}"
                    f">{rc.max_hallucination_rate:.4f}"
                )
        if rc.min_format_compliance_rate is not None:
            if metrics.format_compliance_rate is None:
                vetoes.append("format_compliance_rate_missing")
            elif metrics.format_compliance_rate < rc.min_format_compliance_rate:
                vetoes.append(
                    f"format_compliance_below_min:{metrics.format_compliance_rate:.4f}"
                    f"<{rc.min_format_compliance_rate:.4f}"
                )
        if rc.min_general_retention_score is not None:
            if metrics.general_retention_score is None:
                vetoes.append("general_retention_score_missing")
            elif metrics.general_retention_score < rc.min_general_retention_score:
                vetoes.append(
                    f"general_retention_below_min:{metrics.general_retention_score:.4f}"
                    f"<{rc.min_general_retention_score:.4f}"
                )
        return tuple(vetoes)

    def _evaluate_resource_vetoes(
        self,
        spec: ExternalRepoMountSpec,
        metrics: ExternalTrainingMetrics,
    ) -> tuple[str, ...]:
        return self.evaluate_resource_vetoes(spec, metrics)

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
        failure_summary: str = "",
        recovered_from_error: bool = False,
        smoke_passed: bool | None = None,
        oom_backoff_attempts: int = 0,
        seed_scores: tuple[float, ...] = (),
    ) -> GenerationComparisonResult:
        """Compare candidate generation against baseline; enforce noise floor, vetoes & ratchet."""
        higher_is_better = spec.metrics_mapping.higher_is_better
        raw_delta = candidate_metrics.primary_score - baseline_metrics.primary_score
        effective_delta = raw_delta if higher_is_better else -raw_delta
        min_delta = spec.resource_constraints.min_promotion_delta

        better_tie = False
        if (
            min_delta == 0.0
            and abs(effective_delta) <= 1e-12
            and candidate_metrics.val_loss is not None
            and baseline_metrics.val_loss is not None
        ):
            better_tie = candidate_metrics.val_loss < baseline_metrics.val_loss

        veto_reasons = self._evaluate_resource_vetoes(spec, candidate_metrics) if valid else ()
        beats_threshold = effective_delta > min_delta or (min_delta == 0.0 and better_tie)
        promoted = valid and (not veto_reasons) and beats_threshold
        rolled_back = not promoted

        mirror_dir = self._mirror_dir(workspace_root, spec.repo_id)
        if promoted:
            with _get_mirror_repo_lock(mirror_dir):
                verified_sha = _verify_commit_ref(mirror_dir, candidate_commit)
                _run_git(mirror_dir, "update-ref", "refs/heads/baseline", verified_sha)
            rec_suffix = " [recovered]" if recovered_from_error else ""
            oom_suffix = f" [oom_backoff={oom_backoff_attempts}]" if oom_backoff_attempts else ""
            reason = (
                f"Promoted generation {generation} ({axis_id}){rec_suffix}{oom_suffix}: "
                f"score {baseline_metrics.primary_score:.6f} -> "
                f"{candidate_metrics.primary_score:.6f} (delta={raw_delta:+.6f})"
            )
        else:
            if not valid:
                detail = f" ({failure_summary})" if failure_summary else ""
                reason = (
                    f"Rolled back generation {generation} ({axis_id}): "
                    f"invalid candidate run{detail}"
                )
            elif veto_reasons:
                reason = (
                    f"Rolled back generation {generation} ({axis_id}): "
                    f"constraint veto [{', '.join(veto_reasons)}]"
                )
            elif effective_delta > 0.0 and not beats_threshold:
                reason = (
                    f"Rolled back generation {generation} ({axis_id}): "
                    f"did not exceed min_promotion_delta={min_delta:.6f} "
                    f"(delta={raw_delta:+.6f}; noise guard)"
                )
            else:
                reason = (
                    f"Rolled back generation {generation} ({axis_id}): "
                    f"candidate {candidate_metrics.primary_score:.6f} did not beat baseline "
                    f"{baseline_metrics.primary_score:.6f} (delta={raw_delta:+.6f})"
                )

        target_score = spec.resource_constraints.target_primary_score
        target_reached = False
        if target_score is not None and not veto_reasons and valid:
            active_score = (
                candidate_metrics.primary_score if promoted else baseline_metrics.primary_score
            )
            target_reached = (
                active_score >= target_score if higher_is_better else active_score <= target_score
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
            veto_reasons=veto_reasons,
            target_reached=target_reached,
            recovered_from_error=recovered_from_error,
            smoke_passed=smoke_passed,
            oom_backoff_attempts=oom_backoff_attempts,
            seed_scores=seed_scores,
        )

    def build_hard_case_feedback(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        generations: Sequence[GenerationComparisonResult],
        baseline_metrics: ExternalTrainingMetrics,
    ) -> HardCaseFeedbackSummary:
        """Aggregate sanitized error buckets into active-learning annotation feedback."""
        counts: dict[str, int] = {}
        for gen in generations:
            for bucket, count in gen.metrics.error_buckets.items():
                if count > 0:
                    safe_bucket = _sanitize_egress_failure_tail(str(bucket), max_chars=80)
                    if safe_bucket:
                        counts[safe_bucket] = counts.get(safe_bucket, 0) + int(count)
        if not counts:
            for bucket, count in baseline_metrics.error_buckets.items():
                if count > 0:
                    safe_bucket = _sanitize_egress_failure_tail(str(bucket), max_chars=80)
                    if safe_bucket:
                        counts[safe_bucket] = counts.get(safe_bucket, 0) + int(count)

        total_errors = sum(counts.values())
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
        items = tuple(
            HardCaseFeedbackItem(
                bucket=bucket,
                count=count,
                share=round(float(count) / float(total_errors), 4) if total_errors > 0 else 0.0,
                recommendation=_recommendation_for_bucket(bucket),
            )
            for bucket, count in ranked
        )
        runs_dir = workspace_root / "external_repos" / spec.repo_id / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        feedback_path = runs_dir / "hard_case_feedback.json"
        rel_export = feedback_path.relative_to(workspace_root).as_posix()
        summary = HardCaseFeedbackSummary(
            total_errors=total_errors,
            top_buckets=items,
            export_path=rel_export,
            notes=(
                "Aggregated error-bucket guidance for targeted human annotation "
                "(zero raw samples or truth fields)."
            ),
        )
        feedback_path.write_text(
            json.dumps(summary.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return summary

    def export_baseline_model(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        repo_root: Path,
        *,
        export_format: str = "native",
        output_subdir: str | None = None,
        mock: bool = False,
    ) -> dict[str, object]:
        """Directly export the converged baseline model without running optimization."""
        exports_root = (workspace_root / "exports").resolve()
        repo_exports_root = (exports_root / spec.repo_id).resolve()
        sub = (
            output_subdir.strip()
            if (output_subdir and output_subdir.strip())
            else spec.export_output_subdir
        )
        export_dir = (repo_exports_root / sub).resolve()
        if not export_dir.is_relative_to(repo_exports_root):
            raise ReadOnlyViolationError(
                f"Export output_subdir escaped repo export root: {sub!r}"
            )

        baseline_commit = self.init_or_mirror_repo(
            spec, workspace_root, repo_root, allow_mock_seed=mock
        )
        export_wt = self._create_ephemeral_worktree(
            spec, workspace_root, "export", baseline_commit
        )
        try:
            export_dir.mkdir(parents=True, exist_ok=True)
            run_tmp = export_dir / ".tmp"
            run_tmp.mkdir(parents=True, exist_ok=True)
            log_path = export_dir / "export.log"

            exported_files: list[str] = []
            notes = "Exported converged baseline artifacts directly (outside optimization loop)."
            if not mock and spec.export_entrypoint:
                (
                    effective_cwd,
                    _run_tmp,
                    env,
                    dataset_dir_str,
                    config_path_resolved,
                    timeout_sec,
                ) = self._prepare_runtime_context(
                    spec,
                    export_wt,
                    export_dir,
                    workspace_root=workspace_root,
                    repo_root=repo_root,
                )
                placeholders = dict(spec.input_contract.extra_placeholders)
                placeholders["export_dir"] = str(export_dir)
                placeholders["export_format"] = export_format
                cmd = _format_entrypoint_argv(
                    spec.export_entrypoint,
                    metrics_path=export_dir / "metrics.json",
                    worktree_dir=export_wt,
                    run_dir=export_dir,
                    log_path=log_path,
                    dataset_dir=dataset_dir_str,
                    config_path=config_path_resolved,
                    extra_placeholders=placeholders,
                )
                tel = self._monitor.measure_subprocess(
                    cmd,
                    cwd=effective_cwd,
                    env=env,
                    timeout_sec=timeout_sec,
                    poll_interval_sec=self._poll_interval_sec,
                    sample_count=0,
                    use_nvml=_nvml_available(),
                    log_path=log_path,
                )
                if tel.exit_code != 0 or tel.timed_out or tel.oom:
                    tail = _sanitize_egress_failure_tail(_read_redacted_log_tail(log_path))
                    raise RuntimeError(
                        f"External export entrypoint failed for {spec.repo_id!r} "
                        f"(exit={tel.exit_code}, timed_out={tel.timed_out}, oom={tel.oom})"
                        + (f"; log_tail={tail}" if tail else "")
                    )
                for item in sorted(export_dir.rglob("*")):
                    if not item.is_file() or item.is_symlink():
                        continue
                    rel_item = item.relative_to(export_dir)
                    if (
                        ".tmp" not in rel_item.parts
                        and "tmp" not in rel_item.parts
                        and item.name != "export_manifest.json"
                    ):
                        exported_files.append(rel_item.as_posix())
                notes = f"Executed export_entrypoint for format={export_format}."
            else:
                for axis in spec.mutable_axes:
                    for rel_file in axis.mutable_files:
                        src_file = export_wt / rel_file
                        if (
                            src_file.is_file()
                            and not _has_symlink_component(src_file, export_wt)
                        ):
                            dst_file = export_dir / "recipes" / rel_file
                            dst_file.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(src_file, dst_file)
                            exported_files.append(dst_file.relative_to(export_dir).as_posix())
                # Only copy run artifacts explicitly bound to baseline_commit (never failed
                # candidates or sealed_holdout directories).
                runs_dir = workspace_root / "external_repos" / spec.repo_id / "runs"
                baseline_art_dir = runs_dir / f"promoted_{baseline_commit[:12]}"
                if baseline_art_dir.is_dir() and not baseline_art_dir.is_symlink():
                    for item in sorted(baseline_art_dir.iterdir()):
                        if (
                            item.is_file()
                            and not item.is_symlink()
                            and item.suffix.lower() in _EXPORT_ARTIFACT_SUFFIXES
                        ):
                            dst_file = export_dir / "artifacts" / item.name
                            dst_file.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(item, dst_file)
                            exported_files.append(dst_file.relative_to(export_dir).as_posix())

            for cleanup_tmp in (run_tmp, export_dir / "tmp"):
                if cleanup_tmp.is_dir():
                    shutil.rmtree(cleanup_tmp, ignore_errors=True)

            file_hashes: dict[str, str] = {}
            for rel in exported_files:
                digest = hashlib.sha256((export_dir / rel).read_bytes()).hexdigest()
                file_hashes[rel] = digest

            manifest_payload = {
                "repo_id": spec.repo_id,
                "track_id": spec.track_id.value,
                "commit_hash": baseline_commit,
                "export_format": export_format,
                "mock": mock,
                "files": file_hashes,
            }
            manifest_bytes = (
                json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n"
            ).encode("utf-8")
            manifest_path = export_dir / "export_manifest.json"
            manifest_path.write_bytes(manifest_bytes)
            manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

            return {
                "repo_id": spec.repo_id,
                "track_id": spec.track_id,
                "commit_hash": baseline_commit,
                "export_format": export_format,
                "export_dir": export_dir.relative_to(workspace_root.resolve()).as_posix(),
                "exported_files": tuple(exported_files),
                "manifest_sha256": manifest_sha,
                "mock": mock,
                "notes": notes,
            }
        finally:
            self._remove_ephemeral_worktree(spec, workspace_root, export_wt)

    def run_sealed_holdout_eval(
        self,
        spec: ExternalRepoMountSpec,
        workspace_root: Path,
        repo_root: Path,
        *,
        mock: bool = False,
    ) -> dict[str, object]:
        """Execute isolated sealed holdout evaluation outside the optimization loop."""
        baseline_commit = self.init_or_mirror_repo(
            spec, workspace_root, repo_root, allow_mock_seed=mock
        )
        holdout_wt = self._create_ephemeral_worktree(
            spec, workspace_root, "holdout", baseline_commit
        )
        try:
            holdout_dir = (
                workspace_root / "external_repos" / spec.repo_id / "runs" / "sealed_holdout"
            )
            holdout_dir.mkdir(parents=True, exist_ok=True)
            holdout_log_path = holdout_dir / "holdout.log"
            has_glob = any(ch in spec.metrics_output_path for ch in ("*", "?", "["))
            metrics_path = (
                (holdout_dir / "metrics.json").resolve()
                if has_glob
                else (holdout_dir / spec.metrics_output_path).resolve()
            )
            metrics_path.parent.mkdir(parents=True, exist_ok=True)

            if mock:
                metrics = self._compute_mock_metrics(spec, holdout_wt, metrics_path)
                notes = (
                    "Mock sealed holdout evaluation on baseline commit (outside evolution loop)."
                )
            else:
                if not spec.sealed_holdout_entrypoint:
                    raise ValueError(
                        f"sealed_holdout_entrypoint is not configured for repo {spec.repo_id!r}"
                    )
                effective_cwd, _run_tmp, env, dataset_dir_str, config_path_resolved, timeout_sec = (
                    self._prepare_runtime_context(
                        spec,
                        holdout_wt,
                        holdout_dir,
                        workspace_root=workspace_root,
                        repo_root=repo_root,
                    )
                )
                cmd = _format_entrypoint_argv(
                    spec.sealed_holdout_entrypoint,
                    metrics_path=metrics_path,
                    worktree_dir=holdout_wt,
                    run_dir=holdout_dir,
                    log_path=holdout_log_path,
                    dataset_dir=dataset_dir_str,
                    config_path=config_path_resolved,
                    extra_placeholders=spec.input_contract.extra_placeholders or None,
                )
                run_start_ns = time.time_ns() - 5_000_000
                tel = self._monitor.measure_subprocess(
                    cmd,
                    cwd=effective_cwd,
                    env=env,
                    timeout_sec=timeout_sec,
                    poll_interval_sec=self._poll_interval_sec,
                    sample_count=0,
                    use_nvml=_nvml_available(),
                    log_path=holdout_log_path,
                )
                if tel.exit_code != 0 or tel.timed_out or tel.oom:
                    raw_tail = _read_redacted_log_tail(holdout_log_path)
                    safe_tail = _sanitize_egress_failure_tail(raw_tail)
                    category, hint = _classify_training_failure(tel, raw_tail)
                    tail_suffix = f"; log_tail={safe_tail}" if safe_tail else ""
                    raise ExternalTrainingFailure(
                        f"Sealed holdout evaluation failed for {spec.repo_id!r} "
                        f"(category={category}, exit={tel.exit_code}){tail_suffix}",
                        category=category,
                        exit_code=tel.exit_code,
                        peak_vram_mb=tel.peak_vram_mb,
                        elapsed_sec=tel.elapsed_sec,
                        redacted_log_tail=safe_tail,
                        recovery_hint=hint,
                    )
                parsed = _parse_external_metrics(
                    spec,
                    run_dir=holdout_dir,
                    worktree_dir=holdout_wt,
                    train_log_path=holdout_log_path,
                    eval_log_path=holdout_log_path,
                    min_mtime_ns=run_start_ns,
                )
                metrics = parsed.model_copy(
                    update={
                        "peak_vram_mb": max(parsed.peak_vram_mb, tel.peak_vram_mb),
                        "elapsed_sec": (
                            tel.elapsed_sec if tel.elapsed_sec > 0.0 else parsed.elapsed_sec
                        ),
                        "effective_fps": (
                            parsed.effective_fps
                            if parsed.effective_fps > 0.0
                            else tel.effective_fps
                        ),
                    }
                )
                notes = "Executed sealed_holdout_entrypoint strictly outside the evolution loop."

            veto_reasons = self.evaluate_resource_vetoes(spec, metrics)
            passed = len(veto_reasons) == 0
            report_path = holdout_dir / "sealed_holdout_report.json"
            rel_report = report_path.relative_to(workspace_root).as_posix()
            report_payload: dict[str, object] = {
                "repo_id": spec.repo_id,
                "track_id": spec.track_id.value,
                "commit_hash": baseline_commit,
                "metrics": metrics.model_dump(mode="json"),
                "veto_reasons": list(veto_reasons),
                "passed": passed,
                "report_path": rel_report,
                "mock": mock,
                "notes": notes,
            }
            report_path.write_text(
                json.dumps(report_payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            return {
                "repo_id": spec.repo_id,
                "track_id": spec.track_id,
                "commit_hash": baseline_commit,
                "metrics": metrics,
                "veto_reasons": veto_reasons,
                "passed": passed,
                "report_path": rel_report,
                "mock": mock,
                "notes": notes,
            }
        finally:
            self._remove_ephemeral_worktree(spec, workspace_root, holdout_wt)


__all__ = ["ExternalRepoAdapter", "ExternalTrainingFailure"]
