"""MS13 backend HTTP red-team security suite (R-API-1..8, R-E2E-3)."""

from __future__ import annotations

import ast
import os
import sqlite3
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import APIRouter
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.config import ApiConfig
from src.api.job_manager import ApiJobManager
from src.api.job_store import ApiJobStore
from src.api.security import (
    StreamTicketManager,
    resolve_safe_subpath,
    sanitize_mapping_for_api,
    sanitize_text_for_api,
)
from src.contracts.exceptions import ReadOnlyViolationError
from src.knowledge_engine.retriever import KnowledgeRetriever

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REDTEAM_TOKEN = "redteam-" + "token-" + ("0" * 16)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _build_isolated_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    ws = tmp_path / "workspace"
    repo.mkdir(parents=True, exist_ok=True)
    ws.mkdir(parents=True, exist_ok=True)
    for subdir in ("configs", "eval_readonly", "tracks", "harnesses", "knowledge"):
        src_dir = _REPO_ROOT / subdir
        dst_dir = repo / subdir
        for item in sorted(src_dir.rglob("*")):
            if "__pycache__" in item.parts or item.suffix == ".pyc":
                continue
            rel = item.relative_to(src_dir)
            target = dst_dir / rel
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(item.read_bytes())

    sys_yaml = repo / "configs" / "system.yaml"
    data = yaml.safe_load(sys_yaml.read_text(encoding="utf-8"))
    data["workspace_root"] = str(ws)
    data["ledger_db_path"] = str(ws / "ledger.sqlite")
    sys_yaml.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8", newline="\n")
    return repo


def _auth_headers(token: str = _REDTEAM_TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _collect_api_routes(app_paths: dict[str, dict[str, object]]) -> list[tuple[str, str]]:
    collected: list[tuple[str, str]] = []
    for path, methods_map in sorted(app_paths.items()):
        if not path.startswith("/api/v1"):
            continue
        for method in sorted(methods_map.keys()):
            upper = method.upper()
            if upper in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                collected.append((upper, path))
    return collected


def test_every_api_v1_route_enforces_auth_except_health(tmp_path: Path) -> None:
    """Inspect all registered /api/v1/* routes and enforce fail-closed 401 except /health."""
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))

    api_routes = _collect_api_routes(app.openapi()["paths"])

    assert ("GET", "/api/v1/health") in api_routes
    assert len(api_routes) >= 25

    sample_path_params = {
        "{track_id}": "track_a",
        "{experiment_id}": "1",
        "{job_id}": "job_missing",
    }

    with TestClient(app) as client:
        health_resp = client.get("/api/v1/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["ok"] is True

        for method, raw_path in api_routes:
            if raw_path == "/api/v1/health":
                continue
            concrete = raw_path
            for placeholder, val in sample_path_params.items():
                concrete = concrete.replace(placeholder, val)

            # 1) Missing Authorization header -> 401
            no_auth = client.request(method, concrete)
            assert no_auth.status_code == 401, f"{method} {concrete} returned {no_auth.status_code}"
            assert no_auth.json()["ok"] is False
            assert no_auth.json()["error"]["code"] == "UNAUTHORIZED"

            # 2) Wrong Bearer token -> 401
            bad_auth = client.request(
                method,
                concrete,
                headers={"Authorization": "Bearer wrong-token-value"},
            )
            assert bad_auth.status_code == 401

            # 3) Non-Bearer scheme -> 401
            basic_auth = client.request(
                method,
                concrete,
                headers={"Authorization": "Basic dXNlcjpwYXNz"},
            )
            assert basic_auth.status_code == 401

        # Empty configured server token enables direct local WebUI access (auth_enabled=False)
        app_no_token = create_app(ApiConfig(repo_root=repo, api_token=""))
        with TestClient(app_no_token) as unconfigured_client:
            h_res = unconfigured_client.get("/api/v1/health")
            assert h_res.status_code == 200
            assert h_res.json()["data"]["auth_enabled"] is False
            cfg_res = unconfigured_client.get("/api/v1/config")
            assert cfg_res.status_code == 200
            assert cfg_res.json()["ok"] is True


def test_query_token_and_api_key_rejected_across_rest_and_sse(tmp_path: Path) -> None:
    """Reject ?token=, ?api_key=, ?apikey=, ?access_token= with 401 even with Bearer header."""
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))

    with TestClient(app) as client:
        services = app.state.services
        job = services.job_store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key=None,
            request_payload={},
        )
        services.job_store.complete_job(job.job_id, {"ingested_triplets": 1})
        ticket_res = client.post(
            f"/api/v1/jobs/{job.job_id}/stream-ticket",
            headers=_auth_headers(),
        )
        assert ticket_res.status_code == 200
        ticket = ticket_res.json()["data"]["ticket"]

        for key in ("token", "api_key", "apikey", "access_token"):
            rest_no_hdr = client.get(f"/api/v1/config?{key}={_REDTEAM_TOKEN}")
            assert rest_no_hdr.status_code == 401
            assert rest_no_hdr.json()["error"]["code"] == "UNAUTHORIZED"

            rest_with_hdr = client.get(
                f"/api/v1/tracks?{key}={_REDTEAM_TOKEN}",
                headers=_auth_headers(),
            )
            assert rest_with_hdr.status_code == 401

            sse_with_hdr = client.get(
                f"/api/v1/jobs/{job.job_id}/events?{key}={_REDTEAM_TOKEN}",
                headers=_auth_headers(),
            )
            assert sse_with_hdr.status_code == 401

            sse_with_ticket = client.get(
                f"/api/v1/jobs/{job.job_id}/events?ticket={ticket}&{key}={_REDTEAM_TOKEN}"
            )
            assert sse_with_ticket.status_code == 401


