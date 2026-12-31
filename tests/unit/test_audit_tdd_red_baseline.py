"""Regression tests covering hardened P0/P1 backend, sandbox, API, and judge defects.

Each test exercises the real system under test without mocking core logic.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from eval_readonly.judges import pareto_scorer, track_b_judge
from src.api.app import create_app
from src.api.config import ApiConfig
from src.api.job_store import ApiJobStore
from src.api.security import sanitize_text_for_api
from src.contracts.exceptions import (
    PatchValidationError,
    ReadOnlyViolationError,
)
from src.contracts.process_utils import terminate_process_tree
from src.contracts.redactor import (
    REDACTED_PLACEHOLDER,
    contains_sensitive_data,
    redact_mapping,
    redact_text,
    redact_url,
)
from src.contracts.schemas.api import ApiErrorDetail
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    AxisSpec,
    apply_runtime_overrides,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
)
from src.contracts.schemas.eval_report import EvalReport
from src.contracts.schemas.external_repo import (
    ExternalInputContract,
    ExternalMetricsMapping,
    ExternalRepoInspectionSummary,
    ExternalRepoMountSpec,
    ExternalResourceConstraints,
    ExternalTrainingMetrics,
)
from src.contracts.schemas.hypothesis import FileEditProposal
from src.contracts.schemas.meta_review import FsmStateRecord, MetaRevisionDecision
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import PatchEngine
from src.orchestrator.scheduler import OrchestratorScheduler
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.planner import CloudPlanner
from src.runtime.external_repo_adapter import (
    ExternalRepoAdapter,
    _apply_local_oom_backoff,
    _detect_license_spdx,
    _parse_dependency_hints,
    _resolve_entrypoint_script,
)
from src.runtime.hardware_monitor import _sample_nvml_vram_mb
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import SandboxRunner
from tracks.track_a_llm.data_flywheel import FlywheelRecipe, compute_sample_weights

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _init_git_repo(repo_dir: Path, files: dict[str, str]) -> str:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "AuditBot"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "audit@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    for rel, text in files.items():
        target = repo_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    out = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


# ---------------------------------------------------------------------------
# P0 Defects (DEF-001, DEF-003, DEF-004, DEF-005, DEF-006)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        'from typing import get_type_hints\ndef f(x: "1+1"):\n    return x\n',
        "from typing import operator\nX = operator.attrgetter('real')(1)\n",
        "from dataclasses import types\nX = types.SimpleNamespace(a=1)\n",
    ],
)
def test_def001_patch_engine_blocks_typing_and_dataclasses_rce_escapes(
    tmp_path: Path,
    payload: str,
) -> None:
    """DEF-001 (P0): PatchEngine must reject typing/dataclasses RCE gadgets."""
    wt = tmp_path / "wt"
    rel = "tracks/track_a_llm/local_harness.py"
    _init_git_repo(
        wt,
        {
            rel: (
                '"""Harness."""\n'
                "# EVOLVE-BLOCK-START\n"
                "X = 1\n"
                "# EVOLVE-BLOCK-END\n"
            )
        },
    )
    engine = PatchEngine()
    proposal = FileEditProposal(
        target_file=rel,
        evolve_block_content=payload,
        rationale="Attempt sandbox escape via stdlib re-export",
    )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(wt, proposal, allowed_files=[rel])


def test_def003_job_store_guards_terminal_state_overwrites(tmp_path: Path) -> None:
    """DEF-003 (P0): Terminal job statuses must not overwrite each other."""
    store = ApiJobStore(tmp_path / "jobs.sqlite")
    job = store.create_job(
        kind="track_run",
        track_id="track_a",
        benchmark_id="ci_mock_a",
        lock_key="track:track_a:ci_mock_a",
        request_payload={"mock": True},
    )
    store.mark_running(job.job_id, "running")
    store.mark_cancelled(job.job_id, "user cancelled")

    store.complete_job(job.job_id, {"rounds": 1}, "late completion")
    after_complete = store.get_job(job.job_id)
    assert after_complete is not None
    assert after_complete.status == "cancelled"

    store.fail_job(
        job.job_id,
        ApiErrorDetail(code="LATE_FAIL", message="late error"),
    )
    after_fail = store.get_job(job.job_id)
    assert after_fail is not None
    assert after_fail.status == "cancelled"

    job2 = store.create_job(
        kind="track_run",
        track_id="track_a",
        benchmark_id="ci_mock_a",
        lock_key="track:track_a:ci_mock_a",
        request_payload={"mock": True},
    )
    store.mark_running(job2.job_id, "running")
    store.complete_job(job2.job_id, {"done": True}, "finished")
    store.mark_cancelled(job2.job_id, "late cancel")
    after_late_cancel = store.get_job(job2.job_id)
    assert after_late_cancel is not None
    assert after_late_cancel.status == "succeeded"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group check")
def test_def004_terminate_process_tree_never_kills_caller_pgrp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEF-004 (P0): terminate_process_tree must never killpg the caller's own pgrp."""
    caller_pgrp = os.getpgrp()
    killpg_calls: list[tuple[int, int]] = []
    real_killpg = os.killpg

    def _guarded_killpg(pgid: int, sig: int) -> None:
        killpg_calls.append((pgid, sig))
        if pgid == caller_pgrp:
            raise AssertionError(f"Attempted to kill caller's own process group {pgid}!")
        real_killpg(pgid, sig)

    monkeypatch.setattr(os, "killpg", _guarded_killpg)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        start_new_session=False,
    )
    try:
        terminate_process_tree(proc)
        assert proc.poll() is not None
        assert all(pgid != caller_pgrp for pgid, _ in killpg_calls)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_def005_export_baseline_model_blocks_cross_repo_traversal(tmp_path: Path) -> None:
    """DEF-005 (P0): export_baseline_model must confine output_subdir to exports/<repo_id>."""
    src_repo = tmp_path / "src_repo"
    src_repo.mkdir()
    (src_repo / "train.py").write_text("print('ok')\n", encoding="utf-8")
    spec = ExternalRepoMountSpec(
        repo_id="repo_a",
        track_id=TrackId.TRACK_B,
        display_name="Repo A",
        local_path=str(src_repo),
        train_entrypoint=("python", "train.py"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", description="d", mutable_files=("train.py",)),
        ),
    )
    adapter = ExternalRepoAdapter()
    with pytest.raises(ReadOnlyViolationError):
        adapter.export_baseline_model(
            spec,
            tmp_path / "ws",
            tmp_path,
            output_subdir="../repo_b/pwned",
            mock=True,
        )


