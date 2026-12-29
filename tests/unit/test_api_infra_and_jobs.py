"""Blind-box unit tests for M19-M20 FastAPI control-plane infrastructure, security, and jobs."""

from __future__ import annotations

import ast
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from src.contracts.exceptions import (
    BudgetExceededError,
    CloudEgressPrivacyError,
    IntegrityViolationError,
    MetaCooldownActiveError,
    MetaStateTransitionError,
    ReadOnlyViolationError,
    SandboxExecutionError,
)
from src.contracts.schemas.api import TrackRunRequest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TEST_TOKEN = "unit-" + "token-" + ("0" * 12)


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


def test_api_config_defaults_fail_closed_and_cors_validation(tmp_path: Path) -> None:
    cfg_mod = importlib.import_module("src.api.config")
    ApiConfig = cfg_mod.ApiConfig

    repo = _build_isolated_repo(tmp_path)
    cfg = ApiConfig.from_env(repo_root=repo, environ={})
    assert cfg.enable_docs is False
    assert cfg.api_token == ""
    assert cfg.cors_origins == ()
    assert cfg.max_body_bytes == 1048576
    assert cfg.jobs_db_path.name == "api_jobs.sqlite"
    assert cfg.jobs_db_path.parent.name == "_api_state"

    with pytest.raises(ValueError):
        ApiConfig.from_env(repo_root=repo, environ={}, require_token=True)

    with pytest.raises(ValueError):
        ApiConfig(
            repo_root=repo,
            api_token=_TEST_TOKEN,
            cors_origins=("*",),
            cors_allow_credentials=True,
        )

    with pytest.raises(ValueError):
        ApiConfig(repo_root=repo, api_token=_TEST_TOKEN, cors_origins=("*",))

    valid_cors = ApiConfig(
        repo_root=repo,
        api_token=_TEST_TOKEN,
        cors_origins=("https://console.example.com",),
        cors_allow_credentials=True,
    )
    assert valid_cors.cors_origins == ("https://console.example.com",)


def test_security_bearer_query_rejection_tickets_sanitization_and_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sec = importlib.import_module("src.api.security")
    hmac_mod = importlib.import_module("hmac")

    compare_calls = 0
    real_compare = hmac_mod.compare_digest

    def _spy_compare(a: bytes | str, b: bytes | str) -> bool:
        nonlocal compare_calls
        compare_calls += 1
        return bool(real_compare(a, b))

    monkeypatch.setattr(hmac_mod, "compare_digest", _spy_compare)
    sec.verify_bearer_token(f"Bearer {_TEST_TOKEN}", _TEST_TOKEN)
    assert compare_calls >= 1

    # Fail-closed when token is empty or invalid
    for auth_header, expected in [
        (None, _TEST_TOKEN),
        ("", _TEST_TOKEN),
        ("Basic abc", _TEST_TOKEN),
        ("Bearer wrong", _TEST_TOKEN),
        (f"Bearer {_TEST_TOKEN}", ""),
    ]:
        with pytest.raises(Exception) as exc_info:
            sec.verify_bearer_token(auth_header, expected)
        assert getattr(exc_info.value, "status_code", None) == 401

    # StreamTicketManager: TTL=30s, single-use, job-bound, pool<=1024
    now = 1000.0
    mgr = sec.StreamTicketManager(ttl_sec=30.0, max_pool_size=1024, clock=lambda: now)
    t1 = mgr.issue_ticket("job-1")
    assert mgr.consume_ticket(t1, "job-2") is False
    assert mgr.consume_ticket(t1, "job-1") is True
    assert mgr.consume_ticket(t1, "job-1") is False

    t_exp = mgr.issue_ticket("job-1")
    now += 31.0
    assert mgr.consume_ticket(t_exp, "job-1") is False

    for idx in range(1100):
        mgr.issue_ticket(f"job-{idx}")
    assert mgr.pool_size() <= 1024

    # sanitize_for_api redacts credentials + host paths
    repo = _build_isolated_repo(tmp_path)
    secret_tok = "sk-" + "proj-" + ("A1b2C3d4" * 3)
    ext_host = "/" + "Users" + "/alice/private/secret.txt"
    raw = f"err at {repo / 'configs' / 'system.yaml'} and {ext_host} with {secret_tok}"
    cleaned = sec.sanitize_text_for_api(raw, repo_root=repo)
    assert str(repo) not in cleaned
    assert "<REPO_ROOT>" in cleaned
    assert ext_host not in cleaned
    assert "<REDACTED_PATH>" in cleaned
    assert secret_tok not in cleaned

    # Path traversal, symlink, and *_truth.jsonl blocking
    knowledge_dir = repo / "knowledge"
    with pytest.raises(ReadOnlyViolationError):
        sec.resolve_safe_subpath(knowledge_dir, "../eval_readonly/datasets/ci_mock_truth.jsonl")
    with pytest.raises(ReadOnlyViolationError):
        sec.resolve_safe_subpath(knowledge_dir, "seed_lineages/custom_truth.jsonl")

    link_path = knowledge_dir / "escape_link.json"
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    os.symlink(outside, link_path)
    with pytest.raises(ReadOnlyViolationError):
        sec.resolve_safe_subpath(knowledge_dir, "escape_link.json")