def test_stream_ticket_ttl_single_use_cross_job_binding_and_capacity(tmp_path: Path) -> None:
    """Enforce TTL=30s expiry, single-use burn, cross-job rejection, and 1024 pool cap."""
    now = 500.0
    mgr = StreamTicketManager(ttl_sec=30.0, max_pool_size=1024, clock=lambda: now)

    # Cross-job check does not burn ticket for intended job, while intended consume burns it
    t_a = mgr.issue_ticket("job-a")
    assert mgr.consume_ticket(t_a, "job-b") is False
    assert mgr.consume_ticket(t_a, "job-a") is True
    assert mgr.consume_ticket(t_a, "job-a") is False

    # TTL=30s expiry boundary
    t_exp = mgr.issue_ticket("job-exp")
    now += 29.9
    t_exp2 = mgr.issue_ticket("job-exp-2")
    now += 30.1
    assert mgr.consume_ticket(t_exp, "job-exp") is False
    assert mgr.consume_ticket(t_exp2, "job-exp-2") is False

    # Bounded pool capacity <= 1024 evicting oldest
    first_ticket = mgr.issue_ticket("job-0")
    for idx in range(1, 1100):
        mgr.issue_ticket(f"job-{idx}")
    assert mgr.pool_size() == 1024
    assert mgr.consume_ticket(first_ticket, "job-0") is False

    # End-to-end HTTP enforcement of cross-job binding, single-use replay, and TTL expiry
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))
    with TestClient(app) as client:
        services = app.state.services
        fake_now = 2000.0
        services.stream_tickets = StreamTicketManager(
            ttl_sec=30.0,
            max_pool_size=1024,
            clock=lambda: fake_now,
        )
        j1 = services.job_store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key=None,
            request_payload={},
        )
        j2 = services.job_store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key=None,
            request_payload={},
        )
        services.job_store.complete_job(j1.job_id, {"ingested_triplets": 1})
        services.job_store.complete_job(j2.job_id, {"ingested_triplets": 1})

        # Unauthenticated or missing job_id stream-ticket calls fail properly
        assert client.post(f"/api/v1/jobs/{j1.job_id}/stream-ticket").status_code == 401
        missing_res = client.post(
            "/api/v1/jobs/nonexistent/stream-ticket",
            headers=_auth_headers(),
        )
        assert missing_res.status_code == 404

        res1 = client.post(
            f"/api/v1/jobs/{j1.job_id}/stream-ticket",
            headers=_auth_headers(),
        )
        assert res1.status_code == 200
        assert res1.json()["data"]["ttl_sec"] == 30
        ticket1 = res1.json()["data"]["ticket"]

        # Cross-job replay rejected with 401
        cross_job = client.get(f"/api/v1/jobs/{j2.job_id}/events?ticket={ticket1}")
        assert cross_job.status_code == 401

        # Valid single-use consumption succeeds (200), replay fails (401)
        first_use = client.get(f"/api/v1/jobs/{j1.job_id}/events?ticket={ticket1}")
        assert first_use.status_code == 200
        assert "event: succeeded" in first_use.text

        replay = client.get(f"/api/v1/jobs/{j1.job_id}/events?ticket={ticket1}")
        assert replay.status_code == 401

        # Expired ticket fails with 401
        res2 = client.post(
            f"/api/v1/jobs/{j1.job_id}/stream-ticket",
            headers=_auth_headers(),
        )
        ticket2 = res2.json()["data"]["ticket"]
        fake_now += 31.0
        expired = client.get(f"/api/v1/jobs/{j1.job_id}/events?ticket={ticket2}")
        assert expired.status_code == 401