def test_def005_island_ratchet_blocks_island_id_path_traversal(tmp_path: Path) -> None:
    """DEF-005 (P0): IslandRatchet must reject path traversal in island_id."""
    ws = tmp_path / "ws"
    victim = ws / "track_a" / "victim_dir"
    victim.mkdir(parents=True)
    sentinel = victim / "keep.txt"
    sentinel.write_text("precious", encoding="utf-8")

    ratchet = IslandRatchet(ws, _REPO_ROOT)
    base_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a"])

    with pytest.raises((ValueError, ReadOnlyViolationError)):
        ratchet.prepare_island(
            TrackId.TRACK_A,
            "ci_mock_a",
            "../../victim_dir",
            base_sha,
        )
    assert sentinel.exists()


def test_def006_redactor_catches_bearer_json_and_non_http_url_creds() -> None:
    """DEF-006 (P0): Redactor & API sanitizer must catch Bearer, JSON, DB URL, and key=path."""
    bearer_txt = "Authorization: " + "Bearer " + "eyJhbGciOiJIUzI1NiJ9.abcdef123456.sig7890"
    assert contains_sensitive_data(bearer_txt) != []

    pwd_txt = "pass" + "word=" + "SuperSecretValue12345"
    assert contains_sensitive_data(pwd_txt) != []

    json_txt = '{"api_' + 'key": "' + "CustomOpaqueSecret987654" + '"}'
    redacted_json = redact_text(json_txt)
    assert "CustomOpaqueSecret987654" not in redacted_json

    db_url = "postgresql" + "://admin:MyDbPass999" + "@db.internal.example:5432/app"
    assert "MyDbPass999" not in redact_text(db_url)
    assert contains_sensitive_data(db_url) != []

    mapped = redact_mapping({"openai_api_key": "opaque_secret_val_12345"})
    assert mapped["openai_api_key"] == REDACTED_PLACEHOLDER

    key_path = "failed at path=" + "/Users" + "/alice/private/model.py"
    sanitized = sanitize_text_for_api(key_path)
    assert "/alice/private" not in sanitized


# ---------------------------------------------------------------------------
# P1 Defects (DEF-008..DEF-026)
# ---------------------------------------------------------------------------