def test_middleware_pure_asgi_request_id_headers_and_content_length_413(tmp_path: Path) -> None:
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    # AST verification: zero BaseHTTPMiddleware anywhere in src/api/
    api_dir = _REPO_ROOT / "src" / "api"
    if api_dir.is_dir():
        for py_file in sorted(api_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    assert node.id != "BaseHTTPMiddleware"
                elif isinstance(node, ast.Attribute):
                    assert node.attr != "BaseHTTPMiddleware"

    repo = _build_isolated_repo(tmp_path)
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN, max_body_bytes=1024)
    app = app_mod.create_app(cfg)

    with TestClient(app) as client:
        resp = client.get("/api/v1/health", headers={"X-Request-ID": "req-custom-42"})
        assert resp.status_code == 200
        assert resp.headers["X-Request-ID"] == "req-custom-42"
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["X-Frame-Options"] == "DENY"
        assert resp.headers["Cache-Control"] == "no-store"
        assert resp.json()["request_id"] == "req-custom-42"

        big_payload = json.dumps({"seed_dir": "x" * 2048}).encode("utf-8")
        too_big = client.post(
            "/api/v1/knowledge/ingest",
            content=big_payload,
            headers={
                "Authorization": f"Bearer {_TEST_TOKEN}",
                "Content-Type": "application/json",
                "X-Request-ID": "req-413-cl",
            },
        )
        assert too_big.status_code == 413
        body = too_big.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "PAYLOAD_TOO_LARGE"
        assert body["request_id"] == "req-413-cl"


@pytest.mark.anyio
async def test_middleware_chunked_streaming_body_over_1mb_returns_413_and_rejects_query_token(
    tmp_path: Path,
) -> None:
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN)
    app = app_mod.create_app(cfg)

    async def _chunked_over_1mb() -> AsyncIterator[bytes]:
        chunk = b"a" * (256 * 1024)
        for _ in range(5):
            yield chunk

    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
    ):
        res_413 = await client.post(
            "/api/v1/knowledge/ingest",
            content=_chunked_over_1mb(),
            headers={
                "Authorization": f"Bearer {_TEST_TOKEN}",
                "Content-Type": "application/json",
            },
        )
        assert res_413.status_code == 413
        assert res_413.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

        res_q1 = await client.get(f"/api/v1/config?token={_TEST_TOKEN}")
        assert res_q1.status_code == 401
        res_q2 = await client.get(
            f"/api/v1/config?api_key={_TEST_TOKEN}",
            headers={"Authorization": f"Bearer {_TEST_TOKEN}"},
        )
        assert res_q2.status_code == 401