def test_cors_forbids_wildcard_with_or_without_credentials(tmp_path: Path) -> None:
    """Disallow '*' CORS origins and verify strict allowlist behavior over HTTP."""
    repo = _build_isolated_repo(tmp_path)

    with pytest.raises(ValueError):
        ApiConfig(
            repo_root=repo,
            api_token=_REDTEAM_TOKEN,
            cors_origins=("*",),
            cors_allow_credentials=True,
        )

    with pytest.raises(ValueError):
        ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN, cors_origins=("*",))

    with pytest.raises(ValueError):
        ApiConfig.from_env(
            repo_root=repo,
            environ={
                "RSI_API_TOKEN": _REDTEAM_TOKEN,
                "RSI_API_CORS_ORIGINS": "*",
                "RSI_API_CORS_ALLOW_CREDENTIALS": "true",
            },
        )

    # Empty CORS origins emits no Access-Control-Allow-Origin header
    app_default = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))
    with TestClient(app_default) as client:
        resp = client.get("/api/v1/health", headers={"Origin": "https://evil.example.com"})
        assert resp.status_code == 200
        assert "access-control-allow-origin" not in resp.headers

    # Explicit origin allowlist permits only allowlisted origin
    app_allowlist = create_app(
        ApiConfig(
            repo_root=repo,
            api_token=_REDTEAM_TOKEN,
            cors_origins=("https://console.example.com",),
            cors_allow_credentials=True,
        )
    )
    with TestClient(app_allowlist) as client:
        ok_resp = client.get("/api/v1/health", headers={"Origin": "https://console.example.com"})
        assert ok_resp.headers.get("access-control-allow-origin") == "https://console.example.com"
        bad_resp = client.get("/api/v1/health", headers={"Origin": "https://evil.example.com"})
        assert "access-control-allow-origin" not in bad_resp.headers