def test_def008_oom_backoff_does_not_git_add_untracked_checkpoints(tmp_path: Path) -> None:
    """DEF-008 (P1): OOM retry commit must stage only target_files, never untracked artifacts."""
    src_repo = tmp_path / "ext_repo"
    src_repo.mkdir()
    (src_repo / "cfg.py").write_text(
        "# EVOLVE-BLOCK-START\nbatch_size = 8\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    (src_repo / "train.py").write_text(
        "import json, pathlib, sys\n"
        "from cfg import batch_size\n"
        "pathlib.Path('checkpoint.bin').write_bytes(b'weights')\n"
        "if batch_size > 4:\n"
        "    sys.stderr.write('RuntimeError: CUDA out of memory\\n')\n"
        "    sys.exit(1)\n"
        "out = pathlib.Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.write_text(json.dumps({'primary_score': 0.8}), encoding='utf-8')\n",
        encoding="utf-8",
    )
    spec = ExternalRepoMountSpec(
        repo_id="oom_clean_repo",
        track_id=TrackId.TRACK_B,
        display_name="OOM Clean",
        local_path=str(src_repo),
        train_entrypoint=(sys.executable, "train.py", "--out", "{metrics_path}"),
        resource_constraints=ExternalResourceConstraints(max_oom_retries=2),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", description="d", mutable_files=("cfg.py",)),
        ),
    )
    ws = tmp_path / "ws"
    adapter = ExternalRepoAdapter()
    base_commit = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    wt = adapter.prepare_generation_worktree(spec, ws, 1, base_commit)
    adapter.run_training_with_oom_backoff(
        spec,
        wt,
        ws / "runs" / "gen-1",
        active_mutable_files=("cfg.py",),
        mock=False,
        workspace_root=ws,
        repo_root=tmp_path,
    )
    ls_tree = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"],
        cwd=wt,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "checkpoint.bin" not in ls_tree


def test_def009_builtin_track_export_rejects_fake_onnx_format(tmp_path: Path) -> None:
    """DEF-009 (P1, DEC-003=A): Built-in surrogate track export must reject non-native formats."""
    cfg = ApiConfig(
        repo_root=_REPO_ROOT,
        workspace_root=tmp_path / "ws",
        api_token="",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tracks/track_a/export",
            json={"benchmark_id": "ci_mock_a", "export_format": "onnx"},
        )
    assert resp.status_code == 400
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "UNSUPPORTED_EXPORT_FORMAT"


