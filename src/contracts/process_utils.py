"""Pure-stdlib cross-platform process-tree termination utilities (L0)."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess


def terminate_process_tree(proc: subprocess.Popen[bytes] | subprocess.Popen[str]) -> None:
    """Terminate a subprocess and its entire process tree across POSIX and Windows."""
    if proc.poll() is not None:
        return

    if os.name == "posix":
        pgid: int | None = None
        caller_pgrp: int | None = None
        try:
            pgid = os.getpgid(proc.pid)
            caller_pgrp = os.getpgrp()
        except OSError:
            pgid = None

        use_pgroup = pgid is not None and caller_pgrp is not None and pgid != caller_pgrp
        if use_pgroup and pgid is not None:
            try:
                os.killpg(pgid, signal.SIGTERM)
                proc.wait(timeout=1.0)
                with contextlib.suppress(ProcessLookupError, OSError):
                    os.killpg(pgid, signal.SIGKILL)
                return
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    proc.kill()
            except OSError:
                proc.terminate()
        else:
            with contextlib.suppress(OSError):
                proc.terminate()

        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=2.0)
        return

    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            check=False,
            capture_output=True,
            timeout=5.0,
        )
    if proc.poll() is None:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait(timeout=2.0)


__all__ = ["terminate_process_tree"]