@pytest.mark.anyio
async def test_pure_asgi_body_limit_1mb_content_length_and_chunked_413(tmp_path: Path) -> None:
    """Enforce >1MB 413 ApiResponse JSON for both Content-Length and chunked transfer."""
    api_dir = _REPO_ROOT / "src" / "api"
    for py_file in sorted(api_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id != "BaseHTTPMiddleware"
            elif isinstance(node, ast.Attribute):
                assert node.attr != "BaseHTTPMiddleware"

    repo = _build_isolated_repo(tmp_path)
    cfg = ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN)
    assert cfg.max_body_bytes == 1_048_576
    app = create_app(cfg)

    async def _chunked_over_1mb() -> AsyncIterator[bytes]:
        chunk = b"a" * (256 * 1024)
        for _ in range(4):
            yield chunk
        yield b"extra-bytes-over-1mib"

    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
    ):
        # 1) Content-Length > 1 MiB -> 413 ApiResponse JSON
        over_cl = await client.post(
            "/api/v1/knowledge/ingest",
            content=b"x" * (1_048_576 + 1),
            headers={
                **_auth_headers(),
                "Content-Type": "application/json",
                "X-Request-ID": "req-redteam-cl-413",
            },
        )
        assert over_cl.status_code == 413
        cl_json = over_cl.json()
        assert cl_json["ok"] is False
        assert cl_json["request_id"] == "req-redteam-cl-413"
        assert cl_json["error"]["code"] == "PAYLOAD_TOO_LARGE"
        assert over_cl.headers["X-Content-Type-Options"] == "nosniff"
        assert over_cl.headers["X-Frame-Options"] == "DENY"
        assert over_cl.headers["Cache-Control"] == "no-store"

        # 2) Chunked streaming transfer > 1 MiB (no Content-Length) -> 413 ApiResponse JSON
        over_chunked = await client.post(
            "/api/v1/knowledge/ingest",
            content=_chunked_over_1mb(),
            headers={
                **_auth_headers(),
                "Content-Type": "application/json",
                "X-Request-ID": "req-redteam-chunked-413",
            },
        )
        assert over_chunked.status_code == 413
        ch_json = over_chunked.json()
        assert ch_json["ok"] is False
        assert ch_json["request_id"] == "req-redteam-chunked-413"
        assert ch_json["error"]["code"] == "PAYLOAD_TOO_LARGE"

        # 3) Exact 1 MiB boundary is NOT rejected with 413 by middleware
        exact_1mb = await client.post(
            "/api/v1/knowledge/ingest",
            content=b"{" + (b" " * (1_048_576 - 2)) + b"}",
            headers={
                **_auth_headers(),
                "Content-Type": "application/json",
            },
        )
        assert exact_1mb.status_code != 413


def test_docs_redoc_openapi_disabled_by_default(tmp_path: Path) -> None:
    """Verify /docs, /redoc, and /openapi.json return 404 when enable_docs=False."""
    repo = _build_isolated_repo(tmp_path)
    cfg_default = ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN)
    assert cfg_default.enable_docs is False

    app_hidden = create_app(cfg_default)
    with TestClient(app_hidden) as client:
        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            resp = client.get(doc_path)
            assert resp.status_code == 404
            assert resp.json()["ok"] is False

    app_shown = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN, enable_docs=True))
    with TestClient(app_shown) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def test_path_traversal_symlink_escape_and_truth_files_blocked(tmp_path: Path) -> None:
    """Block .., null byte, absolute path, symlink escape, and *_truth.jsonl everywhere."""
    repo = _build_isolated_repo(tmp_path)
    knowledge_root = repo / "knowledge"
    outside_file = tmp_path / "outside_secret.json"
    outside_file.write_text('{"secret": true}', encoding="utf-8")
    escape_link = knowledge_root / "symlink_escape.json"
    os.symlink(outside_file, escape_link)

    bs = chr(92)
    malicious_paths = [
        "../eval_readonly/datasets/ci_mock_truth.jsonl",
        "seed_lineages/../../eval_readonly/datasets/ci_mock_truth.jsonl",
        "seed_lineages/custom_truth.jsonl",
        "bad\x00path.json",
        "/etc/passwd",
        str(outside_file),
        f"..{bs}eval_readonly{bs}integrity_manifest.sha256",
        "symlink_escape.json",
    ]

    for bad_path in malicious_paths:
        with pytest.raises(ReadOnlyViolationError):
            resolve_safe_subpath(knowledge_root, bad_path)

    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))
    with TestClient(app) as client:
        for bad_path in malicious_paths:
            resp = client.post(
                "/api/v1/knowledge/ingest",
                json={"seed_files": [bad_path]},
                headers=_auth_headers(),
            )
            assert resp.status_code == 403, f"{bad_path!r} returned {resp.status_code}"
            assert resp.json()["ok"] is False
            assert resp.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        # Unsafe git ref injection rejected on /api/v1/meta/harness/{track_id}
        for bad_ref in ("--upload-pack=evil", "../HEAD", "a..b", "bad ref"):
            ref_res = client.get(
                f"/api/v1/meta/harness/track_a?ref={bad_ref}",
                headers=_auth_headers(),
            )
            assert ref_res.status_code == 400
            assert ref_res.json()["error"]["code"] == "INVALID_GIT_REF"


