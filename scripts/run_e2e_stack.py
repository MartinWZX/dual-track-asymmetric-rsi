"""Pure-stdlib full-stack E2E launcher for FastAPI control plane + Vite console (R-E2E-1)."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

_CLOUD_SECRET_KEYS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "RSI_API_BASE_URL",
)
_COPY_SUBDIRS: tuple[str, ...] = (
    "configs",
    "eval_readonly",
    "tracks",
    "harnesses",
    "knowledge",
)
_POLL_INTERVAL_SEC = 0.2


def allocate_free_port(host: str = "localhost") -> int:
    """Bind an ephemeral TCP socket on host and return an available port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        sock.listen(1)
        addr = sock.getsockname()
        return int(addr[1])


def allocate_distinct_ports(count: int = 2, host: str = "localhost") -> tuple[int, ...]:
    """Allocate `count` distinct ephemeral TCP ports on host."""
    if count < 1:
        raise ValueError("count must be >= 1")
    ports: list[int] = []
    seen: set[int] = set()
    while len(ports) < count:
        candidate = allocate_free_port(host)
        if candidate not in seen:
            seen.add(candidate)
            ports.append(candidate)
    return tuple(ports)


def prepare_isolated_stack_dir(source_repo: Path, temp_root: Path) -> tuple[Path, Path]:
    """Create an isolated repo overlay & workspace inside temp_root without touching workspace/."""
    resolved_src = source_repo.resolve()
    iso_repo = temp_root / "repo"
    iso_ws = temp_root / "workspace"
    iso_repo.mkdir(parents=True, exist_ok=True)
    iso_ws.mkdir(parents=True, exist_ok=True)

    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for subdir in _COPY_SUBDIRS:
        src_sub = resolved_src / subdir
        if not src_sub.is_dir():
            raise FileNotFoundError(f"Required directory missing from repo_root: {subdir}")
        shutil.copytree(src_sub, iso_repo / subdir, ignore=ignore, dirs_exist_ok=True)

    sys_yaml_path = iso_repo / "configs" / "system.yaml"
    raw_yaml = sys_yaml_path.read_text(encoding="utf-8")
    ws_val = json.dumps(iso_ws.as_posix())
    ledger_val = json.dumps((iso_ws / "ledger.sqlite").as_posix())
    updated_yaml, ws_subs = re.subn(
        r"^workspace_root:.*$",
        f"workspace_root: {ws_val}",
        raw_yaml,
        count=1,
        flags=re.MULTILINE,
    )
    updated_yaml, ledger_subs = re.subn(
        r"^ledger_db_path:.*$",
        f"ledger_db_path: {ledger_val}",
        updated_yaml,
        count=1,
        flags=re.MULTILINE,
    )
    if ws_subs != 1 or ledger_subs != 1:
        raise ValueError("Failed to rewrite workspace_root/ledger_db_path in isolated system.yaml")
    sys_yaml_path.write_text(updated_yaml, encoding="utf-8", newline="\n")
    return iso_repo, iso_ws


def build_backend_env(
    base_env: Mapping[str, str],
    *,
    repo_root: Path,
    host: str,
    api_port: int,
    web_port: int,
    token: str,
) -> dict[str, str]:
    """Build sanitized backend environment with random runtime token and zero cloud keys."""
    env = dict(base_env)
    for key in _CLOUD_SECRET_KEYS:
        env.pop(key, None)

    resolved_repo = str(repo_root.resolve())
    existing_pp = env.get("PYTHONPATH", "").strip()
    env["PYTHONPATH"] = (
        f"{resolved_repo}{os.pathsep}{existing_pp}" if existing_pp else resolved_repo
    )
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["RSI_API_TOKEN"] = token
    env["RSI_API_HOST"] = host
    env["RSI_API_PORT"] = str(api_port)
    env["RSI_API_ENABLE_DOCS"] = "false"
    env["RSI_API_CORS_ORIGINS"] = f"http://{host}:{web_port}"
    env["RSI_PROVIDER"] = "mock"
    env["RSI_RUNTIME_PROFILE"] = "ci_mock"
    env["RSI_SANDBOX_MODE"] = "subprocess_pgroup"
    return env


def build_frontend_env(
    base_env: Mapping[str, str],
    *,
    host: str,
    api_port: int,
    web_port: int,
    token: str,
) -> dict[str, str]:
    """Build frontend preview & Playwright environment with dynamic proxy/base URLs."""
    env = dict(base_env)
    for key in _CLOUD_SECRET_KEYS:
        env.pop(key, None)
    env["VITE_DEV_PROXY_TARGET"] = f"http://{host}:{api_port}"
    env["E2E_BASE_URL"] = f"http://{host}:{web_port}"
    env["E2E_API_TOKEN"] = token
    return env


def wait_for_http_200(
    *,
    host: str,
    port: int,
    path: str,
    proc: subprocess.Popen[str] | None,
    timeout_sec: float = 30.0,
) -> None:
    """Poll host:port/path via stdlib http.client until status 200 or timeout."""
    deadline = time.monotonic() + timeout_sec
    last_err = ""
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(
                f"Process exited prematurely with code {proc.returncode} before {path} became ready"
            )
        conn: http.client.HTTPConnection | None = None
        try:
            conn = http.client.HTTPConnection(host, port, timeout=2.0)
            conn.request("GET", path)
            resp = conn.getresponse()
            resp.read()
            if resp.status == 200:
                return
            last_err = f"HTTP {resp.status}"
        except OSError as exc:
            last_err = str(exc)
        finally:
            if conn is not None:
                conn.close()
        time.sleep(_POLL_INTERVAL_SEC)
    raise TimeoutError(f"Timed out waiting for {host}:{port}{path} ({last_err})")