def test_def011_external_repo_does_not_crash_on_cpu_host_with_pynvml_installed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEF-011 (P1): ExternalRepoAdapter must not crash when pynvml is installed without GPU."""
    src_repo = tmp_path / "cpu_repo"
    src_repo.mkdir()
    (src_repo / "train.py").write_text(
        "import json, pathlib, sys\n"
        "out = pathlib.Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.write_text(json.dumps({'primary_score': 0.75}), encoding='utf-8')\n",
        encoding="utf-8",
    )
    spec = ExternalRepoMountSpec(
        repo_id="cpu_pynvml_repo",
        track_id=TrackId.TRACK_B,
        display_name="CPU Repo",
        local_path=str(src_repo),
        train_entrypoint=(sys.executable, "train.py", "--out", "{metrics_path}"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", description="d", mutable_files=("train.py",)),
        ),
    )

    real_find_spec = importlib.util.find_spec

    def _fake_find_spec(name: str, package: str | None = None) -> Any:
        if name == "pynvml":
            return object()
        return real_find_spec(name, package)

    class _FakeNvmlModule(types.ModuleType):
        def nvmlInit(self) -> None:
            raise RuntimeError("Driver Not Loaded")

    fake_nvml = _FakeNvmlModule("pynvml")
    monkeypatch.setattr(importlib.util, "find_spec", _fake_find_spec)
    monkeypatch.setitem(sys.modules, "pynvml", fake_nvml)

    ws = tmp_path / "ws"
    adapter = ExternalRepoAdapter()
    base = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    wt = adapter.prepare_generation_worktree(spec, ws, 0, base)
    _tel, metrics = adapter.run_training_entrypoint(
        spec,
        wt,
        ws / "runs" / "gen-0",
        mock=False,
        workspace_root=ws,
        repo_root=tmp_path,
    )
    assert metrics.primary_score == pytest.approx(0.75)


def test_def012_scheduler_fresh_ledger_reconcile_without_bootstrap_ref(tmp_path: Path) -> None:
    """DEF-012 (P1): Fresh SqliteLedger + OrchestratorScheduler must reconcile without crash."""
    ws = tmp_path / "ws"
    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml").model_copy(
        update={"workspace_root": str(ws)}
    )
    schedule = load_track_schedule_config(_REPO_ROOT / "configs" / "schedule_track_a.yaml")
    benches = load_extrapolation_bench_config(
        _REPO_ROOT / "configs" / "extrapolation_bench.yaml"
    )
    pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")

    ledger = SqliteLedger(ws / "ledger.sqlite")
    harness = HarnessRegistry(ws, _REPO_ROOT)
    ratchet = IslandRatchet(ws, _REPO_ROOT)
    router = ApiRouter(sys_cfg, pricing, ledger)
    planner = CloudPlanner(router, model="mock-reasoning")
    scheduler = OrchestratorScheduler(
        config=sys_cfg,
        schedule=schedule,
        benchmarks=benches,
        repo_root=_REPO_ROOT,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=PatchEngine(),
        sandbox_runner=SandboxRunner(sys_cfg),
        judge_adapter=JudgeAdapter(sys_cfg, repo_root=_REPO_ROOT),
        planner=planner,
        harness_registry=harness,
        mock=True,
    )
    scheduler.reconcile_on_startup(TrackId.TRACK_A, "ci_mock_a")
    state = ledger.get_fsm_state(TrackId.TRACK_A)
    assert state.active_harness_commit != ""


def test_def013_mock_router_produces_non_noop_evolve_block(tmp_path: Path) -> None:
    """DEF-013 (P1): provider='mock' proposal must pass PatchEngine without no-op failure."""
    wt = tmp_path / "wt"
    rel = "tracks/track_a_llm/local_harness.py"
    src_text = (
        '"""Harness."""\n'
        "# EVOLVE-BLOCK-START\n"
        "THRESHOLD = 0.5\n"
        "# EVOLVE-BLOCK-END\n"
    )
    parent_sha = _init_git_repo(wt, {rel: src_text})
    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")
    router = ApiRouter(sys_cfg, pricing, ledger)

    user_prompt = json.dumps(
        {
            "track_id": "track_a",
            "benchmark_id": "ci_mock_a",
            "axis_id": "local_prompt_harness",
            "parent_commit": parent_sha,
            "allowed_files": [rel],
            "file_contents": {rel: src_text},
            "retrieved_triplets": [],
        }
    )
    parsed = router.complete_json(
        model="mock-reasoning",
        system_prompt="system",
        user_prompt=user_prompt,
    )
    edit = parsed["edit"]
    assert isinstance(edit, dict)
    proposal = FileEditProposal(
        target_file=str(edit["target_file"]),
        evolve_block_content=str(edit["evolve_block_content"]),
        rationale=str(edit["rationale"]),
    )
    res = PatchEngine().apply_patch(wt, proposal, allowed_files=[rel])
    assert res.applied is True
    assert res.new_commit_hash != parent_sha


def test_def014_planner_analyze_external_repo_allows_host_local_path(tmp_path: Path) -> None:
    """DEF-014 (P1): analyze_external_repo accepts real local host paths without egress fail."""
    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    ledger = SqliteLedger(tmp_path / "ledger.sqlite")
    planner = CloudPlanner(ApiRouter(sys_cfg, pricing, ledger), model="mock-reasoning")

    inspection = ExternalRepoInspectionSummary(
        repo_id_hint="demo_qwen",
        local_path="/home" + "/developer/projects/demo_qwen",
        detected_license="Apache-2.0",
        top_level_entries=("train.py", "README.md"),
        training_candidates=("train.py",),
        config_candidates=("config.yaml",),
    )
    plan = planner.analyze_external_repo(inspection=inspection, harness_files={}, mock=True)
    assert plan.suggested_spec.repo_id == "demo_qwen"


def test_def015_api_config_rejects_whitespace_token_and_non_loopback_no_auth() -> None:
    """DEF-015 (P1, DEC-005=A): Reject whitespace-only token & non-loopback empty-token bind."""
    with pytest.raises(ValueError):
        ApiConfig.from_env(_REPO_ROOT, environ={"RSI_API_TOKEN": "   "})

    with pytest.raises(ValueError):
        ApiConfig.from_env(
            _REPO_ROOT,
            environ={"RSI_API_HOST": "0.0.0.0", "RSI_API_TOKEN": ""},
        )


def test_def016_copyleft_lgpl_sspl_ultralytics_and_locked_delete_blocked(
    tmp_path: Path,
) -> None:
    """DEF-016 (P1): Detect LGPL/SSPL, ultralytics past 30 deps, and block deleting locked repo."""
    lgpl_dir = tmp_path / "lgpl_repo"
    lgpl_dir.mkdir()
    (lgpl_dir / "LICENSE").write_text(
        "GNU LESSER GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n",
        encoding="utf-8",
    )
    assert "LGPL" in _detect_license_spdx(lgpl_dir)

    deps_dir = tmp_path / "deps_repo"
    deps_dir.mkdir()
    lines = [f"pkg-{i}==1.0.0" for i in range(35)] + ["ultralytics>=8.0.0"]
    (deps_dir / "requirements.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    hints = _parse_dependency_hints(deps_dir)
    assert "ultralytics" in hints

    ws = tmp_path / "ws"
    src_repo = tmp_path / "locked_repo"
    src_repo.mkdir()
    (src_repo / "train.py").write_text(
        "# EVOLVE-BLOCK-START\nLR = 1e-4\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    cfg = ApiConfig(
        repo_root=_REPO_ROOT,
        workspace_root=ws,
        api_token="",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        spec = ExternalRepoMountSpec(
            repo_id="locked_custom",
            track_id=TrackId.TRACK_B,
            display_name="Locked Custom",
            local_path=str(src_repo),
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(
                    axis_id="data_and_training",
                    description="d",
                    mutable_files=("train.py",),
                ),
            ),
            pipeline_status="codified_locked",
        )
        locked = spec.model_copy(
            update={"codified_profile_sha256": spec.compute_profile_sha256()}
        )
        reg = client.post(
            "/api/v1/external-repos/register",
            json={"spec": locked.model_dump(mode="json"), "unlock_codified": True},
        )
        assert reg.status_code == 200
        delete_resp = client.post("/api/v1/external-repos/locked_custom/delete")
        assert delete_resp.status_code in {403, 409}


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink check")
def test_def017_external_repo_blocks_symlink_read_and_write(tmp_path: Path) -> None:
    """DEF-017 (P1): Block symlinked README leakage and intra-worktree symlink overwrite."""
    secret_file = tmp_path / "host_secret.txt"
    secret_file.write_text("TOP_SECRET_HOST_CONTENT", encoding="utf-8")

    repo_dir = tmp_path / "sym_repo"
    repo_dir.mkdir()
    (repo_dir / "README.md").symlink_to(secret_file)
    (repo_dir / "train.py").write_text("print('ok')\n", encoding="utf-8")

    adapter = ExternalRepoAdapter()
    summary = adapter.inspect_repo_structure(str(repo_dir), tmp_path)
    assert "TOP_SECRET_HOST_CONTENT" not in summary.readme_excerpt

    wt = tmp_path / "wt_sym"
    _init_git_repo(
        wt,
        {
            "eval.py": "EVAL_SENTINEL = True\n",
        },
    )
    (wt / "mutable.py").symlink_to(wt / "eval.py")
    edit = FileEditProposal(
        target_file="mutable.py",
        evolve_block_content="HACKED = True\n",
        rationale="symlink overwrite test",
    )
    with pytest.raises(ReadOnlyViolationError):
        adapter.apply_file_edit(wt, edit, ("mutable.py",))
    assert "EVAL_SENTINEL = True" in (wt / "eval.py").read_text(encoding="utf-8")


def test_def019_hardware_monitor_dedupes_nvml_and_filters_not_available_sentinel() -> None:
    """DEF-019 (P1): Dedupe compute+graphics PIDs and ignore NVML_VALUE_NOT_AVAILABLE."""
    pid = os.getpid()
    not_avail = 0xFFFFFFFFFFFFFFFF
    proc_real = types.SimpleNamespace(pid=pid, usedGpuMemory=512 * 1024 * 1024)
    proc_sentinel = types.SimpleNamespace(pid=pid, usedGpuMemory=not_avail)

    fake_nvml = types.SimpleNamespace(
        nvmlDeviceGetCount=lambda: 1,
        nvmlDeviceGetHandleByIndex=lambda _idx: "gpu0",
        nvmlDeviceGetComputeRunningProcesses=lambda _h: [proc_real],
        nvmlDeviceGetGraphicsRunningProcesses=lambda _h: [proc_real, proc_sentinel],
        nvmlDeviceGetMemoryInfo=lambda _h: types.SimpleNamespace(used=2048 * 1024 * 1024),
    )
    vram_mb, scope = _sample_nvml_vram_mb(fake_nvml, pid)
    assert scope == "process_nvml"
    assert vram_mb == pytest.approx(512.0, abs=1.0)


def test_def020_ledger_pruner_preserves_latest_island_exp_dir(tmp_path: Path) -> None:
    """DEF-020 (P1): prune_non_frontier_artifacts must preserve latest_by_island exp_<id>."""
    ws = tmp_path / "ws"
    ledger = SqliteLedger(ws / "ledger.sqlite")

    def _make_report(score: float, commit: str, island_id: str) -> EvalReport:
        return EvalReport(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            island_id=island_id,
            primary_score=score,
            effective_fps=100.0,
            peak_vram_mb=100.0,
            vram_scope="cpu_mock_zero",
            valid=True,
            applied_constraints_sha256="a" * 64,
            repro=ReproQuadruple(
                code_commit_hash=commit,
                harness_commit_hash="b" * 40,
                eval_manifest_sha256="d" * 64,
                config_sha256="c" * 64,
            ),
            ab_arm="none",
        )

    exp1 = ledger.record_experiment(
        _make_report(0.90, "1" * 40, "island-0"),
        axis_id="local_prompt_harness",
    )
    exp2 = ledger.record_experiment(
        _make_report(0.50, "2" * 40, "island-1"),
        axis_id="local_prompt_harness",
    )

    runs_dir = ws / "runs"
    dir1 = runs_dir / f"exp_{exp1}"
    dir2 = runs_dir / f"exp_{exp2}"
    dir1.mkdir(parents=True)
    dir2.mkdir(parents=True)

    ledger.prune_non_frontier_artifacts(ws, protected_paths=[])
    assert dir1.exists()
    assert dir2.exists()


def test_def022_external_repo_oom_regex_boundary_and_working_subdir(tmp_path: Path) -> None:
    """DEF-022 (P1): OOM backoff must respect word boundaries/comments & working_subdir."""
    wt = tmp_path / "wt"
    (wt / "sub").mkdir(parents=True)
    (wt / "sub" / "eval.py").write_text("print('eval')\n", encoding="utf-8")
    cfg_file = wt / "cfg.yaml"
    cfg_file.write_text(
        "# batch_size: 16\n"
        "eval_batch_size: 16\n"
        "batch_size: 8\n",
        encoding="utf-8",
    )
    changes = _apply_local_oom_backoff(wt, ("cfg.yaml",))
    updated = cfg_file.read_text(encoding="utf-8")
    assert "# batch_size: 16" in updated
    assert "eval_batch_size: 16" in updated
    assert "batch_size: 4" in updated
    assert len(changes) == 1

    resolved = _resolve_entrypoint_script(("python", "eval.py"), wt / "sub")
    assert resolved == (wt / "sub" / "eval.py").resolve()


def test_def023_track_a_flywheel_negative_weight_no_crash() -> None:
    """DEF-023 (P1): Negative slice priority must not produce complex TypeError."""
    recipe = FlywheelRecipe(min_sample_weight=0.05, hard_case_upsample=0.8)
    samples: list[dict[str, object]] = [{"error_bucket": "neg"}]
    weights = compute_sample_weights(samples, {"neg": -5.0}, recipe)
    assert len(weights) == 1
    assert weights[0] >= recipe.min_sample_weight


def test_def024_readonly_judges_preserve_buckets_and_guard_nan_pareto(tmp_path: Path) -> None:
    """DEF-024 (P1, DEC-002=A): track_b_judge preserves truth bucket & pareto guards NaN."""
    truth = tmp_path / "truth.jsonl"
    preds = tmp_path / "preds.jsonl"
    truth.write_text(
        json.dumps(
            {
                "sample_id": "s1",
                "target": {"label": "cone", "boxes": [[0.0, 0.0, 10.0, 10.0]]},
                "error_bucket": "small_object_box",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    preds.write_text(
        json.dumps(
            {
                "sample_id": "s1",
                "prediction": {"label": "cone", "boxes": [[50.0, 50.0, 60.0, 60.0]]},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    constraints = json.dumps({"benchmark_id": "b1", "max_vram_mb": 4096.0, "min_fps": 5.0})
    out = track_b_judge.evaluate_track_b(
        predictions_path=preds,
        truth_path=truth,
        constraints_json=constraints,
    )
    buckets = out["error_buckets"]
    assert isinstance(buckets, dict)
    assert buckets.get("small_object_box", 0) == 1

    frontier = pareto_scorer.non_dominated_indices(
        [(float("nan"), 100.0, 10.0), (0.8, 50.0, 100.0)]
    )
    assert frontier == [1]


def test_def026_external_repo_veto_fails_closed_when_quality_metric_missing() -> None:
    """DEF-026 (P1): Configured quality constraints must fail closed when metric is None."""
    spec = ExternalRepoMountSpec(
        repo_id="q_gate_repo",
        track_id=TrackId.TRACK_A,
        display_name="Q Gate",
        local_path="workspace/mounted_repos/q_gate_repo",
        train_entrypoint=("python", "train.py"),
        metrics_mapping=ExternalMetricsMapping(),
        input_contract=ExternalInputContract(),
        resource_constraints=ExternalResourceConstraints(max_hallucination_rate=0.10),
        mutable_axes=(
            AxisSpec(
                axis_id="data_and_training",
                description="d",
                mutable_files=("train.py",),
            ),
        ),
    )
    metrics = ExternalTrainingMetrics(primary_score=0.95, hallucination_rate=None)
    adapter = ExternalRepoAdapter()
    vetoes = adapter._evaluate_resource_vetoes(spec, metrics)
    assert any("hallucination" in v for v in vetoes)


def test_api_config_explicit_workspace_root_isolates_registry_and_jobs(tmp_path: Path) -> None:
    """Explicit ApiConfig.workspace_root must isolate registry, ledger, and jobs from repo root."""
    ws = tmp_path / "isolated_ws"
    src_repo = tmp_path / "custom_repo"
    src_repo.mkdir()
    (src_repo / "train.py").write_text(
        "# EVOLVE-BLOCK-START\nLR = 1e-4\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    cfg = ApiConfig(
        repo_root=_REPO_ROOT,
        workspace_root=ws,
        api_token="",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        spec = ExternalRepoMountSpec(
            repo_id="isolated_demo",
            track_id=TrackId.TRACK_B,
            display_name="Isolated Demo",
            local_path=str(src_repo),
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(
                    axis_id="data_and_training",
                    description="d",
                    mutable_files=("train.py",),
                ),
            ),
        )
        reg = client.post(
            "/api/v1/external-repos/register",
            json={"spec": spec.model_dump(mode="json")},
        )
        assert reg.status_code == 200
        stats = client.get("/api/v1/knowledge/stats")
        assert stats.status_code == 200
        assert stats.json()["data"]["db_exists"] is False

    assert (ws / "external_repos_registry.json").is_file()
    assert (ws / "_api_state" / "api_jobs.sqlite").is_file()
    repo_registry = _REPO_ROOT / "workspace" / "external_repos_registry.json"
    if repo_registry.is_file():
        assert "isolated_demo" not in repo_registry.read_text(encoding="utf-8")


def test_harness_registry_concurrent_init_or_open_has_no_git_lock_500(tmp_path: Path) -> None:
    """Concurrent GET /api/v1/meta/harness requests must never collide on .git/config.lock."""
    from concurrent.futures import ThreadPoolExecutor

    ws = tmp_path / "concurrent_harness_ws"
    cfg = ApiConfig(
        repo_root=_REPO_ROOT,
        workspace_root=ws,
        api_token="",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        def _fetch_harness(_idx: int) -> int:
            resp = client.get("/api/v1/meta/harness/track_b?ref=active")
            return int(resp.status_code)

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(_fetch_harness, range(12)))
    assert all(code == 200 for code in statuses), f"Unexpected statuses: {statuses}"


def test_live_gpu_runtime_override_auto_promotes_min_trials_and_serves_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RSI_RUNTIME_PROFILE=live_gpu auto-promotes min_trials to >=5 without 422 crash."""
    raw_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    eff = apply_runtime_overrides(raw_cfg, env_vars={"RSI_RUNTIME_PROFILE": "live_gpu"})
    assert eff.runtime_profile == "live_gpu"
    assert eff.min_trials >= 5

    monkeypatch.setenv("RSI_RUNTIME_PROFILE", "live_gpu")
    app = create_app(
        ApiConfig(repo_root=_REPO_ROOT, workspace_root=tmp_path / "ws_gpu", api_token="")
    )
    with TestClient(app) as client:
        health_resp = client.get("/api/v1/health")
        cfg_resp = client.get("/api/v1/config")
    assert health_resp.status_code == 200
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["data"]["runtime_profile"] == "live_gpu"
    assert cfg_resp.json()["data"]["min_trials"] >= 5