def test_host_path_normalization_and_secret_redaction_in_responses_errors_and_sse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scrub repo/host paths and secrets in responses, errors, and SSE events."""
    repo = _build_isolated_repo(tmp_path)
    secret_openai = "sk-" + "proj-" + ("AbCd1234" * 3)
    secret_anth = "sk-" + "ant-" + ("XyZ98765" * 3)
    bs = chr(92)
    host_unix = "/" + "Users" + "/alice/private/key.pem"
    host_win = f"C:{bs}Users{bs}alice{bs}secrets.txt"

    monkeypatch.setenv("OPENAI_API_KEY", secret_openai)
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret_anth)

    cleaned = sanitize_text_for_api(
        f"Failed reading {repo / 'configs' / 'system.yaml'}, "
        f"{host_unix}, {host_win}, {secret_openai}",
        repo_root=repo,
    )
    assert str(repo) not in cleaned
    assert "<REPO_ROOT>" in cleaned
    assert host_unix not in cleaned
    assert "alice" not in cleaned
    assert "<REDACTED_PATH>" in cleaned
    assert secret_openai not in cleaned

    mapped = sanitize_mapping_for_api(
        {"api_key": secret_openai, "path": str(repo / "configs"), "msg": f"bad {host_unix}"},
        repo_root=repo,
    )
    assert secret_openai not in str(mapped)
    assert str(repo) not in str(mapped)
    assert host_unix not in str(mapped)

    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))
    probe = APIRouter(prefix="/api/v1/_redteam")

    @probe.get("/boom")
    def _boom() -> None:
        raise RuntimeError(
            f"Leak test {secret_openai} {secret_anth} at {repo / 'configs'} and {host_unix}"
        )

    app.include_router(probe)

    with TestClient(app, raise_server_exceptions=False) as client:
        manifest_resp = client.post(
            "/api/v1/manifest/verify",
            json={"check_only": True},
            headers=_auth_headers(),
        )
        for resp in (
            manifest_resp,
            client.get("/api/v1/config", headers=_auth_headers()),
            client.get("/api/v1/env/status", headers=_auth_headers()),
            client.get("/api/v1/_redteam/boom", headers=_auth_headers()),
        ):
            assert str(repo) not in resp.text
            assert secret_openai not in resp.text
            assert secret_anth not in resp.text
            assert host_unix not in resp.text
            assert _REDTEAM_TOKEN not in resp.text

        # Failed job error stored & emitted over SSE must also be redacted
        services = app.state.services
        job = services.job_store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key=None,
            request_payload={},
        )
        from src.api.security import sanitize_text_for_api as _san
        from src.contracts.schemas.api import ApiErrorDetail

        services.job_store.fail_job(
            job.job_id,
            ApiErrorDetail(
                code="INGEST_FAILED",
                message=_san(
                    f"Err {secret_openai} at {repo / 'knowledge'} and {host_unix}",
                    repo_root=repo,
                ),
            ),
        )
        sse_resp = client.get(
            f"/api/v1/jobs/{job.job_id}/events",
            headers=_auth_headers(),
        )
        assert sse_resp.status_code == 200
        assert "event: failed" in sse_resp.text
        assert secret_openai not in sse_resp.text
        assert str(repo) not in sse_resp.text
        assert host_unix not in sse_resp.text
        assert "<REPO_ROOT>" in sse_resp.text
        assert "<REDACTED_PATH>" in sse_resp.text


def test_fts5_operator_hyphen_and_sql_injection_safety(tmp_path: Path) -> None:
    """Verify FTS5 search neutralizes operators, hyphens, unbalanced quotes, and SQLi."""
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))

    with TestClient(app) as client:
        # Populate knowledge.sqlite first via KnowledgeRetriever
        kdb_path = tmp_path / "workspace" / "knowledge.sqlite"
        KnowledgeRetriever(kdb_path)

        # Ingest real mock lineages
        ing = client.post(
            "/api/v1/knowledge/ingest",
            json={"drop_post_cutoff": True},
            headers=_auth_headers(),
        )
        assert ing.status_code == 202

        tricky_queries = [
            "tool-retry OR NOT (foo-bar)",
            '"unclosed quote',
            "NEAR(a b) AND * OR ^title:hack",
            "a'; DROP TABLE evolution_triplets; --",
            "--- +++ *** ()",
        ]
        for query in tricky_queries:
            resp = client.get(
                "/api/v1/knowledge/search",
                params={"q": query, "limit": 10, "offset": 0},
                headers=_auth_headers(),
            )
            assert resp.status_code == 200, f"Query {query!r} failed: {resp.text}"
            assert resp.json()["ok"] is True
            assert isinstance(resp.json()["data"]["triplets"], list)

        with sqlite3.connect(kdb_path) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                ).fetchall()
            }
            assert "evolution_triplets" in tables


def test_non_mock_live_gate_blocks_missing_confirm_or_zero_budget(tmp_path: Path) -> None:
    """Block mock=False with 400 LIVE_CONFIRMATION_REQUIRED when unconfirmed or zero budget."""
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))

    with TestClient(app) as client:
        endpoints: list[tuple[str, dict[str, object]]] = [
            ("/api/v1/tracks/track_a/baseline", {"benchmark_id": "ci_mock_a"}),
            ("/api/v1/tracks/track_a/run", {"benchmark_id": "ci_mock_a", "rounds": 1}),
            ("/api/v1/tracks/track_b/baseline", {"benchmark_id": "ci_mock_b"}),
            ("/api/v1/tracks/track_b/run", {"benchmark_id": "ci_mock_b", "rounds": 1}),
        ]
        for endpoint, extra in endpoints:
            # Case 1: confirm_live=False even with budget > 0
            r1 = client.post(
                endpoint,
                json={**extra, "mock": False, "confirm_live": False, "run_budget_usd": 1.0},
                headers=_auth_headers(),
            )
            assert r1.status_code == 400
            assert r1.json()["ok"] is False
            assert r1.json()["error"]["code"] == "LIVE_CONFIRMATION_REQUIRED"

            # Case 2: confirm_live=True with run_budget_usd=0.0
            r2 = client.post(
                endpoint,
                json={**extra, "mock": False, "confirm_live": True, "run_budget_usd": 0.0},
                headers=_auth_headers(),
            )
            assert r2.status_code == 400
            assert r2.json()["ok"] is False
            assert r2.json()["error"]["code"] == "LIVE_CONFIRMATION_REQUIRED"


def test_subprocess_poc_and_smoke_isolation_strips_tokens_and_cloud_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Strip RSI_API_TOKEN always and cloud keys in mock/dry-run across poc & smoke scripts."""
    repo = _build_isolated_repo(tmp_path)
    store = ApiJobStore(tmp_path / "api_jobs.sqlite")
    manager = ApiJobManager(repo_root=repo, job_store=store)

    secret_openai = "sk-" + "proj-" + ("SecretKey" * 3)
    secret_anth = "sk-" + "ant-" + ("SecretKey" * 3)
    monkeypatch.setenv("RSI_API_TOKEN", _REDTEAM_TOKEN)
    monkeypatch.setenv("OPENAI_API_KEY", secret_openai)
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret_anth)
    monkeypatch.setenv("RSI_API_BASE_URL", "https://proxy.example.com/v1")

    try:
        mock_env = manager.build_isolated_script_env(tmp_path / "mock_tmp", strip_cloud_keys=True)
        assert "RSI_API_TOKEN" not in mock_env
        assert "OPENAI_API_KEY" not in mock_env
        assert "ANTHROPIC_API_KEY" not in mock_env
        assert "RSI_API_BASE_URL" not in mock_env

        live_env = manager.build_isolated_script_env(tmp_path / "live_tmp", strip_cloud_keys=False)
        assert "RSI_API_TOKEN" not in live_env
        assert live_env["OPENAI_API_KEY"] == secret_openai
        assert live_env["ANTHROPIC_API_KEY"] == secret_anth

        # Verify actual child Python process sees neither RSI_API_TOKEN nor cloud keys in mock env
        probe = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os; keys = ('RSI_API_TOKEN','OPENAI_API_KEY','ANTHROPIC_API_KEY'); "
                "print(','.join(k for k in keys if k in os.environ))",
            ],
            env=mock_env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert probe.stdout.strip() == ""

        # Execute allowlisted scripts.smoke_live_check and scripts.poc_vertical_slice via manager
        smoke_res = manager.run_script_subprocess(
            module="scripts.smoke_live_check",
            argv=["--dry-run", "--repo-root", str(repo)],
            strip_cloud_keys=True,
            timeout_sec=30.0,
        )
        assert smoke_res["passed"] is True

        poc_res = manager.run_script_subprocess(
            module="scripts.poc_vertical_slice",
            argv=["--mock", "--repo-root", str(repo)],
            strip_cloud_keys=True,
            timeout_sec=60.0,
        )
        assert poc_res["track_id"] == "track_b"
        assert poc_res["rounds_completed"] == 3
        assert poc_res["go_nogo"] == "GO"

        # Disallowed module rejected fail-closed
        with pytest.raises(ValueError):
            manager.run_script_subprocess(
                module="scripts.audit_consistency",
                argv=[],
                strip_cloud_keys=True,
            )
    finally:
        manager.shutdown()


