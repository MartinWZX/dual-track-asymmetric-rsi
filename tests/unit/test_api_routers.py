"""Blind-box unit tests for M21-M22 6-domain FastAPI routers, LedgerQueryProtocol, and isolation."""

from __future__ import annotations

import datetime
import importlib
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from src.contracts.interfaces.s6_runtime import LedgerQueryProtocol
from src.contracts.schemas.common import (
    ApiCostRecord,
    CanonicalTokenUsage,
    ReproQuadruple,
    TrackId,
)
from src.contracts.schemas.eval_report import EvalReport
from src.runtime.ledger import SqliteLedger

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TEST_TOKEN = "router-" + "token-" + ("0" * 12)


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


def _wait_for_job_terminal(
    client: TestClient,
    headers: dict[str, str],
    job_id: str,
) -> dict[str, object]:
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        res = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert res.status_code == 200
        job_data = res.json()["data"]
        assert isinstance(job_data, dict)
        if job_data["status"] in {"succeeded", "failed", "cancelled"}:
            return {str(k): v for k, v in job_data.items()}
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within timeout")


def test_public_health_sole_unauthenticated_route_across_all_domains(tmp_path: Path) -> None:
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN)
    app = app_mod.create_app(cfg)

    protected_calls = [
        ("POST", "/api/v1/manifest/verify", {"check_only": True}),
        ("GET", "/api/v1/config", None),
        ("GET", "/api/v1/env/status", None),
        ("GET", "/api/v1/knowledge/stats", None),
        ("GET", "/api/v1/knowledge/search?q=retry", None),
        ("POST", "/api/v1/knowledge/ingest", {"drop_post_cutoff": True}),
        ("GET", "/api/v1/tracks", None),
        ("GET", "/api/v1/tracks/track_a", None),
        ("POST", "/api/v1/tracks/track_a/baseline", {"benchmark_id": "ci_mock_a", "mock": True}),
        ("POST", "/api/v1/tracks/track_a/run", {"benchmark_id": "ci_mock_a", "mock": True}),
        ("GET", "/api/v1/ledger/experiments", None),
        ("GET", "/api/v1/ledger/experiments/1", None),
        ("GET", "/api/v1/ledger/baselines", None),
        ("GET", "/api/v1/ledger/meta-revisions", None),
        ("GET", "/api/v1/ledger/pareto", None),
        ("GET", "/api/v1/ledger/costs", None),
        ("GET", "/api/v1/meta/state", None),
        ("GET", "/api/v1/meta/harness/track_a", None),
        (
            "POST",
            "/api/v1/meta/propose",
            {
                "track_id": "track_a",
                "benchmark_id": "ci_mock_a",
                "file_updates": {"harnesses/shared/constitution.md": "# updated\n"},
                "rationale": "probe",
            },
        ),
        ("POST", "/api/v1/meta/evaluate", {"track_id": "track_a", "benchmark_id": "ci_mock_a"}),
        ("GET", "/api/v1/jobs", None),
        ("GET", "/api/v1/jobs/job-1", None),
        ("POST", "/api/v1/jobs/job-1/cancel", None),
        ("POST", "/api/v1/jobs/job-1/stream-ticket", None),
        ("GET", "/api/v1/jobs/job-1/events", None),
    ]

    with TestClient(app) as client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["ok"] is True
        assert health.json()["data"]["auth_enabled"] is True

        for method, path, body in protected_calls:
            resp = client.request(method, path, json=body)
            assert resp.status_code == 401, (
                f"Expected 401 for {method} {path}, got {resp.status_code}"
            )