def test_anchor_frontier_isolates_unmerged_ab_arms_and_ledger_filters_ab_arm(
    tmp_path: Path,
) -> None:
    """get_anchor_frontier_score ignores unmerged A/B arms and /experiments filters ab_arm."""
    ws = tmp_path / "ws_ab"
    ledger = SqliteLedger(ws / "ledger.sqlite")

    def _mk_rep(
        score: float,
        commit: str,
        *,
        ab_arm: str = "none",
        meta_rev: int | None = None,
    ) -> EvalReport:
        return EvalReport(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            island_id="island-0",
            primary_score=score,
            effective_fps=100.0,
            peak_vram_mb=100.0,
            vram_scope="cpu_mock_zero",
            valid=True,
            applied_constraints_sha256="a" * 64,
            repro=ReproQuadruple(
                code_commit_hash=commit,
                harness_commit_hash="b" * 40,
                eval_manifest_sha256="d" * 64,
                config_sha256="c" * 64,
            ),
            ab_arm=ab_arm,  # type: ignore[arg-type]
            meta_revision_id=meta_rev,
        )

    ledger.record_experiment(_mk_rep(0.60, "1" * 40, ab_arm="none"), axis_id="local_prompt_harness")
    ledger.record_experiment(
        _mk_rep(0.95, "2" * 40, ab_arm="base", meta_rev=1),
        axis_id="local_prompt_harness",
    )
    ledger.record_experiment(
        _mk_rep(0.92, "3" * 40, ab_arm="cand", meta_rev=1),
        axis_id="local_prompt_harness",
    )

    # Pending revision 1 has not merged -> anchor must stay at main-track 0.60
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.60)

    # After ACCEPT_MERGE on revision 1, cand arm (0.92) counts, while base arm (0.95) still does not
    decision = MetaRevisionDecision(
        revision_id=1,
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        decision="ACCEPT_MERGE",
        k_base=0.01,
        k_cand=0.05,
        delta_k=0.04,
        r_valid=1.0,
        common_prefix_n=2,
        new_status="IDLE",
        new_active_harness_commit="b" * 40,
        best_frontier_commit="3" * 40,
        consecutive_rollbacks=0,
        cooldown_remaining=0,
    )
    ledger.commit_meta_decision(
        decision,
        FsmStateRecord(
            track_id=TrackId.TRACK_A,
            status="IDLE",
            active_harness_commit="b" * 40,
        ),
    )
    assert ledger.get_anchor_frontier_score(TrackId.TRACK_A, "ci_mock_a") == pytest.approx(0.92)

    app = create_app(ApiConfig(repo_root=_REPO_ROOT, workspace_root=ws, api_token=""))
    with TestClient(app) as client:
        resp = client.get("/api/v1/ledger/experiments?ab_arm=cand")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["ab_arm"] == "cand"