def test_meta_propose_rejects_nul_bytes_in_file_updates_and_rationale(tmp_path: Path) -> None:
    """Verify Part 1 frozen 403 and DEF-PS3-001 NUL rejection when unfrozen in test config."""
    repo = _build_isolated_repo(tmp_path)
    cfg = ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN)
    app = create_app(cfg)

    with TestClient(app) as client:
        frozen_resp = client.post(
            "/api/v1/meta/propose",
            json={
                "track_id": "track_b",
                "benchmark_id": "ood_bench_vision",
                "file_updates": {"harnesses/track_b_vision/system_prompt.md": "# clean content\n"},
                "rationale": "frozen guard check",
            },
            headers=_auth_headers(),
        )
        assert frozen_resp.status_code == 403
        assert frozen_resp.json()["error"]["code"] == "READ_ONLY_VIOLATION"

    sys_yaml = repo / "configs" / "system.yaml"
    sys_yaml.write_text(
        sys_yaml.read_text(encoding="utf-8").replace(
            "outer_coordinator_frozen: true", "outer_coordinator_frozen: false"
        ),
        encoding="utf-8",
        newline="\n",
    )
    app_unfrozen = create_app(ApiConfig(repo_root=repo, api_token=_REDTEAM_TOKEN))

    with TestClient(app_unfrozen) as client:
        resp_val = client.post(
            "/api/v1/meta/propose",
            json={
                "track_id": "track_b",
                "benchmark_id": "ood_bench_vision",
                "file_updates": {"harnesses/track_b_vision/system_prompt.md": "hello\x00world"},
                "rationale": "nul value test",
            },
            headers=_auth_headers(),
        )
        assert resp_val.status_code == 400
        body_val = resp_val.json()
        assert body_val["ok"] is False
        assert body_val["error"]["code"] == "BAD_REQUEST"

        resp_rat = client.post(
            "/api/v1/meta/propose",
            json={
                "track_id": "track_b",
                "benchmark_id": "ood_bench_vision",
                "file_updates": {"harnesses/track_b_vision/system_prompt.md": "# clean content\n"},
                "rationale": "bad\x00rationale",
            },
            headers=_auth_headers(),
        )
        assert resp_rat.status_code == 400
        body_rat = resp_rat.json()
        assert body_rat["ok"] is False
        assert body_rat["error"]["code"] == "BAD_REQUEST"