def test_job_store_wal_reconcile_conflict_cancel_and_mock_delay(tmp_path: Path) -> None:
    store_mod = importlib.import_module("src.api.job_store")
    mgr_mod = importlib.import_module("src.api.job_manager")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN)
    store = store_mod.ApiJobStore(cfg.jobs_db_path)

    with sqlite3.connect(cfg.jobs_db_path) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            ).fetchall()
        }
        assert {"api_jobs", "api_job_events"} <= tables

    # Seed lingering queued and running jobs, then reconcile
    j_q = store.create_job(
        kind="track_run",
        track_id="track_a",
        benchmark_id="ci_mock_a",
        lock_key="track:track_a:ci_mock_a",
        request_payload={"benchmark_id": "ci_mock_a"},
    )
    j_r = store.create_job(
        kind="track_baseline",
        track_id="track_b",
        benchmark_id="ci_mock_b",
        lock_key="track:track_b:ci_mock_b",
        request_payload={"benchmark_id": "ci_mock_b"},
    )
    store.mark_running(j_r.job_id)

    # Lock key conflict while active
    with pytest.raises(store_mod.JobConflictError) as conflict_exc:
        store.create_job(
            kind="track_run",
            track_id="track_a",
            benchmark_id="ci_mock_a",
            lock_key="track:track_a:ci_mock_a",
            request_payload={"benchmark_id": "ci_mock_a"},
        )
    assert conflict_exc.value.active_job_id == j_q.job_id

    reconciled = store.reconcile_interrupted_jobs()
    assert reconciled == 2
    reloaded_q = store.get_job(j_q.job_id)
    reloaded_r = store.get_job(j_r.job_id)
    assert reloaded_q is not None and reloaded_q.status == "failed"
    assert reloaded_q.error is not None and reloaded_q.error.code == "INTERRUPTED_ON_RESTART"
    assert reloaded_r is not None and reloaded_r.status == "failed"

    # Now lock is free again
    j_new = store.create_job(
        kind="track_run",
        track_id="track_a",
        benchmark_id="ci_mock_a",
        lock_key="track:track_a:ci_mock_a",
        request_payload={"benchmark_id": "ci_mock_a"},
    )
    cancelled_q = store.request_cancel(j_new.job_id)
    assert cancelled_q.status == "cancelled"

    # Test running subprocess cancellation + process tree kill via ApiJobManager
    manager = mgr_mod.ApiJobManager(repo_root=repo, job_store=store)
    try:
        j_sub = store.create_job(
            kind="track_run",
            track_id="track_b",
            benchmark_id="ci_mock_b",
            lock_key="track:track_b:ci_mock_b",
            request_payload={"benchmark_id": "ci_mock_b"},
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(20.0)"],
            cwd=tmp_path,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=(os.name == "posix"),
        )
        store.mark_running(j_sub.job_id)
        manager.register_process(j_sub.job_id, proc)
        manager.cancel_job(j_sub.job_id)
        assert proc.poll() is not None

        # mock_delay_ms strictly mock-only: mock=False sleeps 0ms
        t0 = time.monotonic()
        manager.apply_mock_delay(
            TrackRunRequest(
                benchmark_id="ci_mock_a",
                mock=False,
                confirm_live=True,
                run_budget_usd=1.0,
                mock_delay_ms=1500,
            )
        )
        assert (time.monotonic() - t0) < 0.2

        t1 = time.monotonic()
        manager.apply_mock_delay(
            TrackRunRequest(benchmark_id="ci_mock_a", mock=True, mock_delay_ms=60)
        )
        assert (time.monotonic() - t1) >= 0.05
    finally:
        manager.shutdown()