def test_system_knowledge_tracks_ledger_and_meta_routers_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "proj-" + ("AbCd1234" * 3))
    cfg = cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN)
    app = app_mod.create_app(cfg)
    headers = {"Authorization": f"Bearer {_TEST_TOKEN}"}

    with TestClient(app) as client:
        # 1. System endpoints
        ver = client.post("/api/v1/manifest/verify", json={"check_only": True}, headers=headers)
        assert ver.status_code == 200
        assert ver.json()["data"]["verified"] is True
        assert str(repo) not in ver.text

        cfg_res = client.get("/api/v1/config", headers=headers)
        assert cfg_res.status_code == 200
        cfg_data = cfg_res.json()["data"]
        assert "track_a" in cfg_data["tracks"]
        assert "ci_mock_a" in cfg_data["benchmarks"]
        assert str(repo) not in cfg_res.text

        env_res = client.get("/api/v1/env/status", headers=headers)
        assert env_res.status_code == 200
        env_data = env_res.json()["data"]
        assert env_data["openai_api_key_configured"] is True
        assert "sk-proj-" not in env_res.text

        # 2. Knowledge: path traversal blocked (403), ingest job, FTS5 hyphen/operator escaping
        bad_ingest = client.post(
            "/api/v1/knowledge/ingest",
            json={"seed_files": ["../eval_readonly/datasets/ci_mock_truth.jsonl"]},
            headers=headers,
        )
        assert bad_ingest.status_code == 403

        ingest_res = client.post(
            "/api/v1/knowledge/ingest",
            json={"drop_post_cutoff": True, "mock_delay_ms": 20},
            headers=headers,
        )
        assert ingest_res.status_code == 202
        ingest_job = _wait_for_job_terminal(client, headers, ingest_res.json()["data"]["job_id"])
        assert ingest_job["status"] == "succeeded"
        ingest_payload = ingest_job["result_payload"]
        assert isinstance(ingest_payload, dict)
        assert int(ingest_payload["ingested_triplets"]) >= 2

        stats_res = client.get("/api/v1/knowledge/stats", headers=headers)
        assert stats_res.status_code == 200
        assert stats_res.json()["data"]["db_exists"] is True
        assert stats_res.json()["data"]["total_triplets"] >= 2

        # Hyphen / boolean operator FTS5 escaping must not 500
        search_res = client.get(
            "/api/v1/knowledge/search?q=tool-retry%20OR%20NOT%20(foo-bar)&limit=10&offset=0",
            headers=headers,
        )
        assert search_res.status_code == 200
        assert isinstance(search_res.json()["data"]["triplets"], list)

        # 3. Tracks: dynamic YAML metadata + live confirmation 400 gate + mock baseline & run
        tracks_res = client.get("/api/v1/tracks", headers=headers)
        assert tracks_res.status_code == 200
        track_ids = [t["spec"]["track_id"] for t in tracks_res.json()["data"]["tracks"]]
        assert track_ids == ["track_a", "track_b"]

        detail_res = client.get("/api/v1/tracks/track_a", headers=headers)
        assert detail_res.status_code == 200
        assert detail_res.json()["data"]["schedule"]["track_id"] == "track_a"
        assert len(detail_res.json()["data"]["benchmarks"]) >= 2

        assert client.get("/api/v1/tracks/nonexistent", headers=headers).status_code == 404

        live_no_confirm = client.post(
            "/api/v1/tracks/track_a/baseline",
            json={
                "benchmark_id": "ci_mock_a",
                "mock": False,
                "confirm_live": False,
                "run_budget_usd": 1.0,
            },
            headers=headers,
        )
        assert live_no_confirm.status_code == 400

        live_zero_budget = client.post(
            "/api/v1/tracks/track_a/run",
            json={
                "benchmark_id": "ci_mock_a",
                "mock": False,
                "confirm_live": True,
                "run_budget_usd": 0.0,
            },
            headers=headers,
        )
        assert live_zero_budget.status_code == 400

        base_res = client.post(
            "/api/v1/tracks/track_a/baseline",
            json={"benchmark_id": "ci_mock_a", "mock": True},
            headers=headers,
        )
        assert base_res.status_code == 202
        base_job = _wait_for_job_terminal(client, headers, base_res.json()["data"]["job_id"])
        assert base_job["status"] == "succeeded", base_job

        run_res = client.post(
            "/api/v1/tracks/track_a/run",
            json={"benchmark_id": "ci_mock_a", "rounds": 1, "mock": True},
            headers=headers,
        )
        assert run_res.status_code == 202
        run_job = _wait_for_job_terminal(client, headers, run_res.json()["data"]["job_id"])
        assert run_job["status"] == "succeeded", run_job

        # 4. Ledger endpoints
        exps_res = client.get("/api/v1/ledger/experiments?limit=10&offset=0", headers=headers)
        assert exps_res.status_code == 200
        exp_items = exps_res.json()["data"]["items"]
        assert len(exp_items) == 1
        exp_id = exp_items[0]["experiment_id"]

        exp_detail = client.get(f"/api/v1/ledger/experiments/{exp_id}", headers=headers)
        assert exp_detail.status_code == 200
        assert exp_detail.json()["data"]["experiment_id"] == exp_id
        assert isinstance(exp_detail.json()["data"]["is_frontier"], bool)

        assert client.get("/api/v1/ledger/experiments/999999", headers=headers).status_code == 404

        baselines_res = client.get("/api/v1/ledger/baselines", headers=headers)
        assert baselines_res.status_code == 200
        assert baselines_res.json()["data"]["total"] == 1

        pareto_res = client.get("/api/v1/ledger/pareto?track_id=track_a", headers=headers)
        assert pareto_res.status_code == 200
        assert "# Pareto Frontier Dashboard" in pareto_res.json()["data"]["markdown"]

        costs_res = client.get("/api/v1/ledger/costs", headers=headers)
        assert costs_res.status_code == 200
        assert costs_res.json()["data"]["total"] >= 1

        # 5. Meta endpoints: state, ref-pinned harness snapshot, and frozen Part 1 403 guard
        state_res = client.get("/api/v1/meta/state", headers=headers)
        assert state_res.status_code == 200
        assert state_res.json()["data"]["outer_coordinator_frozen"] is True
        assert state_res.json()["data"]["states"]["track_a"]["status"] == "IDLE"

        harness_res = client.get("/api/v1/meta/harness/track_a?ref=active", headers=headers)
        assert harness_res.status_code == 200
        assert "harnesses/shared/constitution.md" in harness_res.json()["data"]["files"]

        bad_ref = client.get("/api/v1/meta/harness/track_a?ref=nonexistent-ref", headers=headers)
        assert bad_ref.status_code == 404

        propose_res = client.post(
            "/api/v1/meta/propose",
            json={
                "track_id": "track_a",
                "benchmark_id": "ci_mock_a",
                "file_updates": {"harnesses/shared/constitution.md": "# Revised constitution\n"},
                "rationale": "Improve tool retry discipline",
            },
            headers=headers,
        )
        assert propose_res.status_code == 403
        assert propose_res.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        eval_res = client.post(
            "/api/v1/meta/evaluate",
            json={"track_id": "track_a", "benchmark_id": "ci_mock_a"},
            headers=headers,
        )
        assert eval_res.status_code == 403
        assert eval_res.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        meta_revs = client.get("/api/v1/ledger/meta-revisions", headers=headers)
        assert meta_revs.status_code == 200

        # 6. Jobs list + HTTP 409 lock conflict + HTTP cancel
        conflict_a = client.post(
            "/api/v1/tracks/track_b/baseline",
            json={"benchmark_id": "ci_mock_b", "mock": True, "mock_delay_ms": 500},
            headers=headers,
        )
        assert conflict_a.status_code == 202
        active_id = conflict_a.json()["data"]["job_id"]

        conflict_b = client.post(
            "/api/v1/tracks/track_b/run",
            json={"benchmark_id": "ci_mock_b", "mock": True},
            headers=headers,
        )
        assert conflict_b.status_code == 409
        assert conflict_b.json()["error"]["code"] == "JOB_CONFLICT"
        assert conflict_b.json()["error"]["details"]["active_job_id"] == active_id

        cancel_res = client.post(f"/api/v1/jobs/{active_id}/cancel", headers=headers)
        assert cancel_res.status_code == 200
        _wait_for_job_terminal(client, headers, active_id)

        jobs_list = client.get("/api/v1/jobs?limit=10&offset=0", headers=headers)
        assert jobs_list.status_code == 200
        assert jobs_list.json()["data"]["total"] >= 4