def test_scheduler_hydrates_incumbent_and_failure_slices_across_instances(tmp_path: Path) -> None:
    """Fresh OrchestratorScheduler instance must hydrate incumbent & error_buckets from ledger."""
    ws = tmp_path / "ws_hydrate"
    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml").model_copy(
        update={"workspace_root": str(ws)}
    )
    schedule = load_track_schedule_config(_REPO_ROOT / "configs" / "schedule_track_a.yaml")
    benches = load_extrapolation_bench_config(
        _REPO_ROOT / "configs" / "extrapolation_bench.yaml"
    )
    pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    ledger = SqliteLedger(ws / "ledger.sqlite")
    harness = HarnessRegistry(ws, _REPO_ROOT)
    ratchet = IslandRatchet(ws, _REPO_ROOT)

    def _build_scheduler() -> OrchestratorScheduler:
        router = ApiRouter(sys_cfg, pricing, ledger)
        planner = CloudPlanner(router, model="mock-reasoning")
        return OrchestratorScheduler(
            config=sys_cfg,
            schedule=schedule,
            benchmarks=benches,
            repo_root=_REPO_ROOT,
            ledger=ledger,
            ratchet=ratchet,
            patch_engine=PatchEngine(),
            sandbox_runner=SandboxRunner(sys_cfg),
            judge_adapter=JudgeAdapter(sys_cfg, repo_root=_REPO_ROOT),
            planner=planner,
            harness_registry=harness,
            mock=True,
        )

    sched1 = _build_scheduler()
    sched1.reconcile_on_startup(TrackId.TRACK_A, "ci_mock_a")
    report1 = sched1.run_cycle(TrackId.TRACK_A, "ci_mock_a")
    assert report1.experiment_id is not None

    sched2 = _build_scheduler()
    frontier_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    sched2._hydrate_incumbent_from_ledger(TrackId.TRACK_A, "ci_mock_a", frontier_sha)
    assert (TrackId.TRACK_A, "ci_mock_a") in sched2._incumbents
    assert (TrackId.TRACK_A, "ci_mock_a", "none") in sched2._last_reports