def test_sse_resume_last_event_id_and_after_seq(tmp_path: Path) -> None:
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN)
    app = app_mod.create_app(cfg, heartbeat_interval_sec=0.1)

    with TestClient(app) as client:
        services = app.state.services
        job = services.job_store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key=None,
            request_payload={},
        )
        services.job_store.mark_running(job.job_id)
        ev_prog = services.job_store.append_progress(job.job_id, 0.5, "Halfway")
        services.job_store.complete_job(job.job_id, {"ingested_triplets": 4})

        # Ticket issuance & single-use resume with Last-Event-ID
        ticket_res = client.post(
            f"/api/v1/jobs/{job.job_id}/stream-ticket",
            headers={"Authorization": f"Bearer {_TEST_TOKEN}"},
        )
        assert ticket_res.status_code == 200
        ticket = ticket_res.json()["data"]["ticket"]

        sse_last = client.get(
            f"/api/v1/jobs/{job.job_id}/events?ticket={ticket}",
            headers={"Last-Event-ID": str(ev_prog.event_id)},
        )
        assert sse_last.status_code == 200
        assert "event: succeeded" in sse_last.text
        assert "event: progress" not in sse_last.text

        # Single-use ticket cannot be reused
        reused = client.get(f"/api/v1/jobs/{job.job_id}/events?ticket={ticket}")
        assert reused.status_code == 401

        # Resume via ?after_seq= with Bearer header
        sse_seq = client.get(
            f"/api/v1/jobs/{job.job_id}/events?after_seq={ev_prog.event_id}",
            headers={"Authorization": f"Bearer {_TEST_TOKEN}"},
        )
        assert sse_seq.status_code == 200
        assert "event: succeeded" in sse_seq.text
        assert "event: started" not in sse_seq.text


def test_exception_handlers_402_403_404_409_422_500_502_and_openapi_servers(
    tmp_path: Path,
) -> None:
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN, enable_docs=False)
    app: FastAPI = app_mod.create_app(cfg)

    probe = APIRouter(prefix="/api/v1/_test")

    @probe.get("/402")
    def _r402() -> None:
        raise BudgetExceededError("Daily budget exhausted")

    @probe.get("/403-ro")
    def _r403_ro() -> None:
        raise ReadOnlyViolationError("eval_readonly blocked")

    @probe.get("/403-int")
    def _r403_int() -> None:
        raise IntegrityViolationError("manifest mismatch")

    @probe.get("/403-priv")
    def _r403_priv() -> None:
        raise CloudEgressPrivacyError("PII blocked")

    @probe.get("/409-meta")
    def _r409_meta() -> None:
        raise MetaStateTransitionError("Invalid FSM transition")

    @probe.get("/409-cool")
    def _r409_cool() -> None:
        raise MetaCooldownActiveError("Cooldown active")

    @probe.get("/502")
    def _r502() -> None:
        raise SandboxExecutionError("Sandbox crashed")

    @probe.get("/500")
    def _r500() -> None:
        secret = "sk-" + "proj-" + ("Z9y8X7w6" * 3)
        raise RuntimeError(f"Unhandled crash with {secret} at {repo}")

    app.include_router(probe)

    schema = app.openapi()
    assert schema["servers"] == [{"url": "/"}]

    headers = {"Authorization": f"Bearer {_TEST_TOKEN}"}
    with TestClient(app, raise_server_exceptions=False) as client:
        # enable_docs=False hides HTTP /docs, /redoc, /openapi.json
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        for path, expected_status in [
            ("/api/v1/_test/402", 402),
            ("/api/v1/_test/403-ro", 403),
            ("/api/v1/_test/403-int", 403),
            ("/api/v1/_test/403-priv", 403),
            ("/api/v1/jobs/nonexistent-id", 404),
            ("/api/v1/_test/409-meta", 409),
            ("/api/v1/_test/409-cool", 409),
            ("/api/v1/_test/502", 502),
        ]:
            req_id = f"req-{expected_status}"
            res = client.get(path, headers={**headers, "X-Request-ID": req_id})
            assert res.status_code == expected_status, f"{path}: {res.text}"
            payload = res.json()
            assert payload["ok"] is False
            assert payload["request_id"] == req_id
            assert res.headers["X-Request-ID"] == req_id

        res_422 = client.post(
            "/api/v1/meta/evaluate",
            json={"track_id": "invalid_track", "benchmark_id": "ci_mock_a"},
            headers={**headers, "X-Request-ID": "req-422"},
        )
        assert res_422.status_code == 422
        assert res_422.json()["request_id"] == "req-422"
        assert res_422.json()["error"]["code"] == "VALIDATION_ERROR"

        res_500 = client.get(
            "/api/v1/_test/500",
            headers={**headers, "X-Request-ID": "req-500"},
        )
        assert res_500.status_code == 500
        body_500 = res_500.json()
        assert body_500["request_id"] == "req-500"
        assert body_500["error"]["code"] == "INTERNAL_ERROR"
        assert "sk-proj-" not in res_500.text
        assert str(repo) not in res_500.text