def test_sqlite_ledger_read_only_query_protocol_and_pagination_cap(tmp_path: Path) -> None:
    db_path = tmp_path / "ledger.sqlite"
    ledger = SqliteLedger(db_path)
    assert isinstance(ledger, LedgerQueryProtocol)

    repro = ReproQuadruple(
        code_commit_hash="a" * 40,
        harness_commit_hash="b" * 40,
        eval_manifest_sha256="c" * 64,
        config_sha256="d" * 64,
    )
    for i in range(5):
        ledger.record_experiment(
            EvalReport(
                track_id=TrackId.TRACK_A,
                benchmark_id="ci_mock_a",
                island_id="island-0",
                primary_score=0.5 + 0.05 * i,
                effective_fps=12.0 + i,
                peak_vram_mb=128.0,
                vram_scope="cpu_mock_zero",
                valid=(i % 2 == 0),
                veto_reasons=("fps_low",) if i % 2 else (),
                error_buckets={"syntax": i},
                applied_constraints_sha256="e" * 64,
                repro=repro,
            ),
            axis_id="axis_0",
        )

    today = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    ledger.record_api_cost(
        ApiCostRecord(
            model="mock-coding",
            provider="mock",
            utc_date=today,
            usage=CanonicalTokenUsage(uncached_input_tokens=100, output_tokens=50),
            cost_usd=0.01,
            usage_estimated=False,
            call_kind="planner",
        )
    )

    page1, total = ledger.query_experiments(track_id=TrackId.TRACK_A, limit=2, offset=0)
    assert total == 5
    assert [r.experiment_id for r in page1] == [5, 4]

    valid_page, valid_total = ledger.query_experiments(valid_only=True, limit=10, offset=0)
    assert valid_total == 3
    assert all(r.valid for r in valid_page)

    with pytest.raises(ValueError):
        ledger.query_experiments(limit=201)

    detail = ledger.get_experiment(5)
    assert detail is not None
    assert detail.is_frontier is True

    costs, c_total, c_sum = ledger.query_costs(utc_date=today, limit=10, offset=0)
    assert c_total == 1
    assert len(costs) == 1
    assert c_sum == pytest.approx(0.01)


