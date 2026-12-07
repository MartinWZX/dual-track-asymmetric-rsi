"""Pure-stdlib static and optional live Docker Compose smoke validator (R-DEPLOY-6)."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

_REQUIRED_DEPLOY_FILES: tuple[str, ...] = (
    ".dockerignore",
    "docker-compose.yml",
    "docker-compose.gpu.yml",
    "deploy/Dockerfile.api",
    "deploy/Dockerfile.web",
    "deploy/nginx.conf",
)

_LOOPBACK_PROTO_PORT_RE = re.compile(
    r"(?i)\b(?:https?|socks5h?|socks4a?)://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}\b"
)
_EXTERNAL_URL_RE = re.compile(r"https?://[^\s;\"']+")
_FORBIDDEN_DOCKER_SOCK = "docker" + ".sock"
_FORBIDDEN_WILDCARD_BIND = "0.0.0.0" + ":8080"
_YAML_SECTION_RE = re.compile(r"^([A-Za-z0-9_-]+):\s*$")


def allocate_free_port(host: str = "127.0.0.1") -> int:
    """Bind an ephemeral TCP port on host and return it."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        sock.listen(1)
        addr = sock.getsockname()
        return int(addr[1])


def _extract_compose_service_block(compose_text: str, service_name: str) -> str:
    """Extract a top-level service block under `services:` using indentation rules."""
    lines = compose_text.splitlines()
    in_services = False
    capturing = False
    block_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            if capturing:
                block_lines.append(line)
            continue

        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            if capturing:
                break
            in_services = stripped == "services:"
            continue

        if in_services and indent == 2:
            match = _YAML_SECTION_RE.match(stripped)
            if match is not None:
                if capturing:
                    break
                if match.group(1) == service_name:
                    capturing = True
                    continue

        if capturing:
            block_lines.append(line)

    return "\n".join(block_lines)


