"""Blind unit tests for MS15 deployment stack and pure-stdlib smoke checker (R-DEPLOY-1..6)."""

from __future__ import annotations

import ast
import http.client
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_FILES = (
    ".dockerignore",
    "docker-compose.yml",
    "docker-compose.gpu.yml",
    "deploy/Dockerfile.api",
    "deploy/Dockerfile.web",
    "deploy/nginx.conf",
    "scripts/smoke_deploy_check.py",
)

_LOOPBACK_PROTO_PORT_RE = re.compile(
    r"(?i)\bhttps?://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}\b"
)


def _read_text(rel_path: str) -> str:
    path = REPO_ROOT / rel_path
    assert path.is_file(), f"Missing required MS15 file: {rel_path}"
    return path.read_text(encoding="utf-8")


def test_dockerignore_excludes_secrets_caches_and_preserves_openapi() -> None:
    text = _read_text(".dockerignore")
    lines = {
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    required_excludes = {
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
    }
    missing = required_excludes - lines
    assert not missing, f".dockerignore missing exclusions: {sorted(missing)}"
    assert "docs/openapi.json" not in lines
    assert "docs/" not in lines
    assert "src/" not in lines


def test_dockerfile_api_multistage_non_root_gpu_arg_and_serve_entrypoint() -> None:
    text = _read_text("deploy/Dockerfile.api")
    from_lines = [ln for ln in text.splitlines() if ln.strip().upper().startswith("FROM ")]
    assert len(from_lines) >= 2, "Dockerfile.api must be multi-stage (R-DEPLOY-1)"
    assert "git" in text
    assert "ca-certificates" in text
    assert "ARG INSTALL_GPU=false" in text
    assert "uv sync --frozen --no-dev --extra gpu" in text
    assert "uv sync --frozen --no-dev" in text
    assert "10001" in text
    assert "--home-dir /tmp" in text
    assert "--no-create-home" in text
    assert re.search(r"(?m)^\s*USER\s+(?:rsi|10001)\b", text) is not None
    assert "8000" in text
    assert "rsi" in text and "serve" in text


def test_dockerfile_web_multistage_unprivileged_nginx_and_api_check() -> None:
    text = _read_text("deploy/Dockerfile.web")
    assert "FROM node:20-alpine" in text
    assert "FROM nginxinc/nginx-unprivileged:1.27-alpine" in text
    assert 'VITE_API_BASE_URL=""' in text
    assert "docs/openapi.json" in text
    assert "npm ci" in text
    assert "npm run check:api" in text
    assert "npm run typecheck" in text
    assert "npm run build" in text
    assert "8080" in text
    assert "deploy/nginx.conf" in text
    assert "frontend/dist" in text
    assert re.search(r"(?m)^\s*USER\s+(?:nginx|101)\b", text) is not None


def test_nginx_conf_security_headers_sse_and_proxy_invariants() -> None:
    text = _read_text("deploy/nginx.conf")
    assert "server_tokens off;" in text
    assert "client_max_body_size 1m;" in text
    assert "default-src 'self'" in text
    assert "script-src 'self'" in text
    assert "style-src 'self' 'unsafe-inline'" in text
    assert "img-src 'self' data:" in text
    assert "font-src 'self'" in text
    assert "connect-src 'self'" in text
    assert "frame-ancestors 'none'" in text
    assert "base-uri 'self'" in text
    assert "X-Content-Type-Options" in text and "nosniff" in text
    assert "X-Frame-Options" in text and "DENY" in text
    assert "/nginx-health" in text and "return 200" in text
    assert re.search(r"location\s+~\s+\^/\(docs\|redoc\|openapi\\\.json\)", text) is not None
    assert "return 404;" in text

    sse_match = re.search(
        r"location\s+~\s+\^/api/v1/jobs/\[\^/\]\+/\(\?:events\|stream\)\$\s*\{([^}]+)\}",
        text,
        flags=re.DOTALL,
    )
    assert sse_match is not None, "Missing dedicated SSE location matching /events and /stream"
    sse_block = sse_match.group(1)
    for directive in (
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
        "proxy_pass http://api:8000;",
    ):
        assert directive in sse_block, f"SSE location missing {directive!r}"

    assert "location /api/" in text
    assert "http://api:8000" in text
    assert "try_files $uri $uri/ /index.html;" in text

    external_urls = re.findall(r"https?://[^\s;\"']+", text)
    assert external_urls and all(u.startswith("http://api:8000") for u in external_urls), (
        f"Unexpected external/CDN URLs in nginx.conf: {external_urls}"
    )


def test_docker_compose_base_and_gpu_overlay_contracts() -> None:
    base_raw = _read_text("docker-compose.yml")
    gpu_raw = _read_text("docker-compose.gpu.yml")
    base: dict[str, Any] = yaml.safe_load(base_raw)
    gpu: dict[str, Any] = yaml.safe_load(gpu_raw)

    assert "services" in base and set(base["services"].keys()) == {"api", "web"}
    assert "networks" in base and "rsi_internal" in base["networks"]
    assert "volumes" in base and "rsi_workspace" in base["volumes"]

    api = base["services"]["api"]
    web = base["services"]["web"]

    for svc_name, svc in (("api", api), ("web", web)):
        assert svc.get("read_only") is True, f"{svc_name} must set read_only: true"
        assert "no-new-privileges:true" in svc.get("security_opt", []), (
            f"{svc_name} must set no-new-privileges:true"
        )
        assert svc.get("networks") == ["rsi_internal"] or "rsi_internal" in svc.get("networks", {})

    assert "ports" not in api, "api must NOT expose host ports"
    assert api.get("build", {}).get("dockerfile") == "deploy/Dockerfile.api"
    assert api.get("build", {}).get("args", {}).get("INSTALL_GPU") == "false"

    env_files = api.get("env_file", [])
    assert any(
        isinstance(item, dict) and item.get("path") == ".env" and item.get("required") is False
        for item in env_files
    )

    api_vols = set(api.get("volumes", []))
    for required_mount in (
        "./configs:/app/configs:ro",
        "./eval_readonly:/app/eval_readonly:ro",
        "./harnesses:/app/harnesses:ro",
        "./knowledge:/app/knowledge:ro",
        "rsi_workspace:/app/workspace",
    ):
        assert required_mount in api_vols, f"api missing volume {required_mount}"

    assert "/tmp" in api.get("tmpfs", [])
    api_hc_text = json.dumps(api.get("healthcheck", {}))
    assert "http.client.HTTPConnection" in api_hc_text
    assert "8000" in api_hc_text

    assert web.get("build", {}).get("dockerfile") == "deploy/Dockerfile.web"
    assert web.get("ports") == ["${RSI_WEB_BIND_IP:-127.0.0.1}:${RSI_WEB_PORT:-8080}:8080"]
    assert web.get("depends_on", {}).get("api", {}).get("condition") == "service_healthy"
    web_tmpfs = set(web.get("tmpfs", []))
    assert "/tmp" in web_tmpfs
    assert "/var/cache/nginx" in web_tmpfs
    web_hc_text = json.dumps(web.get("healthcheck", {}))
    assert "nc -z localhost 8080" in web_hc_text

    gpu_api = gpu.get("services", {}).get("api", {})
    assert gpu_api.get("build", {}).get("args", {}).get("INSTALL_GPU") == "true"
    assert gpu_api.get("shm_size") == "4g"
    gpu_env = gpu_api.get("environment", [])
    assert "NVIDIA_DRIVER_CAPABILITIES=compute,utility" in gpu_env
    assert "RSI_RUNTIME_PROFILE=live_gpu" in gpu_env
    devices = (
        gpu_api.get("deploy", {}).get("resources", {}).get("reservations", {}).get("devices", [])
    )
    assert devices == [{"driver": "nvidia", "count": 1, "capabilities": ["gpu"]}]


def test_zero_docker_sock_and_zero_loopback_proto_port_literals() -> None:
    for rel_path in DEPLOY_FILES:
        text = _read_text(rel_path)
        assert "docker.sock" not in text, f"Forbidden docker.sock reference in {rel_path}"
        assert "0.0.0.0:8080" not in text, f"Forbidden 0.0.0.0 host bind in {rel_path}"
        matches = _LOOPBACK_PROTO_PORT_RE.findall(text)
        assert not matches, f"Hardcoded loopback protocol+port URL {matches} in {rel_path}"


def test_docker_compose_config_cli_validation_when_available() -> None:
    if shutil.which("docker") is None:
        pytest.skip("docker CLI not installed")
    for args in (
        ["docker", "compose", "-f", "docker-compose.yml", "config"],
        ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.gpu.yml", "config"],
    ):
        proc = subprocess.run(
            args,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        assert proc.returncode == 0, f"{' '.join(args)} failed: {proc.stderr}"


def test_smoke_deploy_check_is_pure_stdlib_and_passes_static_only() -> None:
    smoke_path = REPO_ROOT / "scripts" / "smoke_deploy_check.py"
    source = smoke_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename="scripts/smoke_deploy_check.py")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                assert top in sys.stdlib_module_names, f"Non-stdlib import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "Relative imports forbidden in smoke_deploy_check.py"
            assert node.module is not None
            top = node.module.split(".")[0]
            assert top in sys.stdlib_module_names, f"Non-stdlib from-import: {node.module}"

    assert "tracks." not in source and "eval_readonly." not in source

    proc = subprocess.run(
        [sys.executable, str(smoke_path), "--static-only", "--repo-root", str(REPO_ROOT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, f"--static-only failed:\n{proc.stdout}\n{proc.stderr}"


def test_smoke_deploy_check_static_rejects_broken_compose(tmp_path: Path) -> None:
    import scripts.smoke_deploy_check as smoke_mod

    for rel in DEPLOY_FILES[:-1]:
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text((REPO_ROOT / rel).read_text(encoding="utf-8"), encoding="utf-8")

    bad_compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8").replace(
        "no-new-privileges:true", "privileged:true"
    )
    (tmp_path / "docker-compose.yml").write_text(bad_compose, encoding="utf-8")

    errors = smoke_mod.validate_static_deployment(tmp_path, run_compose_config=False)
    assert errors, "Expected static validation errors for insecure compose"
    assert any("no-new-privileges" in err for err in errors)


def test_smoke_deploy_check_auto_defers_cleanly_when_no_docker_daemon(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import scripts.smoke_deploy_check as smoke_mod

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["docker", "info"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Cannot connect to daemon")
        if cmd[:2] == ["docker", "compose"] and "config" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="services:\n", stderr="")
        raise AssertionError(f"Unexpected subprocess call: {cmd}")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/docker")

    rc = smoke_mod.main(["--auto", "--repo-root", str(REPO_ROOT)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "CONTAINER_SMOKE_DEFERRED_NO_DOCKER_DAEMON" in captured.out


def test_smoke_deploy_check_live_runs_checks_and_always_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import scripts.smoke_deploy_check as smoke_mod

    commands_seen: list[list[str]] = []
    captured_envs: list[dict[str, str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands_seen.append(list(cmd))
        env = kwargs.get("env")
        if isinstance(env, dict):
            captured_envs.append(dict(env))
        return subprocess.CompletedProcess(cmd, 0, stdout="syntax is ok\n", stderr="")

    class FakeResponse:
        def __init__(
            self,
            status: int,
            body: bytes,
            headers: dict[str, str] | None = None,
        ) -> None:
            self.status = status
            self._body = body
            self._headers = headers or {}
            self._stream = io.BytesIO(body)

        def read(self, amt: int | None = None) -> bytes:
            return self._stream.read() if amt is None else self._stream.read(amt)

        def getheader(self, name: str, default: str | None = None) -> str | None:
            for k, v in self._headers.items():
                if k.lower() == name.lower():
                    return v
            return default

    class FakeHTTPConnection:
        def __init__(self, host: str, port: int, timeout: float = 5.0) -> None:
            self.host = host
            self.port = port
            self.timeout = timeout
            self._last_req: tuple[str, str, dict[str, str], bytes] = ("GET", "/", {}, b"")

        def request(
            self,
            method: str,
            url: str,
            body: bytes | str | None = None,
            headers: dict[str, str] | None = None,
        ) -> None:
            raw = body.encode("utf-8") if isinstance(body, str) else (body or b"")
            self._last_req = (method, url, headers or {}, raw)

        def getresponse(self) -> FakeResponse:
            method, url, headers, raw = self._last_req
            auth = headers.get("Authorization", "")
            if url == "/nginx-health":
                return FakeResponse(200, b"ok\n")
            if url == "/api/v1/health":
                return FakeResponse(200, json.dumps({"ok": True}).encode("utf-8"))
            if url == "/":
                return FakeResponse(
                    200,
                    b"<!doctype html><html><body><div id='root'></div></body></html>",
                    {
                        "Content-Security-Policy": (
                            "default-src 'self'; script-src 'self'; "
                            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                            "base-uri 'self'"
                        ),
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "DENY",
                    },
                )
            if url == "/docs":
                return FakeResponse(404, b"not found")
            if url == "/api/v1/manifest/verify":
                if len(raw) > 1048576:
                    return FakeResponse(413, b"too large")
                if not auth.startswith("Bearer "):
                    return FakeResponse(401, b"unauthorized")
                return FakeResponse(
                    200,
                    json.dumps({"ok": True, "data": {"verified": True}}).encode("utf-8"),
                )
            if url == "/api/v1/tracks/track_b/baseline" and method == "POST":
                payload = json.loads(raw.decode("utf-8"))
                assert payload["benchmark_id"] == "ood_bench_vision"
                return FakeResponse(
                    202,
                    json.dumps({"ok": True, "data": {"job_id": "job_smoke_1"}}).encode("utf-8"),
                )
            if url == "/api/v1/jobs/job_smoke_1/events":
                return FakeResponse(
                    200,
                    b"event: heartbeat\ndata: {}\n\n",
                    {
                        "Content-Type": "text/event-stream; charset=utf-8",
                        "X-Accel-Buffering": "no",
                    },
                )
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")

        def close(self) -> None:
            return None

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/docker")
    monkeypatch.setattr(http.client, "HTTPConnection", FakeHTTPConnection)
    monkeypatch.setattr(smoke_mod, "allocate_free_port", lambda host="127.0.0.1": 45123)

    rc = smoke_mod.main(["--live", "--repo-root", str(REPO_ROOT)])
    assert rc == 0
    assert any("up" in c and "-d" in c and "--build" in c for c in commands_seen)
    assert any("exec" in c and "nginx" in c and "-t" in c for c in commands_seen)
    assert commands_seen[-1][-2:] == ["down", "-v"]
    assert captured_envs
    assert any(
        env.get("RSI_API_TOKEN") and len(env["RSI_API_TOKEN"]) >= 16 for env in captured_envs
    )
    assert any(env.get("RSI_WEB_PORT") == "45123" for env in captured_envs)