def terminate_process_tree(proc: subprocess.Popen[str] | None, *, grace_sec: float = 5.0) -> None:
    """Reliably terminate a subprocess tree cross-platform (SIGTERM -> SIGKILL)."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=grace_sec)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except ProcessLookupError:
            return
        proc.wait(timeout=grace_sec)


def _spawn_process(
    cmd: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
) -> subprocess.Popen[str]:
    kwargs: dict[str, object] = {
        "cwd": str(cwd),
        "env": dict(env),
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "posix":
        kwargs["start_new_session"] = True
    elif os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(list(cmd), **kwargs)  # type: ignore[call-overload,no-any-return]


def run_e2e_stack(
    *,
    repo_root: Path,
    host: str = "localhost",
    startup_timeout_sec: float = 30.0,
    skip_playwright: bool = False,
    check_only: bool = False,
    backend_only: bool = False,
    build_frontend: bool = False,
) -> int:
    """Launch ephemeral API + built Web Console in isolated temp workspace and run Playwright."""
    resolved_repo = repo_root.resolve()
    api_port, web_port = allocate_distinct_ports(2, host=host)
    runtime_token = secrets.token_urlsafe(32)

    api_proc: subprocess.Popen[str] | None = None
    web_proc: subprocess.Popen[str] | None = None

    with tempfile.TemporaryDirectory(prefix="rsi_e2e_stack_") as tmp_dir_str:
        temp_root = Path(tmp_dir_str)
        iso_repo, _iso_ws = prepare_isolated_stack_dir(resolved_repo, temp_root)

        api_env = build_backend_env(
            os.environ,
            repo_root=resolved_repo,
            host=host,
            api_port=api_port,
            web_port=web_port,
            token=runtime_token,
        )
        web_env = build_frontend_env(
            os.environ,
            host=host,
            api_port=api_port,
            web_port=web_port,
            token=runtime_token,
        )

        try:
            api_cmd = [
                sys.executable,
                "-B",
                "-c",
                "from src.cli import app; app()",
                "serve",
                "--host",
                host,
                "--port",
                str(api_port),
                "--repo-root",
                str(iso_repo),
            ]
            api_proc = _spawn_process(api_cmd, cwd=resolved_repo, env=api_env)
            wait_for_http_200(
                host=host,
                port=api_port,
                path="/api/v1/health",
                proc=api_proc,
                timeout_sec=startup_timeout_sec,
            )

            if backend_only:
                sys.stdout.write(
                    f"Backend ready on {host}:{api_port} (isolated workspace verified)\n"
                )
                return 0

            frontend_dir = resolved_repo / "frontend"
            if not frontend_dir.is_dir():
                raise FileNotFoundError("frontend/ directory is missing")

            npm_bin = shutil.which("npm") or "npm"
            npx_bin = shutil.which("npx") or "npx"

            if build_frontend or not (frontend_dir / "dist").is_dir():
                build_res = subprocess.run(
                    [npm_bin, "run", "build"],
                    cwd=str(frontend_dir),
                    env=web_env,
                    check=False,
                )
                if build_res.returncode != 0:
                    return build_res.returncode

            preview_cmd = [
                npm_bin,
                "run",
                "preview",
                "--",
                "--host",
                host,
                "--port",
                str(web_port),
                "--strictPort",
            ]
            web_proc = _spawn_process(preview_cmd, cwd=frontend_dir, env=web_env)
            wait_for_http_200(
                host=host,
                port=web_port,
                path="/",
                proc=web_proc,
                timeout_sec=startup_timeout_sec,
            )

            if skip_playwright or check_only:
                sys.stdout.write(
                    f"E2E stack healthy: api={host}:{api_port} web={host}:{web_port}\n"
                )
                return 0

            pw_res = subprocess.run(
                [npx_bin, "playwright", "test"],
                cwd=str(frontend_dir),
                env=web_env,
                check=False,
            )
            return int(pw_res.returncode)
        finally:
            terminate_process_tree(web_proc)
            terminate_process_tree(api_proc)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for R-E2E-1 isolated full-stack E2E launcher."""
    parser = argparse.ArgumentParser(
        description="Launch isolated ephemeral FastAPI + Vite preview stack and run Playwright E2E"
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="Repository root path (default: current working directory)",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="localhost",
        help="Loopback hostname to bind ephemeral ports (default: localhost)",
    )
    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=30.0,
        help="Seconds to wait for API and Web readiness (default: 30.0)",
    )
    parser.add_argument(
        "--skip-playwright",
        action="store_true",
        help="Start API + Web preview, verify readiness, and exit without running Playwright",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Alias for --skip-playwright readiness verification",
    )
    parser.add_argument(
        "--backend-only",
        action="store_true",
        help="Start only the isolated API backend, verify /api/v1/health, and exit",
    )
    parser.add_argument(
        "--build-frontend",
        action="store_true",
        help="Run npm run build before starting vite preview",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    return run_e2e_stack(
        repo_root=args.repo_root,
        host=args.host,
        startup_timeout_sec=args.startup_timeout,
        skip_playwright=args.skip_playwright,
        check_only=args.check_only,
        backend_only=args.backend_only,
        build_frontend=args.build_frontend,
    )


if __name__ == "__main__":
    raise SystemExit(main())
