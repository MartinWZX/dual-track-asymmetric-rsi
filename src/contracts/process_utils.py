"""Pure-stdlib cross-platform process-tree termination utilities (L0)."""

from __future__ import annotations

import os
import signal
import subprocess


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


__all__ = ["terminate_process_tree"]