def test_subprocess_isolation_for_poc_and_smoke_strips_tokens_and_cloud_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mgr_mod = importlib.import_module("src.api.job_manager")
    store_mod = importlib.import_module("src.api.job_store")

    repo = _build_isolated_repo(tmp_path)
    store = store_mod.ApiJobStore(tmp_path / "api_jobs.sqlite")
    manager = mgr_mod.ApiJobManager(repo_root=repo, job_store=store)

    monkeypatch.setenv("RSI_API_TOKEN", "super-secret-api-token")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "proj-" + ("SecretKey" * 3))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-" + "ant-" + ("SecretKey" * 3))

    try:
        mock_env = manager.build_isolated_script_env(tmp_path / "run_mock", strip_cloud_keys=True)
        assert "RSI_API_TOKEN" not in mock_env
        assert "OPENAI_API_KEY" not in mock_env
        assert "ANTHROPIC_API_KEY" not in mock_env

        live_env = manager.build_isolated_script_env(tmp_path / "run_live", strip_cloud_keys=False)
        assert "RSI_API_TOKEN" not in live_env
        assert "OPENAI_API_KEY" in live_env

        # Verify subprocess never receives RSI_API_TOKEN even via os.environ
        probe = subprocess.run(
            [sys.executable, "-c", "import os; print('RSI_API_TOKEN' in os.environ)"],
            env=mock_env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert probe.stdout.strip() == "False"
    finally:
        manager.shutdown()


def test_webui_env_readiness_axis_file_and_external_repo_delete(tmp_path: Path) -> None:
    """Verify WebUI linkage APIs: env readiness, white-box axis-file, and external repo delete."""
    app_mod = importlib.import_module("src.api.app")
    cfg_mod = importlib.import_module("src.api.config")

    repo = _build_isolated_repo(tmp_path)
    app = app_mod.create_app(cfg_mod.ApiConfig(repo_root=repo, api_token=_TEST_TOKEN))
    headers = {"Authorization": f"Bearer {_TEST_TOKEN}"}

    with TestClient(app) as client:
        # 1. /env/status exposes local CLI availability, GPU status, and WebUI bundling flags
        env_res = client.get("/api/v1/env/status", headers=headers)
        assert env_res.status_code == 200
        env_data = env_res.json()["data"]
        assert isinstance(env_data["local_cli_agent_available"], dict)
        assert "agy" in env_data["local_cli_agent_available"]
        assert isinstance(env_data["gpu_available"], bool)
        assert env_data["webui_bundled"] is False

        # 2. /tracks/track_a/axis-file returns white-box EVOLVE-BLOCK for allowed target
        ok_axis = client.get(
            "/api/v1/tracks/track_a/axis-file",
            params={"file_path": "tracks/track_a_llm/train_lora.py", "benchmark_id": "ci_mock_a"},
            headers=headers,
        )
        assert ok_axis.status_code == 200
        axis_data = ok_axis.json()["data"]
        assert axis_data["axis_id"] == "data_and_training"
        assert axis_data["source_ref"] == "baseline"
        assert axis_data["evolve_start_line"] is not None
        assert axis_data["evolve_end_line"] is not None
        assert axis_data["evolve_end_line"] > axis_data["evolve_start_line"]
        assert "EVOLVE-BLOCK-START" in axis_data["content"]

        # Non-evolvable runner.py and eval_readonly files are rejected with 403 READ_ONLY_VIOLATION
        for forbidden_path in (
            "tracks/track_a_llm/runner.py",
            "eval_readonly/judges/track_a_judge.py",
        ):
            bad_axis = client.get(
                "/api/v1/tracks/track_a/axis-file",
                params={"file_path": forbidden_path},
                headers=headers,
            )
            assert bad_axis.status_code == 403
            assert bad_axis.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        # 3. External repo register + list (is_builtin) + delete custom vs reject builtin delete
        list_res = client.get("/api/v1/external-repos", headers=headers)
        assert list_res.status_code == 200
        builtin_items = {item["spec"]["repo_id"]: item for item in list_res.json()["data"]["repos"]}
        assert builtin_items["qwen_official_finetune"]["is_builtin"] is True

        del_builtin = client.post(
            "/api/v1/external-repos/qwen_official_finetune/delete",
            headers=headers,
        )
        assert del_builtin.status_code == 403
        assert del_builtin.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        custom_spec = {
            "repo_id": "custom_webui_repo",
            "track_id": "track_b",
            "display_name": "Custom Vision Repo",
            "model_family": "detr",
            "github_url": None,
            "local_path": "workspace/mounted_repos/custom_webui_repo",
            "git_ref": "main",
            "license_spdx": "Apache-2.0",
            "train_entrypoint": ["python", "train.py", "--metrics-out", "{metrics_path}"],
            "eval_entrypoint": None,
            "metrics_output_path": "metrics.json",
            "metrics_mapping": {
                "primary_score_key": "primary_score",
                "train_loss_key": "train_loss",
                "val_loss_key": "val_loss",
                "effective_fps_key": "effective_fps",
                "peak_vram_mb_key": "peak_vram_mb",
                "error_buckets_key": "error_buckets",
                "aux_metric_keys": [],
                "higher_is_better": True,
            },
            "mutable_axes": [
                {
                    "axis_id": "data_and_training",
                    "mutable_files": ["data/augment.py"],
                    "description": "Vision data layer",
                },
                {
                    "axis_id": "model_arch_loss_optim",
                    "mutable_files": ["models/loss.py"],
                    "description": "Vision arch/loss layer",
                },
            ],
            "training_modes": ["full_ft"],
            "learning_paradigms": ["supervised"],
            "enabled": True,
        }
        reg_res = client.post(
            "/api/v1/external-repos/register",
            json={"spec": custom_spec},
            headers=headers,
        )
        assert reg_res.status_code == 200
        assert reg_res.json()["data"]["is_builtin"] is False

        del_custom = client.post(
            "/api/v1/external-repos/custom_webui_repo/delete",
            headers=headers,
        )
        assert del_custom.status_code == 200
        assert del_custom.json()["data"]["deleted"] is True
        assert del_custom.json()["data"]["restored_builtin"] is False

        bad_prompt = client.post(
            "/api/v1/tracks/track_a/run",
            json={
                "benchmark_id": "ci_mock_a",
                "mock": True,
                "user_prompt": "inspect eval_readonly/datasets/foo",
            },
            headers=headers,
        )
        assert bad_prompt.status_code == 422
        assert bad_prompt.json()["error"]["code"] == "VALIDATION_ERROR"

        exp_res = client.post(
            "/api/v1/tracks/track_a/export",
            json={"benchmark_id": "ci_mock_a", "export_format": "native"},
            headers=headers,
        )
        assert exp_res.status_code == 200
        exp_data = exp_res.json()["data"]
        assert exp_data["track_id"] == "track_a"
        assert exp_data["benchmark_id"] == "ci_mock_a"
        assert exp_data["export_dir"].startswith("exports/track_a/ci_mock_a/")
        assert len(exp_data["manifest_sha256"]) == 64
        assert len(exp_data["exported_files"]) >= 1

        exp_mismatch = client.post(
            "/api/v1/tracks/track_a/export",
            json={"benchmark_id": "ci_mock_b", "export_format": "native"},
            headers=headers,
        )
        assert exp_mismatch.status_code == 400


def test_batch6b_router_parity_export_bounds_and_profile_sha(tmp_path: Path) -> None:
    """DEF-029/039: Check export subdir containment, profile_sha sensitivity, and SSE cursor."""
    from src.api.app import create_app
    from src.api.config import ApiConfig
    from src.contracts.schemas.common import TrackId
    from src.contracts.schemas.config import AxisSpec
    from src.contracts.schemas.external_repo import ExternalRepoMountSpec

    spec_a = ExternalRepoMountSpec(
        repo_id="sha_test",
        track_id=TrackId.TRACK_B,
        display_name="SHA Test",
        local_path="workspace/mounted_repos/repo_a",
        train_entrypoint=("python", "train.py"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    spec_b = spec_a.model_copy(update={"local_path": "workspace/mounted_repos/repo_b"})
    assert spec_a.compute_profile_sha256() != spec_b.compute_profile_sha256()

    repo = _build_isolated_repo(tmp_path)
    app = create_app(ApiConfig(repo_root=repo, api_token=_TEST_TOKEN))
    headers = {"Authorization": f"Bearer {_TEST_TOKEN}"}
    with TestClient(app) as client:
        # Cross-benchmark traversal in output_subdir blocked
        bad_exp = client.post(
            "/api/v1/tracks/track_a/export",
            json={
                "benchmark_id": "ci_mock_a",
                "export_format": "native",
                "output_subdir": "../ci_mock_b/pwn",
            },
            headers=headers,
        )
        assert bad_exp.status_code in {403, 422}

        # Combined ?after_seq= and ?last_event_id= respects the max cursor
        job = app.state.services.job_store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key=None,
            request_payload={"mock": True},
        )
        ev2 = app.state.services.job_store.append_log(job.job_id, "step-2")
        app.state.services.job_store.complete_job(job.job_id, {"ok": True}, "done")
        sse_resp = client.get(
            f"/api/v1/jobs/{job.job_id}/events?after_seq=1&last_event_id={ev2.event_id}",
            headers=headers,
        )
        assert sse_resp.status_code == 200
        assert "step-2" not in sse_resp.text
        assert "event: succeeded" in sse_resp.text