def test_single_process_webui_static_serving_and_api_isolation(tmp_path: Path) -> None:
    """Verify web_dist_dir serves SPA & assets while preserving API 401/404 isolation."""
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body>rsi-webui-ok</body></html>\n",
        encoding="utf-8",
    )
    (assets_dir / "bundle.js").write_text("export const ok = true;\n", encoding="utf-8")

    app: FastAPI = app_mod.create_app(
        cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN, web_dist_dir=dist_dir)
    )
    headers = {"Authorization": f"Bearer {_TEST_TOKEN}"}

    with TestClient(app) as client:
        root_res = client.get("/")
        assert root_res.status_code == 200
        assert "rsi-webui-ok" in root_res.text

        spa_res = client.get("/tracks/studio")
        assert spa_res.status_code == 200
        assert "rsi-webui-ok" in spa_res.text

        asset_res = client.get("/assets/bundle.js")
        assert asset_res.status_code == 200
        assert "export const ok = true;" in asset_res.text

        # Unknown /api/* route still returns structured JSON 404 (not index.html)
        missing_api = client.get("/api/v1/does-not-exist", headers=headers)
        assert missing_api.status_code == 404
        assert missing_api.json()["ok"] is False
        assert missing_api.json()["error"]["code"] == "NOT_FOUND"

        # Protected API routes still fail closed with 401
        unauth = client.get("/api/v1/config")
        assert unauth.status_code == 401

        # webui_bundled reflects active static serving
        env_res = client.get("/api/v1/env/status", headers=headers)
        assert env_res.status_code == 200
        assert env_res.json()["data"]["webui_bundled"] is True

        # Unknown POST /api/* route returns 404 NOT_FOUND (not 405 from SPA GET catch-all)
        missing_post = client.post("/api/v1/does-not-exist", headers=headers, json={})
        assert missing_post.status_code == 404
        assert missing_post.json()["error"]["code"] == "NOT_FOUND"

        # Missing root dot-extension asset returns 404 (not index.html)
        missing_icon = client.get("/favicon.ico")
        assert missing_icon.status_code == 404


def test_sse_drains_over_1000_events_and_cancel_kills_monitor_subprocess(tmp_path: Path) -> None:
    """Verify SSE terminal drain handles >1000 events and _JobHardwareMonitor supports cancel."""
    import asyncio
    import threading
    import time

    from src.api.job_manager import ApiJobManager, _JobHardwareMonitor
    from src.api.job_store import ApiJobStore
    from src.api.sse import stream_job_events

    store = ApiJobStore(tmp_path / "jobs_sse.sqlite")
    job = store.create_job(
        kind="knowledge_ingest",
        track_id=None,
        benchmark_id=None,
        lock_key=None,
        request_payload={},
    )
    for idx in range(1050):
        store.append_log(job.job_id, f"line-{idx}")
    store.complete_job(job.job_id, {"done": True}, "finished")

    async def _collect() -> list[str]:
        frames: list[str] = []
        async for frame in stream_job_events(
            job_store=store,
            job_id=job.job_id,
            after_seq=0,
            heartbeat_interval_sec=5.0,
            poll_interval_sec=0.01,
        ):
            frames.append(frame)
        return frames

    frames = asyncio.run(_collect())
    assert len(frames) >= 1052
    assert any("event: succeeded" in f for f in frames)

    # Verify _JobHardwareMonitor kills active subprocess immediately on cancel_event
    mgr = ApiJobManager(repo_root=_REPO_ROOT, job_store=store, max_workers=1)
    try:
        cancel_ev = threading.Event()
        monitor = _JobHardwareMonitor(mgr, job.job_id, cancel_ev)

        def _trigger_cancel() -> None:
            time.sleep(0.15)
            cancel_ev.set()

        t = threading.Thread(target=_trigger_cancel, daemon=True)
        t.start()
        tel = monitor.measure_subprocess(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            cwd=tmp_path,
            env=os.environ,
            timeout_sec=10.0,
            poll_interval_sec=0.02,
            sample_count=1,
            use_nvml=False,
        )
        t.join(timeout=2.0)
        assert tel.elapsed_sec < 3.0
        assert tel.exit_code != 0
    finally:
        mgr.shutdown()


