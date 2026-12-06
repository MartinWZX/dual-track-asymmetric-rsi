"""M16 cross-platform isolated subprocess runner, sanitized env, and VRAM monitor."""

from __future__ import annotations

import contextlib
import importlib
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from src.contracts.exceptions import SandboxExecutionError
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


def terminate_process_tree(proc: subprocess.Popen[bytes] | subprocess.Popen[str]) -> None:
    """Terminate a subprocess and its entire process tree across POSIX and Windows."""
    if proc.poll() is not None:
        return

    if os.name == "posix":
        pgid: int | None = None
        try:
            pgid = os.getpgid(proc.pid)
        except OSError:
            pgid = None

        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGTERM)
                proc.wait(timeout=1.0)
                return
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    proc.kill()
            except OSError:
                proc.terminate()
        else:
            proc.terminate()

        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
        return

    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
        check=False,
        capture_output=True,
    )
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=2.0)


def _collect_posix_descendants(root_pid: int) -> set[int]:
    """Return root_pid and all descendant PIDs on Linux/POSIX via /proc or ps."""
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


def _sample_nvml_vram_mb(nvml_mod: object, root_pid: int) -> tuple[float, VramScope]:
    """Query NVML for process-tree VRAM first, falling back to device memory."""
    raw_count = _nvml_call(nvml_mod, "nvmlDeviceGetCount")
    device_count = int(raw_count) if isinstance(raw_count, int) else 0
    tree_pids = _collect_posix_descendants(root_pid) if os.name == "posix" else {root_pid}

    process_bytes = 0
    found_process = False
    device_used_bytes = 0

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
                item_pid = int(getattr(item, "pid", -1))
                used_mem = getattr(item, "usedGpuMemory", None)
                if item_pid in tree_pids and isinstance(used_mem, int) and used_mem >= 0:
                    process_bytes += used_mem
                    found_process = True

        try:
            mem_info = _nvml_call(nvml_mod, "nvmlDeviceGetMemoryInfo", handle)
            used_val = getattr(mem_info, "used", 0)
            device_used_bytes += int(used_val) if isinstance(used_val, int) else 0
        except Exception:
            continue

    if found_process:
        return process_bytes / (1024.0 * 1024.0), "process_nvml"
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
    ) -> HardwareTelemetry:
        """Run a subprocess under wall-clock timeout and collect VRAM/FPS telemetry."""
        nvml_mod: object | None = None
        if use_nvml:
            nvml_mod = _init_nvml()

        peak_vram_mb = 0.0
        vram_scope: VramScope = "cpu_mock_zero"
        timed_out = False
        oom = False
        exit_code = -1

        try:
            with tempfile.TemporaryFile(mode="w+b") as stderr_file:
                start = time.perf_counter()
                if os.name == "posix":
                    proc = subprocess.Popen(
                        list(cmd),
                        cwd=cwd,
                        env=dict(env),
                        stdout=subprocess.DEVNULL,
                        stderr=stderr_file,
                        start_new_session=True,
                    )
                else:
                    proc = subprocess.Popen(
                        list(cmd),
                        cwd=cwd,
                        env=dict(env),
                        stdout=subprocess.DEVNULL,
                        stderr=stderr_file,
                    )

                try:
                    while proc.poll() is None:
                        elapsed = time.perf_counter() - start
                        if elapsed >= timeout_sec:
                            timed_out = True
                            terminate_process_tree(proc)
                            break
                        if nvml_mod is not None:
                            try:
                                sample_mb, scope = _sample_nvml_vram_mb(nvml_mod, proc.pid)
                                if sample_mb > peak_vram_mb:
                                    peak_vram_mb = sample_mb
                                if scope == "process_nvml" or vram_scope == "cpu_mock_zero":
                                    vram_scope = scope
                            except Exception:
                                if vram_scope == "cpu_mock_zero":
                                    vram_scope = "device_fallback"
                        remaining = timeout_sec - (time.perf_counter() - start)
                        if remaining > 0:
                            time.sleep(min(poll_interval_sec, max(0.005, remaining)))
                finally:
                    if proc.poll() is None:
                        terminate_process_tree(proc)

                elapsed_sec = max(time.perf_counter() - start, 1e-3)
                exit_code = proc.returncode if proc.returncode is not None else -1
                if timed_out and exit_code == 0:
                    exit_code = -1

                stderr_file.seek(0)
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
