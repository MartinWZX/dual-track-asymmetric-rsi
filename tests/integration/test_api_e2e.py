"""MS13 full-chain ASGI + SSE E2E integration tests and R-E2E-1 stack launcher checks."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from scripts.run_e2e_stack import (
    allocate_distinct_ports,
    build_backend_env,
    build_frontend_env,
    prepare_isolated_stack_dir,
)
from src.api.app import create_app
from src.api.config import ApiConfig

_REPO_ROOT = Path(__file__).resolve().parents[2]
_E2E_TOKEN = "e2e-" + "token-" + ("0" * 16)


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


def _auth_headers(token: str = _E2E_TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _wait_for_job_terminal(
    client: TestClient,
    job_id: str,
    *,
    timeout_sec: float = 30.0,
) -> dict[str, object]:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}", headers=_auth_headers())
        assert resp.status_code == 200
        job_data = resp.json()["data"]
        assert isinstance(job_data, dict)
        if job_data["status"] in {"succeeded", "failed", "cancelled"}:
            return {str(k): v for k, v in job_data.items()}
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not reach terminal state within {timeout_sec}s")


def _parse_sse_frames(raw_text: str) -> list[dict[str, object]]:
    frames: list[dict[str, object]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        frame: dict[str, object] = {}
        for line in block.splitlines():
            if line.startswith("id: "):
                frame["id"] = int(line[4:].strip())
            elif line.startswith("event: "):
                frame["event"] = line[7:].strip()
            elif line.startswith("data: "):
                frame["data"] = json.loads(line[6:].strip())
        if frame:
            frames.append(frame)
    return frames


def test_full_chain_system_knowledge_tracks_ledger_and_meta_e2e(tmp_path: Path) -> None:
    """Exercise complete mock-mode E2E workflow across all 6 FastAPI control-plane domains."""
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_E2E_TOKEN), heartbeat_interval_sec=0.05)

    with TestClient(app) as client:
        # 1. System: health, manifest verify, config, env status
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["data"]["status"] == "ok"
        assert health.json()["data"]["auth_enabled"] is True

        verify_res = client.post(
            "/api/v1/manifest/verify",
            json={"check_only": False},
            headers=_auth_headers(),
        )
        assert verify_res.status_code == 200
        assert verify_res.json()["data"]["verified"] is True

        cfg_res = client.get("/api/v1/config", headers=_auth_headers())
        assert cfg_res.status_code == 200
        cfg_data = cfg_res.json()["data"]
        assert set(cfg_data["tracks"].keys()) == {"track_a", "track_b"}
        assert "ci_mock_a" in cfg_data["benchmarks"]
        assert "ci_mock_b" in cfg_data["benchmarks"]
        assert "mock-coding" in cfg_data["available_models"]

        env_res = client.get("/api/v1/env/status", headers=_auth_headers())
        assert env_res.status_code == 200
        assert env_res.json()["data"]["api_token_configured"] is True

        # 2. Knowledge: ingest -> stats -> search
        ingest_res = client.post(
            "/api/v1/knowledge/ingest",
            json={"drop_post_cutoff": True, "mock_delay_ms": 20},
            headers=_auth_headers(),
        )
        assert ingest_res.status_code == 202
        ingest_job_id = ingest_res.json()["data"]["job_id"]
        ingest_job = _wait_for_job_terminal(client, ingest_job_id)
        assert ingest_job["status"] == "succeeded"
        ingest_payload = ingest_job["result_payload"]
        assert isinstance(ingest_payload, dict)
        assert int(ingest_payload["ingested_nodes"]) >= 1
        assert int(ingest_payload["ingested_triplets"]) >= 2

        stats_res = client.get("/api/v1/knowledge/stats", headers=_auth_headers())
        assert stats_res.status_code == 200
        assert stats_res.json()["data"]["db_exists"] is True
        assert stats_res.json()["data"]["total_triplets"] >= 2

        search_res = client.get(
            "/api/v1/knowledge/search?q=retry&limit=10&offset=0",
            headers=_auth_headers(),
        )
        assert search_res.status_code == 200
        assert len(search_res.json()["data"]["triplets"]) >= 1

        # 3. Tracks: metadata, baseline, and bounded evolution runs on Track A & Track B
        tracks_res = client.get("/api/v1/tracks", headers=_auth_headers())
        assert tracks_res.status_code == 200
        assert [t["spec"]["track_id"] for t in tracks_res.json()["data"]["tracks"]] == [
            "track_a",
            "track_b",
        ]

        track_a_detail = client.get("/api/v1/tracks/track_a", headers=_auth_headers())
        assert track_a_detail.status_code == 200
        assert len(track_a_detail.json()["data"]["schedule"]["axes"]) == 3

        for track_id, bench_id, rounds in [
            ("track_a", "ci_mock_a", 2),
            ("track_b", "ci_mock_b", 1),
        ]:
            base_res = client.post(
                f"/api/v1/tracks/{track_id}/baseline",
                json={"benchmark_id": bench_id, "mock": True},
                headers=_auth_headers(),
            )
            assert base_res.status_code == 202
            base_job = _wait_for_job_terminal(client, base_res.json()["data"]["job_id"])
            assert base_job["status"] == "succeeded", base_job

            run_res = client.post(
                f"/api/v1/tracks/{track_id}/run",
                json={"benchmark_id": bench_id, "rounds": rounds, "mock": True},
                headers=_auth_headers(),
            )
            assert run_res.status_code == 202
            run_job = _wait_for_job_terminal(client, run_res.json()["data"]["job_id"])
            assert run_job["status"] == "succeeded", run_job
            run_payload = run_job["result_payload"]
            assert isinstance(run_payload, dict)
            assert len(run_payload["rounds"]) == rounds

        # 4. Ledger: experiments (pagination + detail), baselines, pareto, costs
        exps_p1 = client.get(
            "/api/v1/ledger/experiments?limit=2&offset=0",
            headers=_auth_headers(),
        )
        assert exps_p1.status_code == 200
        assert exps_p1.json()["data"]["total"] == 3
        assert len(exps_p1.json()["data"]["items"]) == 2
        first_exp_id = exps_p1.json()["data"]["items"][0]["experiment_id"]

        exp_detail = client.get(
            f"/api/v1/ledger/experiments/{first_exp_id}",
            headers=_auth_headers(),
        )
        assert exp_detail.status_code == 200
        assert exp_detail.json()["data"]["experiment_id"] == first_exp_id
        assert "repro" in str(exp_detail.json()["data"]) or (
            "code_commit_hash" in exp_detail.json()["data"]
        )

        baselines_res = client.get("/api/v1/ledger/baselines", headers=_auth_headers())
        assert baselines_res.status_code == 200
        assert baselines_res.json()["data"]["total"] == 2

        pareto_res = client.get("/api/v1/ledger/pareto", headers=_auth_headers())
        assert pareto_res.status_code == 200
        assert "# Pareto Frontier Dashboard" in pareto_res.json()["data"]["markdown"]
        assert len(pareto_res.json()["data"]["groups"]) >= 1

        costs_res = client.get("/api/v1/ledger/costs", headers=_auth_headers())
        assert costs_res.status_code == 200
        assert costs_res.json()["data"]["total"] >= 3
        assert costs_res.json()["data"]["daily_budget_usd"] > 0.0

        # 5. Meta: state -> ref-pinned harness -> frozen Part 1 rejects propose/evaluate (403)
        meta_state = client.get("/api/v1/meta/state", headers=_auth_headers())
        assert meta_state.status_code == 200
        assert meta_state.json()["data"]["outer_coordinator_frozen"] is True
        assert meta_state.json()["data"]["states"]["track_a"]["status"] == "IDLE"

        harness_res = client.get(
            "/api/v1/meta/harness/track_a?ref=active",
            headers=_auth_headers(),
        )
        assert harness_res.status_code == 200
        assert "harnesses/shared/constitution.md" in harness_res.json()["data"]["files"]

        propose_res = client.post(
            "/api/v1/meta/propose",
            json={
                "track_id": "track_a",
                "benchmark_id": "ci_mock_a",
                "file_updates": {
                    "harnesses/shared/constitution.md": "# Revised E2E constitution\n"
                },
                "rationale": "E2E meta proposal",
            },
            headers=_auth_headers(),
        )
        assert propose_res.status_code == 403
        assert propose_res.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        eval_res = client.post(
            "/api/v1/meta/evaluate",
            json={"track_id": "track_a", "benchmark_id": "ci_mock_a"},
            headers=_auth_headers(),
        )
        assert eval_res.status_code == 403
        assert eval_res.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        revs_res = client.get("/api/v1/ledger/meta-revisions", headers=_auth_headers())
        assert revs_res.status_code == 200
        assert revs_res.json()["data"]["total"] == 0
        assert revs_res.json()["data"]["items"] == []


@pytest.mark.anyio
async def test_asgi_sse_resume_last_event_id_after_seq_conflict_and_cancel_lock_release(
    tmp_path: Path,
) -> None:
    """Verify ASGITransport SSE resume (Last-Event-ID & ?after_seq=), 409 lock, and cancel."""
    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_E2E_TOKEN), heartbeat_interval_sec=0.05)

    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
    ):
        # Submit a delayed Track B baseline job to observe conflict, cancel, and SSE stream
        j1_res = await client.post(
            "/api/v1/tracks/track_b/baseline",
            json={"benchmark_id": "ci_mock_b", "mock": True, "mock_delay_ms": 600},
            headers=_auth_headers(),
        )
        assert j1_res.status_code == 202
        j1_id = j1_res.json()["data"]["job_id"]

        # Exclusive lock_key conflict (409) includes active_job_id & lock_key
        conflict = await client.post(
            "/api/v1/tracks/track_b/run",
            json={"benchmark_id": "ci_mock_b", "mock": True},
            headers=_auth_headers(),
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "JOB_CONFLICT"
        assert conflict.json()["error"]["details"]["active_job_id"] == j1_id
        assert conflict.json()["error"]["details"]["lock_key"] == "track:track_b:ci_mock_b"

        # Different benchmark/track is NOT blocked
        other_res = await client.post(
            "/api/v1/knowledge/ingest",
            json={"drop_post_cutoff": True, "mock_delay_ms": 20},
            headers=_auth_headers(),
        )
        assert other_res.status_code == 202

        # Cancel running/queued job -> cancelled status + lock release
        cancel_res = await client.post(
            f"/api/v1/jobs/{j1_id}/cancel",
            headers=_auth_headers(),
        )
        assert cancel_res.status_code == 200

        # Stream SSE events for cancelled job via ASGITransport
        sse_cancel = await client.get(
            f"/api/v1/jobs/{j1_id}/events",
            headers=_auth_headers(),
        )
        assert sse_cancel.status_code == 200
        cancel_frames = _parse_sse_frames(sse_cancel.text)
        assert any(f.get("event") == "cancelled" for f in cancel_frames)

        # Confirm writer lock is released immediately after cancellation
        reacquire = await client.post(
            "/api/v1/tracks/track_b/baseline",
            json={"benchmark_id": "ci_mock_b", "mock": True, "mock_delay_ms": 20},
            headers=_auth_headers(),
        )
        assert reacquire.status_code == 202
        reacquire_id = reacquire.json()["data"]["job_id"]

        # Stream completed events and verify Last-Event-ID and ?after_seq= resume slicing
        full_sse = await client.get(
            f"/api/v1/jobs/{reacquire_id}/events",
            headers=_auth_headers(),
        )
        assert full_sse.status_code == 200
        all_frames = _parse_sse_frames(full_sse.text)
        assert len(all_frames) >= 3
        assert all_frames[-1]["event"] == "succeeded"

        raw_first_id = all_frames[0]["id"]
        assert isinstance(raw_first_id, int)
        first_event_id = raw_first_id
        ticket_res = await client.post(
            f"/api/v1/jobs/{reacquire_id}/stream-ticket",
            headers=_auth_headers(),
        )
        assert ticket_res.status_code == 200
        ticket = ticket_res.json()["data"]["ticket"]

        resumed_header = await client.get(
            f"/api/v1/jobs/{reacquire_id}/events?ticket={ticket}",
            headers={"Last-Event-ID": str(first_event_id)},
        )
        assert resumed_header.status_code == 200
        resumed_frames = _parse_sse_frames(resumed_header.text)
        resumed_ids = [f["id"] for f in resumed_frames if isinstance(f.get("id"), int)]
        assert all(isinstance(ev_id, int) and ev_id > first_event_id for ev_id in resumed_ids)
        assert resumed_frames[-1]["event"] == "succeeded"

        seq_frames = [f for f in all_frames if isinstance(f.get("id"), int)]
        assert len(seq_frames) >= 2
        raw_mid_id = seq_frames[-2]["id"]
        assert isinstance(raw_mid_id, int)
        mid_event_id = raw_mid_id
        resumed_query = await client.get(
            f"/api/v1/jobs/{reacquire_id}/events?after_seq={mid_event_id}",
            headers=_auth_headers(),
        )
        assert resumed_query.status_code == 200
        query_frames = _parse_sse_frames(resumed_query.text)
        assert [f["event"] for f in query_frames if isinstance(f.get("id"), int)] == ["succeeded"]


def test_reconcile_interrupted_jobs_on_startup_releases_locks(tmp_path: Path) -> None:
    """Verify startup lifespan reconciles lingering queued/running jobs and frees locks."""
    repo = _build_isolated_repo(tmp_path)
    cfg = ApiConfig(repo_root=repo, api_token=_E2E_TOKEN)

    # Boot once to initialize store, seed lingering queued and running jobs, simulate crash
    app1 = create_app(cfg)
    services1 = app1.state.services_factory()
    stale_q = services1.job_store.create_job(
        kind="track_baseline",
        track_id="track_a",
        benchmark_id="ci_mock_a",
        lock_key="track:track_a:ci_mock_a",
        request_payload={"benchmark_id": "ci_mock_a", "mock": True},
    )
    stale_r = services1.job_store.create_job(
        kind="track_run",
        track_id="track_b",
        benchmark_id="ci_mock_b",
        lock_key="track:track_b:ci_mock_b",
        request_payload={"benchmark_id": "ci_mock_b", "mock": True},
    )
    services1.job_store.mark_running(stale_r.job_id)

    # Reboot new app instance: lifespan must reconcile both jobs to failed/INTERRUPTED_ON_RESTART
    app2 = create_app(cfg)
    with TestClient(app2) as client:
        for stale_id in (stale_q.job_id, stale_r.job_id):
            job_res = client.get(f"/api/v1/jobs/{stale_id}", headers=_auth_headers())
            assert job_res.status_code == 200
            job_data = job_res.json()["data"]
            assert job_data["status"] == "failed"
            assert job_data["error"]["code"] == "INTERRUPTED_ON_RESTART"

        # Locks must now be released so new jobs succeed with 202
        new_a = client.post(
            "/api/v1/tracks/track_a/baseline",
            json={"benchmark_id": "ci_mock_a", "mock": True},
            headers=_auth_headers(),
        )
        assert new_a.status_code == 202
        new_b = client.post(
            "/api/v1/tracks/track_b/baseline",
            json={"benchmark_id": "ci_mock_b", "mock": True},
            headers=_auth_headers(),
        )
        assert new_b.status_code == 202
        _wait_for_job_terminal(client, new_a.json()["data"]["job_id"])
        _wait_for_job_terminal(client, new_b.json()["data"]["job_id"])


def test_run_e2e_stack_helpers_and_isolated_backend_only_launch(tmp_path: Path) -> None:
    """Verify R-E2E-1 stdlib launcher allocates distinct ports, isolates env, and exits 0."""
    api_port, web_port = allocate_distinct_ports(2, host="localhost")
    assert api_port != web_port
    assert 1024 <= api_port <= 65535
    assert 1024 <= web_port <= 65535

    iso_repo, iso_ws = prepare_isolated_stack_dir(_REPO_ROOT, tmp_path)
    assert (iso_repo / "configs" / "system.yaml").is_file()
    sys_cfg_path = iso_repo / "configs" / "system.yaml"
    sys_cfg_data = yaml.safe_load(sys_cfg_path.read_text(encoding="utf-8"))
    assert sys_cfg_data["workspace_root"] == iso_ws.as_posix()
    assert sys_cfg_data["ledger_db_path"] == (iso_ws / "ledger.sqlite").as_posix()

    secret_openai = "sk-" + "proj-" + ("FakeKey1" * 3)
    base_env = {
        "PATH": os.environ.get("PATH", ""),
        "OPENAI_API_KEY": secret_openai,
        "ANTHROPIC_API_KEY": "sk-" + "ant-" + ("FakeKey2" * 3),
        "RSI_API_BASE_URL": "https://proxy.example.com/v1",
    }
    b_env = build_backend_env(
        base_env,
        repo_root=_REPO_ROOT,
        host="localhost",
        api_port=api_port,
        web_port=web_port,
        token=_E2E_TOKEN,
    )
    assert "OPENAI_API_KEY" not in b_env
    assert "ANTHROPIC_API_KEY" not in b_env
    assert "RSI_API_BASE_URL" not in b_env
    assert b_env["RSI_API_TOKEN"] == _E2E_TOKEN
    assert b_env["RSI_PROVIDER"] == "mock"
    assert b_env["RSI_API_CORS_ORIGINS"] == f"http://localhost:{web_port}"

    f_env = build_frontend_env(
        base_env,
        host="localhost",
        api_port=api_port,
        web_port=web_port,
        token=_E2E_TOKEN,
    )
    assert "OPENAI_API_KEY" not in f_env
    assert f_env["VITE_DEV_PROXY_TARGET"] == f"http://localhost:{api_port}"
    assert f_env["E2E_BASE_URL"] == f"http://localhost:{web_port}"
    assert f_env["E2E_API_TOKEN"] == _E2E_TOKEN

    # Execute real launcher in --backend-only mode and confirm zero repo workspace pollution
    api_state_dir = _REPO_ROOT / "workspace" / "_api_state"
    existed_before = api_state_dir.exists()
    state_snapshot_before = (
        {
            p.relative_to(api_state_dir): p.stat().st_mtime_ns
            for p in api_state_dir.rglob("*")
            if p.is_file()
        }
        if existed_before
        else None
    )
    proc = subprocess.run(
        [sys.executable, "-B", "scripts/run_e2e_stack.py", "--backend-only"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "isolated workspace verified" in proc.stdout
    if not existed_before:
        assert not api_state_dir.exists()
    else:
        state_snapshot_after = {
            p.relative_to(api_state_dir): p.stat().st_mtime_ns
            for p in api_state_dir.rglob("*")
            if p.is_file()
        }
        assert state_snapshot_after == state_snapshot_before