def test_redactor_masks_compound_url_keys_and_sets() -> None:
    """redact_url masks compound sensitive query params and redact_mapping masks set values."""
    url = (
        "https://api.example.com/v1/run?"
        + "openai_api_"
        + "key="
        + "OpaqueKey12345&"
        + "client_"
        + "secret="
        + "OpaqueSec67890&mode=fast"
    )
    cleaned_url = redact_url(url)
    assert "OpaqueKey12345" not in cleaned_url
    assert "OpaqueSec67890" not in cleaned_url
    assert "mode=fast" in cleaned_url

    mapped = redact_mapping(
        {
            "notes": {"pass" + "word=HiddenSetSecret999", "benign_value"},
        }
    )
    assert isinstance(mapped["notes"], set)
    assert all("HiddenSetSecret999" not in str(item) for item in mapped["notes"])


def test_create_app_supports_repeated_lifespan_reentry(tmp_path: Path) -> None:
    """Repeated TestClient(app) lifespan entry must re-initialize services & complete jobs."""
    import time

    app = create_app(
        ApiConfig(repo_root=_REPO_ROOT, workspace_root=tmp_path / "ws_lifespan", api_token="")
    )
    with TestClient(app) as client1:
        assert client1.get("/api/v1/health").status_code == 200

    with TestClient(app) as client2:
        created = client2.post(
            "/api/v1/tracks/track_a/baseline",
            json={"benchmark_id": "ci_mock_a", "mock": True},
        )
        assert created.status_code == 202
        job_id = created.json()["data"]["job_id"]
        deadline = time.monotonic() + 15.0
        status = "queued"
        while time.monotonic() < deadline:
            poll = client2.get(f"/api/v1/jobs/{job_id}")
            assert poll.status_code == 200
            status = poll.json()["data"]["status"]
            if status in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(0.05)
        assert status == "succeeded"


def test_external_repo_live_run_fails_fast_when_unmounted(tmp_path: Path) -> None:
    """POST /api/v1/external-repos/{repo_id}/run with mock=False fails fast on unmounted repo."""
    app = create_app(
        ApiConfig(repo_root=_REPO_ROOT, workspace_root=tmp_path / "ws_unmounted", api_token="")
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/external-repos/llamafactory_llm_vlm/run",
            json={
                "rounds": 1,
                "mock": False,
                "provider": "local_cli",
                "cli_agent": "agy",
                "confirm_live": True,
                "run_budget_usd": 1.0,
            },
        )
    assert resp.status_code == 400
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "EXTERNAL_REPO_INVALID_MOUNT"