def _validate_dockerignore(text: str, errors: list[str]) -> None:
    entries = {
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    required = (
        ".git/",
        ".venv/",
        "workspace/",
        "frontend/node_modules/",
        "frontend/dist/",
        ".agents/handoff/",
        "HANDOFF.md",
        ".env",
        "*.sqlite*",
        "__pycache__/",
        ".pytest_cache/",
        ".mypy_cache/",
    )
    for item in required:
        if item not in entries:
            errors.append(f".dockerignore missing required exclusion `{item}`")
    for forbidden in ("docs/", "docs/openapi.json", "src/", "frontend/"):
        if forbidden in entries:
            errors.append(f".dockerignore must not exclude `{forbidden}`")


def _validate_dockerfile_api(text: str, errors: list[str]) -> None:
    from_count = sum(
        1 for ln in text.splitlines() if ln.strip().upper().startswith("FROM ")
    )
    if from_count < 2:
        errors.append("deploy/Dockerfile.api must be multi-stage (>= 2 FROM statements)")
    required_tokens = (
        "git",
        "ca-certificates",
        "ARG INSTALL_GPU=false",
        "uv sync --frozen --no-dev --extra gpu",
        "uv sync --frozen --no-dev",
        "10001",
        "--home-dir /tmp",
        "--no-create-home",
        "8000",
        "rsi",
        "serve",
    )
    for token in required_tokens:
        if token not in text:
            errors.append(f"deploy/Dockerfile.api missing required token `{token}`")
    if re.search(r"(?m)^\s*USER\s+(?:rsi|10001)\b", text) is None:
        errors.append("deploy/Dockerfile.api missing non-root USER rsi/10001")


def _validate_dockerfile_web(text: str, errors: list[str]) -> None:
    required_tokens = (
        "FROM node:20-alpine",
        "FROM nginxinc/nginx-unprivileged:1.27-alpine",
        'VITE_API_BASE_URL=""',
        "docs/openapi.json",
        "npm ci",
        "npm run check:api",
        "npm run typecheck",
        "npm run build",
        "deploy/nginx.conf",
        "frontend/dist",
        "8080",
    )
    for token in required_tokens:
        if token not in text:
            errors.append(f"deploy/Dockerfile.web missing required token `{token}`")
    if re.search(r"(?m)^\s*USER\s+(?:nginx|101)\b", text) is None:
        errors.append("deploy/Dockerfile.web missing non-root USER nginx/101")


def _validate_nginx_conf(text: str, errors: list[str]) -> None:
    required_tokens = (
        "server_tokens off;",
        "client_max_body_size 1m;",
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "X-Content-Type-Options",
        "nosniff",
        "X-Frame-Options",
        "DENY",
        "/nginx-health",
        "return 200",
        "return 404;",
        "proxy_http_version 1.1;",
        'proxy_set_header Connection "";',
        "proxy_buffering off;",
        "proxy_cache off;",
        "proxy_request_buffering off;",
        "gzip off;",
        "proxy_read_timeout 3600s;",
        "add_header X-Accel-Buffering no always;",
        "$http_authorization",
        "$http_last_event_id",
        "location /api/",
        "http://api:8000",
        "try_files $uri $uri/ /index.html;",
    )
    for token in required_tokens:
        if token not in text:
            errors.append(f"deploy/nginx.conf missing required directive `{token}`")

    if re.search(r"location\s+~\s+\^/\(docs\|redoc\|openapi\\\.json\)", text) is None:
        errors.append("deploy/nginx.conf missing 404 block for /docs, /redoc, /openapi.json")
    if (
        re.search(
            r"location\s+~\s+\^/api/v1/jobs/\[\^/\]\+/\(\?:events\|stream\)\$",
            text,
        )
        is None
    ):
        errors.append("deploy/nginx.conf missing dedicated SSE location for jobs events/stream")

    for url in _EXTERNAL_URL_RE.findall(text):
        if not url.startswith("http://api:8000"):
            errors.append(f"deploy/nginx.conf contains disallowed URL `{url}`")


def _validate_compose_files(base_text: str, gpu_text: str, errors: list[str]) -> None:
    api_block = _extract_compose_service_block(base_text, "api")
    web_block = _extract_compose_service_block(base_text, "web")
    if not api_block:
        errors.append("docker-compose.yml missing `services.api`")
    if not web_block:
        errors.append("docker-compose.yml missing `services.web`")

    for svc_name, block in (("api", api_block), ("web", web_block)):
        if not block:
            continue
        if "read_only: true" not in block:
            errors.append(f"docker-compose.yml service `{svc_name}` missing `read_only: true`")
        if "no-new-privileges:true" not in block:
            errors.append(
                f"docker-compose.yml service `{svc_name}` missing `no-new-privileges:true`"
            )
        if "rsi_internal" not in block:
            errors.append(f"docker-compose.yml service `{svc_name}` missing `rsi_internal` network")

    if api_block:
        if re.search(r"(?m)^\s{4}ports:", api_block) is not None:
            errors.append("docker-compose.yml service `api` must not publish host `ports:`")
        for token in (
            "deploy/Dockerfile.api",
            'INSTALL_GPU: "false"',
            "path: .env",
            "required: false",
            "./configs:/app/configs:ro",
            "./eval_readonly:/app/eval_readonly:ro",
            "./harnesses:/app/harnesses:ro",
            "./knowledge:/app/knowledge:ro",
            "rsi_workspace:/app/workspace",
            "/tmp",
            "http.client.HTTPConnection",
        ):
            if token not in api_block:
                errors.append(f"docker-compose.yml service `api` missing `{token}`")

    if web_block:
        for token in (
            "deploy/Dockerfile.web",
            "${RSI_WEB_BIND_IP:-127.0.0.1}:${RSI_WEB_PORT:-8080}:8080",
            "condition: service_healthy",
            "/tmp",
            "/var/cache/nginx",
            "nc -z localhost 8080",
        ):
            if token not in web_block:
                errors.append(f"docker-compose.yml service `web` missing `{token}`")

    if "rsi_workspace:" not in base_text:
        errors.append("docker-compose.yml missing top-level `rsi_workspace:` volume")

    for token in (
        'INSTALL_GPU: "true"',
        'shm_size: "4g"',
        "NVIDIA_DRIVER_CAPABILITIES=compute,utility",
        "RSI_RUNTIME_PROFILE=live_gpu",
        "driver: nvidia",
        "capabilities: [gpu]",
    ):
        if token not in gpu_text:
            errors.append(f"docker-compose.gpu.yml missing `{token}`")


def validate_static_deployment(
    repo_root: Path,
    *,
    run_compose_config: bool = True,
) -> list[str]:
    """Validate all MS15 deployment files statically without requiring a Docker daemon."""
    resolved = repo_root.resolve()
    errors: list[str] = []
    contents: dict[str, str] = {}

    for rel_path in _REQUIRED_DEPLOY_FILES:
        file_path = resolved / rel_path
        if not file_path.is_file():
            errors.append(f"Missing required deployment file `{rel_path}`")
            continue
        text = file_path.read_text(encoding="utf-8")
        contents[rel_path] = text
        if _FORBIDDEN_DOCKER_SOCK in text:
            errors.append(f"Forbidden `{_FORBIDDEN_DOCKER_SOCK}` reference in `{rel_path}`")
        if _FORBIDDEN_WILDCARD_BIND in text:
            errors.append(f"Forbidden `{_FORBIDDEN_WILDCARD_BIND}` bind in `{rel_path}`")
        loopback_matches = _LOOPBACK_PROTO_PORT_RE.findall(text)
        if loopback_matches:
            errors.append(
                f"Hardcoded loopback protocol+port URL {loopback_matches} in `{rel_path}`"
            )

    if ".dockerignore" in contents:
        _validate_dockerignore(contents[".dockerignore"], errors)
    if "deploy/Dockerfile.api" in contents:
        _validate_dockerfile_api(contents["deploy/Dockerfile.api"], errors)
    if "deploy/Dockerfile.web" in contents:
        _validate_dockerfile_web(contents["deploy/Dockerfile.web"], errors)
    if "deploy/nginx.conf" in contents:
        _validate_nginx_conf(contents["deploy/nginx.conf"], errors)
    if "docker-compose.yml" in contents and "docker-compose.gpu.yml" in contents:
        _validate_compose_files(
            contents["docker-compose.yml"], contents["docker-compose.gpu.yml"], errors
        )

    if run_compose_config and not errors and shutil.which("docker") is not None:
        for cmd in (
            ["docker", "compose", "-f", "docker-compose.yml", "config", "--quiet"],
            [
                "docker",
                "compose",
                "-f",
                "docker-compose.yml",
                "-f",
                "docker-compose.gpu.yml",
                "config",
                "--quiet",
            ],
        ):
            proc = subprocess.run(
                cmd,
                cwd=resolved,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip()
                errors.append(f"`{' '.join(cmd)}` failed: {detail}")

    return errors


def _docker_daemon_available(repo_root: Path) -> bool:
    if shutil.which("docker") is None:
        return False
    proc = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    return proc.returncode == 0


def _http_request(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    read_limit: int | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(host, port, timeout=10.0)
    try:
        conn.request(method, path, body=body, headers=dict(headers or {}))
        resp = conn.getresponse()
        raw = resp.read() if read_limit is None else resp.read(read_limit)
        resp_headers = {
            k.lower(): v
            for k in (
                "content-type",
                "content-security-policy",
                "x-content-type-options",
                "x-frame-options",
                "x-accel-buffering",
            )
            for v in [resp.getheader(k)]
            if v is not None
        }
        return resp.status, resp_headers, raw
    finally:
        conn.close()


def _wait_http_200(host: str, port: int, path: str, *, timeout_sec: float = 90.0) -> None:
    deadline = time.monotonic() + timeout_sec
    last_err = ""
    while time.monotonic() < deadline:
        try:
            status, _headers, _body = _http_request(host, port, "GET", path)
            if status == 200:
                return
            last_err = f"HTTP {status}"
        except OSError as exc:
            last_err = str(exc)
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for {path} on {host}:{port} ({last_err})")


def run_live_smoke(repo_root: Path) -> dict[str, object]:
    """Build and start Compose stack on ephemeral port, probe endpoints, and always tear down."""
    resolved = repo_root.resolve()
    port = allocate_free_port("127.0.0.1")
    token = secrets.token_urlsafe(24)
    project = f"rsi_smoke_{os.getpid()}_{port}"

    env = dict(os.environ)
    env["RSI_WEB_BIND_IP"] = "127.0.0.1"
    env["RSI_WEB_PORT"] = str(port)
    env["RSI_API_TOKEN"] = token
    env["RSI_PROVIDER"] = "mock"
    env["RSI_RUNTIME_PROFILE"] = "ci_mock"
    env["RSI_SANDBOX_MODE"] = "subprocess_pgroup"

    base_cmd = ["docker", "compose", "-p", project, "-f", "docker-compose.yml"]
    try:
        up_proc = subprocess.run(
            [*base_cmd, "up", "-d", "--build"],
            cwd=resolved,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if up_proc.returncode != 0:
            raise RuntimeError(
                f"docker compose up failed ({up_proc.returncode}): {up_proc.stderr.strip()}"
            )

        _wait_http_200("127.0.0.1", port, "/nginx-health")
        _wait_http_200("127.0.0.1", port, "/api/v1/health")

        nginx_proc = subprocess.run(
            [*base_cmd, "exec", "-T", "web", "nginx", "-t"],
            cwd=resolved,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if nginx_proc.returncode != 0:
            raise RuntimeError(f"nginx -t failed: {nginx_proc.stderr.strip()}")

        spa_status, spa_headers, spa_body = _http_request("127.0.0.1", port, "GET", "/")
        if spa_status != 200 or b"<html" not in spa_body.lower():
            raise RuntimeError(f"SPA root probe failed: status={spa_status}")
        csp = spa_headers.get("content-security-policy", "")
        if "default-src 'self'" not in csp or "connect-src 'self'" not in csp:
            raise RuntimeError(f"Missing strict CSP header on /: {csp!r}")
        if spa_headers.get("x-content-type-options") != "nosniff":
            raise RuntimeError("Missing X-Content-Type-Options: nosniff on /")
        if spa_headers.get("x-frame-options") != "DENY":
            raise RuntimeError("Missing X-Frame-Options: DENY on /")

        docs_status, _docs_h, _docs_b = _http_request("127.0.0.1", port, "GET", "/docs")
        if docs_status != 404:
            raise RuntimeError(f"Expected 404 for /docs, got {docs_status}")

        unauth_status, _unauth_h, _unauth_b = _http_request(
            "127.0.0.1", port, "POST", "/api/v1/manifest/verify", body=b"{}",
            headers={"Content-Type": "application/json"},
        )
        if unauth_status != 401:
            raise RuntimeError(f"Expected 401 for unauthenticated verify, got {unauth_status}")

        auth_headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        auth_status, _auth_h, auth_body = _http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/v1/manifest/verify",
            body=b"{}",
            headers=auth_headers,
        )
        if auth_status != 200:
            raise RuntimeError(f"Expected 200 for authenticated verify, got {auth_status}")
        auth_json = json.loads(auth_body.decode("utf-8"))
        if not auth_json.get("ok") or not auth_json.get("data", {}).get("verified"):
            raise RuntimeError(f"Unexpected manifest verify payload: {auth_json}")

        job_payload = json.dumps(
            {"benchmark_id": "ood_vision", "mock": True, "mock_delay_ms": 50}
        ).encode("utf-8")
        job_status, _job_h, job_body = _http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/v1/tracks/track_b_vision/baseline",
            body=job_payload,
            headers=auth_headers,
        )
        if job_status != 202:
            raise RuntimeError(f"Expected 202 for mock baseline job, got {job_status}")
        job_id = str(json.loads(job_body.decode("utf-8"))["data"]["job_id"])

        sse_status, sse_headers, _sse_sample = _http_request(
            "127.0.0.1",
            port,
            "GET",
            f"/api/v1/jobs/{job_id}/events",
            headers={"Authorization": f"Bearer {token}"},
            read_limit=256,
        )
        if sse_status != 200:
            raise RuntimeError(f"Expected 200 for SSE stream, got {sse_status}")
        if "text/event-stream" not in sse_headers.get("content-type", ""):
            raise RuntimeError(f"Unexpected SSE Content-Type: {sse_headers}")
        if sse_headers.get("x-accel-buffering") != "no":
            raise RuntimeError(f"Missing X-Accel-Buffering: no on SSE: {sse_headers}")

        oversized_body = b"x" * (1_048_576 + 64)
        big_status, _big_h, _big_b = _http_request(
            "127.0.0.1",
            port,
            "POST",
            "/api/v1/manifest/verify",
            body=oversized_body,
            headers=auth_headers,
        )
        if big_status != 413:
            raise RuntimeError(f"Expected 413 for oversized body, got {big_status}")

        return {
            "status": "LIVE_SMOKE_PASSED",
            "web_port": port,
            "spa_status": spa_status,
            "docs_status": docs_status,
            "unauth_status": unauth_status,
            "verify_status": auth_status,
            "sse_status": sse_status,
            "body_limit_status": big_status,
        }
    finally:
        subprocess.run(
            [*base_cmd, "down", "-v"],
            cwd=resolved,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pure-stdlib MS15 Docker/Compose/Nginx deployment validator (R-DEPLOY-6)"
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--static-only",
        action="store_true",
        help="Run static config and security validation only.",
    )
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Run live Docker Compose build, proxy, SSE, auth, and 413 smoke checks.",
    )
    mode_group.add_argument(
        "--auto",
        action="store_true",
        help="Run static checks and live smoke if Docker daemon is available (default).",
    )
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args(list(argv) if argv is not None else None)

    errors = validate_static_deployment(args.repo_root, run_compose_config=True)
    if errors:
        payload = {"passed": False, "status": "STATIC_CHECK_FAILED", "errors": errors}
        print(json.dumps(payload, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    if args.static_only:
        print(json.dumps({"passed": True, "status": "STATIC_CHECK_PASSED"}, indent=2))
        return 0

    if args.live:
        try:
            live_report = run_live_smoke(args.repo_root)
        except Exception as exc:
            print(
                json.dumps({"passed": False, "status": "LIVE_SMOKE_FAILED", "error": str(exc)}),
                file=sys.stderr,
            )
            return 1
        print(json.dumps({"passed": True, **live_report}, indent=2))
        return 0

    if not _docker_daemon_available(args.repo_root):
        print(
            json.dumps(
                {
                    "passed": True,
                    "status": "CONTAINER_SMOKE_DEFERRED_NO_DOCKER_DAEMON",
                    "static_ok": True,
                },
                indent=2,
            )
        )
        return 0

    try:
        live_report = run_live_smoke(args.repo_root)
    except Exception as exc:
        print(
            json.dumps({"passed": False, "status": "LIVE_SMOKE_FAILED", "error": str(exc)}),
            file=sys.stderr,
        )
        return 1
    print(json.dumps({"passed": True, **live_report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