def test_batch6a_api_config_middleware_job_store_and_sse_hardening(tmp_path: Path) -> None:
    """DEF-010/015/034/035/038/039/046/047: Hardened config, locks, middleware, and SSE."""
    from src.api.app import create_app
    from src.api.config import ApiConfig
    from src.api.job_store import ApiJobStore, JobConflictError
    from src.contracts.schemas.common import TrackId

    repo = _build_isolated_repo(tmp_path)

    # 1. Empty env port/body fall back cleanly; CORS origin with path/trailing slash rejected
    cfg_empty_env = ApiConfig.from_env(
        repo,
        environ={
            "RSI_API_PORT": "",
            "RSI_API_MAX_BODY_BYTES": "",
            "RSI_API_HOST": "",
            "RSI_API_TOKEN": "",
        },
    )
    assert cfg_empty_env.port == 8000
    assert cfg_empty_env.max_body_bytes == 1_048_576
    assert cfg_empty_env.host == "localhost"

    with pytest.raises(ValueError, match="CORS origin"):
        ApiConfig(repo_root=repo, cors_origins=("https://example.com/",))
    with pytest.raises(ValueError, match="CORS origin"):
        ApiConfig(repo_root=repo, cors_origins=("https://example.com/subpath",))

    # 2. ApiJobStore PRAGMA user_version=1, same-track cross-benchmark lock, shutdown cancel
    db_path = tmp_path / "batch6_jobs.sqlite"
    store = ApiJobStore(db_path)
    with sqlite3.connect(db_path) as conn:
        uv = conn.execute("PRAGMA user_version;").fetchone()[0]
    assert int(uv) == 1

    j1 = store.create_job(
        kind="track_run",
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        lock_key="track:track_a:ci_mock_a",
        request_payload={"mock": True},
    )
    with pytest.raises(JobConflictError):
        store.create_job(
            kind="track_run",
            track_id=TrackId.TRACK_A,
            benchmark_id="ood_bench_llm",
            lock_key="track:track_a:ood_bench_llm",
            request_payload={"mock": True},
        )
    cancelled_n = store.cancel_queued_on_shutdown()
    assert cancelled_n == 1
    j1_after = store.get_job(j1.job_id)
    assert j1_after is not None and j1_after.status == "cancelled"

    # 3. Invalid SSE stream ticket returns clear INVALID_STREAM_TICKET error
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html>ok</html>\n", encoding="utf-8")
    (dist_dir / "assets" / "app.js").write_text("console.info('ok');\n", encoding="utf-8")
    app = create_app(
        ApiConfig(repo_root=repo, api_token=_TEST_TOKEN, web_dist_dir=dist_dir)
    )
    with TestClient(app) as client:
        bad_ticket = client.get("/api/v1/jobs/job-missing/events?ticket=bogus")
        assert bad_ticket.status_code == 401
        assert bad_ticket.json()["error"]["code"] == "INVALID_STREAM_TICKET"

        asset_resp = client.get("/assets/app.js")
        assert asset_resp.status_code == 200
        assert "immutable" in asset_resp.headers["Cache-Control"]

        spa_dot = client.get("/jobs/job.v1")
        assert spa_dot.status_code == 200
        assert "ok" in spa_dot.text
