"""M16 cross-platform isolated subprocess runner, sanitized env, and VRAM monitor."""

from __future__ import annotations

import contextlib
import importlib
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from src.contracts.exceptions import SandboxExecutionError
from src.contracts.process_utils import terminate_process_tree
from src.contracts.redactor import redact_exception_message
from src.contracts.schemas.common import VramScope
from src.contracts.schemas.eval_report import HardwareTelemetry

_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "VIRTUAL_ENV",
    "LD_LIBRARY_PATH",
    "CUDA_VISIBLE_DEVICES",
    "OMP_NUM_THREADS",
    "SYSTEMROOT",
    "COMSPEC",
    "PATHEXT",
)

_OOM_MARKERS: tuple[str, ...] = (
    "out of memory",
    "outofmemoryerror",
    "cuda error: out of memory",
)

# Any single-process/device VRAM byte reading >= 1 PiB is treated as an NVML sentinel
# (e.g. NVML_VALUE_NOT_AVAILABLE == 0xFFFFFFFFFFFFFFFF).
_NVML_MAX_PLAUSIBLE_BYTES: int = 1 << 50


def build_sanitized_env(
    expected_root: Path,
    run_tmp_dir: Path,
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct a minimal UTF-8 sanitized environment anchored at expected_root."""
    resolved_root = str(expected_root.resolve())
    resolved_tmp = str(run_tmp_dir.resolve())
    run_tmp_dir.mkdir(parents=True, exist_ok=True)

    env: dict[str, str] = {}
    for key in _ENV_ALLOWLIST:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val

    if extra_env is not None:
        for key, val in extra_env.items():
            env[key] = val

    # Preserve virtualenv/interpreter directory on PATH even if extra_env sets PATH,
    # so bare `python` invocations resolve consistently across Linux hosts.
    if sys.executable:
        interp_dir = str(Path(os.path.abspath(sys.executable)).parent)
        existing_path = env.get("PATH", "")
        path_parts = existing_path.split(os.pathsep) if existing_path else []
        if interp_dir not in path_parts:
            env["PATH"] = (
                f"{interp_dir}{os.pathsep}{existing_path}" if existing_path else interp_dir
            )

    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    existing_pp = env.get("PYTHONPATH", "")
    if existing_pp and extra_env is not None and "PYTHONPATH" in extra_env:
        env["PYTHONPATH"] = f"{resolved_root}{os.pathsep}{existing_pp}"
    else:
        env["PYTHONPATH"] = resolved_root

    for dir_key in ("HOME", "TMPDIR", "TEMP", "TMP"):
        env[dir_key] = resolved_tmp

    return env


def _collect_posix_descendants(root_pid: int) -> set[int]:
    """Return root_pid and all descendant PIDs on Linux/POSIX via /proc."""
    pids: set[int] = {root_pid}
    proc_dir = Path("/proc")
    if proc_dir.is_dir():
        children_map: dict[int, list[int]] = {}
        for entry in proc_dir.iterdir():
            if not entry.name.isdigit():
                continue
            stat_path = entry / "stat"
            try:
                stat_text = stat_path.read_text(encoding="utf-8", errors="ignore")
                rparen = stat_text.rfind(")")
                if rparen == -1:
                    continue
                fields = stat_text[rparen + 2 :].split()
                if len(fields) >= 2:
                    pid = int(entry.name)
                    ppid = int(fields[1])
                    children_map.setdefault(ppid, []).append(pid)
            except OSError:
                continue
        stack = [root_pid]
        while stack:
            curr = stack.pop()
            for child in children_map.get(curr, ()):
                if child not in pids:
                    pids.add(child)
                    stack.append(child)
    return pids


def _nvml_call(obj: object, attr: str, *args: object) -> object:
    fn = getattr(obj, attr, None)
    if not callable(fn):
        raise SandboxExecutionError(f"NVML attribute {attr!r} is missing or not callable")
    result: object = fn(*args)
    return result


def _is_valid_nvml_bytes(value: object, not_available_sentinel: int | None) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    if value < 0 or value >= _NVML_MAX_PLAUSIBLE_BYTES:
        return False
    return not (not_available_sentinel is not None and value == not_available_sentinel)


def _sample_nvml_vram_mb(nvml_mod: object, root_pid: int) -> tuple[float, VramScope]:
    """Query NVML for process-tree VRAM first, falling back to device memory."""
    raw_count = _nvml_call(nvml_mod, "nvmlDeviceGetCount")
    device_count = (
        int(raw_count) if isinstance(raw_count, int) and not isinstance(raw_count, bool) else 0
    )
    if device_count <= 0:
        raise SandboxExecutionError("NVML reported zero GPU devices")

    raw_not_avail = getattr(nvml_mod, "NVML_VALUE_NOT_AVAILABLE", None)
    not_avail_sentinel = (
        raw_not_avail
        if isinstance(raw_not_avail, int) and not isinstance(raw_not_avail, bool)
        else None
    )
    tree_pids = _collect_posix_descendants(root_pid) if os.name == "posix" else {root_pid}

    per_gpu_pid_bytes: dict[tuple[int, int], int] = {}
    device_used_bytes = 0
    device_mem_reads = 0

    for idx in range(device_count):
        handle = _nvml_call(nvml_mod, "nvmlDeviceGetHandleByIndex", idx)
        for fn_name in (
            "nvmlDeviceGetComputeRunningProcesses",
            "nvmlDeviceGetGraphicsRunningProcesses",
        ):
            getter = getattr(nvml_mod, fn_name, None)
            if not callable(getter):
                continue
            try:
                procs = getter(handle)
            except Exception:
                procs = ()
            if not isinstance(procs, (list, tuple)):
                continue
            for item in procs:
                raw_pid = getattr(item, "pid", -1)
                if isinstance(raw_pid, bool) or not isinstance(raw_pid, int):
                    continue
                used_mem = getattr(item, "usedGpuMemory", None)
                if raw_pid in tree_pids and _is_valid_nvml_bytes(used_mem, not_avail_sentinel):
                    assert isinstance(used_mem, int)
                    key = (idx, raw_pid)
                    prev = per_gpu_pid_bytes.get(key, 0)
                    if used_mem > prev or key not in per_gpu_pid_bytes:
                        per_gpu_pid_bytes[key] = used_mem

        try:
            mem_info = _nvml_call(nvml_mod, "nvmlDeviceGetMemoryInfo", handle)
            used_val = getattr(mem_info, "used", None)
            if _is_valid_nvml_bytes(used_val, not_avail_sentinel):
                assert isinstance(used_val, int)
                device_used_bytes += used_val
                device_mem_reads += 1
        except Exception:
            continue

    if per_gpu_pid_bytes:
        return sum(per_gpu_pid_bytes.values()) / (1024.0 * 1024.0), "process_nvml"
    if device_mem_reads == 0:
        raise SandboxExecutionError("NVML failed to read process or device memory on all GPUs")
    return device_used_bytes / (1024.0 * 1024.0), "device_fallback"


def _init_nvml() -> object:
    """Import and initialize pynvml or raise SandboxExecutionError."""
    try:
        nvml = importlib.import_module("pynvml")
    except Exception as exc:
        raise SandboxExecutionError(
            f"NVML requested but pynvml import failed: {redact_exception_message(exc)}"
        ) from exc

    init_fn = getattr(nvml, "nvmlInit", None)
    if init_fn is None:
        raise SandboxExecutionError("NVML requested but pynvml.nvmlInit is missing")
    try:
        init_fn()
    except Exception as exc:
        raise SandboxExecutionError(
            f"NVML initialization failed: {redact_exception_message(exc)}"
        ) from exc
    return nvml


class HardwareMonitor:
    """Cross-platform subprocess execution and hardware telemetry collector (M16)."""

    def __init__(
        self,
        *,
        cancel_event: threading.Event | None = None,
        on_process_start: Callable[[subprocess.Popen[bytes] | subprocess.Popen[str]], None]
        | None = None,
        on_process_end: Callable[[], None] | None = None,
    ) -> None:
        self._cancel_event = cancel_event
        self._on_process_start = on_process_start
        self._on_process_end = on_process_end

    def measure_subprocess(
        self,
        cmd: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        timeout_sec: float,
        poll_interval_sec: float,
        sample_count: int,
        use_nvml: bool,
        log_path: Path | None = None,
    ) -> HardwareTelemetry:
        """Run a subprocess under wall-clock timeout and collect VRAM/FPS telemetry."""
        cancel_event = self._cancel_event
        on_process_start = self._on_process_start
        on_process_end = self._on_process_end
        nvml_mod: object | None = None
        if use_nvml:
            nvml_mod = _init_nvml()

        peak_vram_mb = 0.0
        vram_scope: VramScope = "cpu_mock_zero"
        process_peak_mb: float | None = None
        fallback_peak_mb: float | None = None
        nvml_last_error: Exception | None = None
        timed_out = False
        oom = False
        exit_code = -1

        try:
            with contextlib.ExitStack() as stack:
                if log_path is not None:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    stderr_file = stack.enter_context(log_path.open("w+b"))
                else:
                    stderr_file = stack.enter_context(tempfile.TemporaryFile(mode="w+b"))
                stdout_target = stderr_file if log_path is not None else subprocess.DEVNULL
                stderr_target = subprocess.STDOUT if log_path is not None else stderr_file
                start = time.perf_counter()
                if os.name == "posix":
                    proc = subprocess.Popen(
                        list(cmd),
                        cwd=cwd,
                        env=dict(env),
                        stdout=stdout_target,
                        stderr=stderr_target,
                        start_new_session=True,
                    )
                else:
                    proc = subprocess.Popen(
                        list(cmd),
                        cwd=cwd,
                        env=dict(env),
                        stdout=stdout_target,
                        stderr=stderr_target,
                    )

                try:
                    if on_process_start is not None:
                        on_process_start(proc)

                    while proc.poll() is None:
                        if cancel_event is not None and cancel_event.is_set():
                            terminate_process_tree(proc)
                            break
                        elapsed = time.perf_counter() - start
                        if elapsed >= timeout_sec:
                            timed_out = True
                            terminate_process_tree(proc)
                            break
                        if nvml_mod is not None:
                            try:
                                sample_mb, scope = _sample_nvml_vram_mb(nvml_mod, proc.pid)
                                if scope == "process_nvml":
                                    process_peak_mb = (
                                        sample_mb
                                        if process_peak_mb is None
                                        else max(process_peak_mb, sample_mb)
                                    )
                                else:
                                    fallback_peak_mb = (
                                        sample_mb
                                        if fallback_peak_mb is None
                                        else max(fallback_peak_mb, sample_mb)
                                    )
                            except Exception as exc:
                                nvml_last_error = exc
                        remaining = timeout_sec - (time.perf_counter() - start)
                        if remaining > 0:
                            time.sleep(min(poll_interval_sec, max(0.005, remaining)))
                finally:
                    if proc.poll() is None:
                        terminate_process_tree(proc)
                    if on_process_end is not None:
                        on_process_end()

                elapsed_sec = max(time.perf_counter() - start, 1e-3)
                exit_code = proc.returncode if proc.returncode is not None else -1
                if timed_out and exit_code == 0:
                    exit_code = -1

                if nvml_mod is not None:
                    if process_peak_mb is None and fallback_peak_mb is None:
                        try:
                            sample_mb, scope = _sample_nvml_vram_mb(nvml_mod, proc.pid)
                            if scope == "process_nvml":
                                process_peak_mb = sample_mb
                            else:
                                fallback_peak_mb = sample_mb
                        except Exception as exc:
                            nvml_last_error = exc

                    if process_peak_mb is not None:
                        peak_vram_mb = process_peak_mb
                        vram_scope = "process_nvml"
                    elif fallback_peak_mb is not None:
                        peak_vram_mb = fallback_peak_mb
                        vram_scope = "device_fallback"
                    elif nvml_last_error is not None:
                        raise SandboxExecutionError(
                            "NVML telemetry polling failed with zero valid samples: "
                            f"{redact_exception_message(nvml_last_error)}"
                        ) from nvml_last_error
                    else:
                        vram_scope = "device_fallback"

                stderr_file.flush()
                stderr_file.seek(0, os.SEEK_END)
                size = stderr_file.tell()
                stderr_file.seek(max(0, size - 65536))
                stderr_text = stderr_file.read(65536).decode("utf-8", errors="replace").lower()
                if exit_code != 0 and any(marker in stderr_text for marker in _OOM_MARKERS):
                    oom = True
        finally:
            if nvml_mod is not None:
                shutdown_fn = getattr(nvml_mod, "nvmlShutdown", None)
                if shutdown_fn is not None:
                    with contextlib.suppress(Exception):
                        shutdown_fn()

        effective_fps = (sample_count / elapsed_sec) if sample_count > 0 else 0.0
        return HardwareTelemetry(
            peak_vram_mb=peak_vram_mb,
            vram_scope=vram_scope,
            elapsed_sec=elapsed_sec,
            effective_fps=effective_fps,
            exit_code=exit_code,
            timed_out=timed_out,
            oom=oom,
            sample_count=sample_count,
        )


__all__ = [
    "HardwareMonitor",
    "build_sanitized_env",
    "terminate_process_tree",
]
