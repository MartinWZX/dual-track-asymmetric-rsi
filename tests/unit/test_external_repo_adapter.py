"""Tests for External GitHub Training Repo Adapter, Part 1 frozen guard, and 3/2-layer tracks."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from typer.testing import CliRunner

from src.api.app import create_app
from src.api.config import ApiConfig
from src.cli import app as cli_app
from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import (
    AxisSpec,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
)
from src.contracts.schemas.external_repo import (
    ExternalMetricsMapping,
    ExternalRepoMountSpec,
    ExternalTrainingMetrics,
    load_external_repos_config,
)
from src.contracts.schemas.hypothesis import FileEditProposal
from src.contracts.schemas.meta_review import HarnessRevisionProposal
from src.orchestrator.island_ratchet import IslandRatchet
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.runtime.external_repo_adapter import ExternalRepoAdapter
from src.runtime.ledger import SqliteLedger
from tracks.track_a_llm.data_flywheel import FlywheelRecipe, compute_flywheel_gain
from tracks.track_a_llm.loss_and_optim import (
    LlmLossAndOptimConfig,
    compute_llm_lr_scale,
    compute_llm_optim_alignment,
    compute_llm_training_loss,
)
from tracks.track_a_llm.train_lora import LoraTrainRecipe, run_lora_training_loop
from tracks.track_b_vision.data_augment import AugmentRecipe, compute_augment_gain
from tracks.track_b_vision.loss_and_optim import LossAndOptimConfig, compute_optim_alignment
from tracks.track_b_vision.model_blocks import VisionBlockConfig
from tracks.track_b_vision.train_vision import TrainRecipe, run_vision_training_loop

_REPO_ROOT = Path(__file__).resolve().parents[2]
_AUTH_TOKEN = "local-" + "unit-test-" + "tok"


def _make_api_client(tmp_path: Path) -> TestClient:
    cfg = ApiConfig(
        repo_root=_REPO_ROOT,
        host="127.0.0.1",
        port=8000,
        api_token=_AUTH_TOKEN,
        enable_docs=False,
        jobs_db_path=tmp_path / "api_jobs.sqlite",
    )
    return TestClient(create_app(cfg))


def _auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_AUTH_TOKEN}"}


def test_external_repos_yaml_and_codex_preset() -> None:
    """Verify Qwen/DETR/SAM templates and codex CLI preset with $0 subscription pricing."""
    repos_cfg = load_external_repos_config(_REPO_ROOT / "configs" / "external_repos.yaml")
    assert {"qwen_official_finetune", "detr_official_vision", "sam_official_vision"} <= set(
        repos_cfg.repos.keys()
    )
    qwen = repos_cfg.repos["qwen_official_finetune"]
    assert qwen.track_id == TrackId.TRACK_A
    assert len(qwen.mutable_axes) == 3

    for vision_id in ("detr_official_vision", "sam_official_vision"):
        vspec = repos_cfg.repos[vision_id]
        assert vspec.track_id == TrackId.TRACK_B
        assert len(vspec.mutable_axes) == 2
        for ax in vspec.mutable_axes:
            assert "prompt" not in ax.axis_id.lower()
            assert "harness" not in ax.axis_id.lower()

    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    assert sys_cfg.outer_coordinator_frozen is True
    assert "codex" in sys_cfg.local_cli_agents
    assert "claude" in sys_cfg.local_cli_agents
    assert "agy" in sys_cfg.local_cli_agents

    pricing = load_pricing_config(_REPO_ROOT / "configs" / "pricing.yaml")
    codex_price = pricing.get_model_pricing("local-cli/codex")
    assert codex_price.billing_mode == "subscription_local_cli"
    assert codex_price.input_usd_per_1m_tokens == 0.0
    assert codex_price.output_usd_per_1m_tokens == 0.0


def test_external_repo_spec_rejects_vision_prompt_and_unsafe_paths() -> None:
    """Enforce Track B no-prompt invariant, <=2 layers, https URL, and eval_readonly block."""
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_vision_prompt",
            track_id=TrackId.TRACK_B,
            display_name="Bad Vision",
            local_path="workspace/mounted_repos/bad",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(axis_id="local_prompt", mutable_files=("prompt.md",)),
                AxisSpec(axis_id="data_and_training", mutable_files=("train.py",)),
            ),
        )

    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_vision_3layers",
            track_id=TrackId.TRACK_B,
            display_name="Too Many Layers",
            local_path="workspace/mounted_repos/bad3",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(
                AxisSpec(axis_id="data_one", mutable_files=("a.py",)),
                AxisSpec(axis_id="arch_two", mutable_files=("b.py",)),
                AxisSpec(axis_id="extra_three", mutable_files=("c.py",)),
            ),
        )

    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_eval_path",
            track_id=TrackId.TRACK_A,
            display_name="Bad Eval",
            local_path="eval_readonly/datasets",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("train.py",)),),
        )

    with pytest.raises(ValidationError):
        bad_url = "http://" + "u" + ":" + "p" + "@example.com/org/repo?t=1"
        ExternalRepoMountSpec(
            repo_id="bad_url",
            track_id=TrackId.TRACK_A,
            display_name="Bad URL",
            github_url=bad_url,
            local_path="workspace/mounted_repos/bad_url",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("train.py",)),),
        )


def test_asymmetric_track_recipes_pure_training_coverage() -> None:
    """Verify Track A 3-layer & Track B 2-layer pure-training formulas."""
    sched_a = load_track_schedule_config(_REPO_ROOT / "configs" / "schedule_track_a.yaml")
    sched_b = load_track_schedule_config(_REPO_ROOT / "configs" / "schedule_track_b.yaml")
    assert [a.axis_id for a in sched_a.axes] == [
        "local_prompt_harness",
        "data_and_training",
        "model_arch_loss_optim",
    ]
    assert [a.axis_id for a in sched_b.axes] == [
        "data_and_training",
        "model_arch_loss_optim",
    ]

    llm_loss_cfg = LlmLossAndOptimConfig()
    assert compute_llm_training_loss(1.0, 0.5, 0.4, llm_loss_cfg) > 0.0
    assert 0.0 < compute_llm_lr_scale(5, 100, llm_loss_cfg) <= 1.0
    assert 0.1 <= compute_llm_optim_alignment(llm_loss_cfg) <= 1.5
    assert compute_flywheel_gain(FlywheelRecipe(), {"negation_logic": 0.4}) > 0.0
    lora_state = run_lora_training_loop(
        [], {}, LoraTrainRecipe(training_mode="full_ft", learning_paradigm="grpo")
    )
    assert lora_state["adapter_scale"] > 0.0

    assert compute_augment_gain(AugmentRecipe(), {"small_object_box": 0.5}) > 0.0
    v_state = run_vision_training_loop(
        [], {}, TrainRecipe(training_mode="peft_lora", learning_paradigm="self_supervised")
    )
    assert v_state["box_scale"] > 0.0
    assert VisionBlockConfig().backbone_family == "detr_fpn"
    assert compute_optim_alignment(LossAndOptimConfig()) > 0.0


def test_part_1_frozen_lock_blocks_meta_evolver_and_api(tmp_path: Path) -> None:
    """Default outer_coordinator_frozen=True rejects MetaEvolver & /meta/{propose,evaluate}."""
    sys_cfg = load_system_config(_REPO_ROOT / "configs" / "system.yaml")
    ws = tmp_path / "ws"
    ws.mkdir()
    ledger = SqliteLedger(ws / "ledger.sqlite")
    registry = HarnessRegistry(ws, _REPO_ROOT)
    ratchet = IslandRatchet(ws, _REPO_ROOT)
    evolver = MetaEvolver(sys_cfg, ledger, registry, ratchet)
    proposal = HarnessRevisionProposal(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        file_updates={"harnesses/track_a_llm/system_prompt.md": "Attempt mutation.\n"},
        rationale="Should be blocked by Part 1 frozen lock",
    )
    with pytest.raises(ReadOnlyViolationError):
        evolver.propose_revision(TrackId.TRACK_A, "ci_mock_a", proposal)
    with pytest.raises(ReadOnlyViolationError):
        evolver.evaluate_pending_revision(TrackId.TRACK_A, "ci_mock_a")

    with _make_api_client(tmp_path) as client:
        state_resp = client.get("/api/v1/meta/state", headers=_auth_headers())
        assert state_resp.status_code == 200
        assert state_resp.json()["data"]["outer_coordinator_frozen"] is True

        prop_resp = client.post(
            "/api/v1/meta/propose",
            headers=_auth_headers(),
            json={
                "track_id": "track_a",
                "benchmark_id": "ci_mock_a",
                "file_updates": {"harnesses/track_a_llm/system_prompt.md": "blocked"},
                "rationale": "blocked",
            },
        )
        assert prop_resp.status_code == 403
        assert prop_resp.json()["error"]["code"] == "READ_ONLY_VIOLATION"

        eval_resp = client.post(
            "/api/v1/meta/evaluate",
            headers=_auth_headers(),
            json={"track_id": "track_a", "benchmark_id": "ci_mock_a"},
        )
        assert eval_resp.status_code == 403
        assert eval_resp.json()["error"]["code"] == "READ_ONLY_VIOLATION"


def test_external_repo_adapter_real_subprocess_promote_and_rollback(tmp_path: Path) -> None:
    """Mount a local repo, execute training script, promote better gen, rollback worse gen."""
    mounted_repo = tmp_path / "ext_vision_repo"
    (mounted_repo / "data").mkdir(parents=True)
    (mounted_repo / "data" / "augment.py").write_text(
        "# EVOLVE-BLOCK-START\nSCORE = 0.72\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
        newline="\n",
    )
    (mounted_repo / "train.py").write_text(
        "import argparse, json\n"
        "from pathlib import Path\n"
        "from data.augment import SCORE\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--metrics-out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.metrics_out).write_text(\n"
        "    json.dumps({'primary_score': SCORE, 'train_loss': 1.0 - SCORE, 'val_loss': 0.2}),\n"
        "    encoding='utf-8',\n"
        ")\n",
        encoding="utf-8",
        newline="\n",
    )
    spec = ExternalRepoMountSpec(
        repo_id="local_detr_test",
        track_id=TrackId.TRACK_B,
        display_name="Local DETR Test",
        model_family="detr",
        local_path=str(mounted_repo),
        train_entrypoint=(sys.executable, "train.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", mutable_files=("data/augment.py",)),
        ),
        enabled=True,
    )
    ws = tmp_path / "ws"
    ws.mkdir()
    adapter = ExternalRepoAdapter()
    mounted, valid, issues = adapter.validate_mount(spec, tmp_path)
    assert mounted is True and valid is True and issues == ()

    base_commit = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    base_wt = adapter.prepare_generation_worktree(spec, ws, 0, base_commit)
    _tel, base_metrics = adapter.run_training_entrypoint(spec, base_wt, ws / "run0", mock=False)
    assert base_metrics.primary_score == pytest.approx(0.72)

    # Generation 1: better score -> promoted & baseline ref advances
    wt1 = adapter.prepare_generation_worktree(spec, ws, 1, base_commit)
    c1 = adapter.apply_file_edit(
        wt1,
        FileEditProposal(
            target_file="data/augment.py",
            evolve_block_content="SCORE = 0.85\n",
            rationale="Improve small object augmentation",
        ),
        ("data/augment.py",),
    )
    _t1, m1 = adapter.run_training_entrypoint(spec, wt1, ws / "run1", mock=False)
    cmp1 = adapter.compare_and_ratchet(
        spec,
        ws,
        generation=1,
        axis_id="data_and_training",
        candidate_commit=c1,
        candidate_metrics=m1,
        baseline_metrics=base_metrics,
        valid=True,
    )
    assert cmp1.promoted is True and cmp1.rolled_back is False
    assert adapter.get_baseline_commit(spec, ws) == c1

    # Generation 2: worse score -> rolled back & baseline ref stays at c1
    wt2 = adapter.prepare_generation_worktree(spec, ws, 2, c1)
    c2 = adapter.apply_file_edit(
        wt2,
        FileEditProposal(
            target_file="data/augment.py",
            evolve_block_content="SCORE = 0.60\n",
            rationale="Regression candidate",
        ),
        ("data/augment.py",),
    )
    _t2, m2 = adapter.run_training_entrypoint(spec, wt2, ws / "run2", mock=False)
    cmp2 = adapter.compare_and_ratchet(
        spec,
        ws,
        generation=2,
        axis_id="data_and_training",
        candidate_commit=c2,
        candidate_metrics=m2,
        baseline_metrics=m1,
        valid=True,
    )
    assert cmp2.promoted is False and cmp2.rolled_back is True
    assert adapter.get_baseline_commit(spec, ws) == c1
    assert isinstance(ExternalTrainingMetrics(primary_score=0.5), ExternalTrainingMetrics)


def test_external_repos_api_and_cli_list(tmp_path: Path) -> None:
    """Verify /api/v1/external-repos endpoints work and removed rsi external CLI is rejected."""
    runner = CliRunner()
    res = runner.invoke(cli_app, ["external", "--action", "list", "--repo-root", str(_REPO_ROOT)])
    assert res.exit_code != 0

    with _make_api_client(tmp_path) as client:
        list_resp = client.get("/api/v1/external-repos", headers=_auth_headers())
        assert list_resp.status_code == 200
        repo_ids = [r["spec"]["repo_id"] for r in list_resp.json()["data"]["repos"]]
        assert "detr_official_vision" in repo_ids

        run_resp = client.post(
            "/api/v1/external-repos/detr_official_vision/run",
            headers=_auth_headers(),
            json={"rounds": 2, "mock": True},
        )
        assert run_resp.status_code == 202
        job_id = run_resp.json()["data"]["job_id"]

        final_status = ""
        for _ in range(50):
            jr = client.get(f"/api/v1/jobs/{job_id}", headers=_auth_headers())
            final_status = jr.json()["data"]["status"]
            if final_status in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(0.05)
        assert final_status == "succeeded"

        # Verify Part 1 Skill + CLI + Strict Schema metadata exposed by /api/v1/meta/harness
        harness_resp = client.get("/api/v1/meta/harness/track_b", headers=_auth_headers())
        assert harness_resp.status_code == 200
        hdata = harness_resp.json()["data"]
        assert hdata["output_schema_name"] == "EvolutionHypothesis"
        assert isinstance(hdata["output_json_schema"], dict)
        assert "properties" in hdata["output_json_schema"]
        assert any("skills/" in p for p in hdata["skills"])


def test_external_repo_aux_metrics_cache_env_log_tail_and_ignore_weights(tmp_path: Path) -> None:
    """Verify nested aux_metrics, cache env injection, train.log capture, and weight filtering."""
    repo_src = tmp_path / "ext_src"
    (repo_src / "data").mkdir(parents=True)
    (repo_src / "data" / "augment.py").write_text(
        "# EVOLVE-BLOCK-START\nVAL = 1\n# EVOLVE-BLOCK-END\n", encoding="utf-8"
    )
    (repo_src / "weights.pt").write_bytes(b"fake-weight")
    (repo_src / "train.py").write_text(
        "import argparse, json, os, pathlib, sys\n"
        "p = argparse.ArgumentParser(); p.add_argument('--metrics-out', required=True)\n"
        "a = p.parse_args()\n"
        "print('cache_dir=' + os.environ.get('TORCH_HOME', ''))\n"
        "if os.environ.get('FAIL_MODE') == '1':\n"
        "    print('boom detail', file=sys.stderr); raise SystemExit(2)\n"
        "payload = {'primary_score': 0.88, 'train_loss': 0.2, 'val_loss': 0.25, "
        "'aux_metrics': {'miou': 0.81, 'dice': 0.90}}\n"
        "pathlib.Path(a.metrics_out).write_text(json.dumps(payload), encoding='utf-8')\n",
        encoding="utf-8",
    )
    spec = ExternalRepoMountSpec(
        repo_id="aux_demo",
        track_id=TrackId.TRACK_B,
        display_name="Aux Demo",
        local_path=str(repo_src),
        train_entrypoint=(sys.executable, "train.py", "--metrics-out", "{metrics_path}"),
        metrics_mapping=ExternalMetricsMapping(
            primary_score_key="primary_score",
            aux_metric_keys=("miou", "dice", "aux_metrics.miou"),
        ),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("data/augment.py",)),),
        train_timeout_sec=30.0,
        shared_cache_subdirs={"TORCH_HOME": "torch_test"},
        constraints_hint="epochs in [1, 5]; batch in [2, 8]",
    )
    ws = tmp_path / "ws"
    adapter = ExternalRepoAdapter()
    base_sha = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    assert not (ws / "external_repos" / "aux_demo" / "mirror_repo" / "weights.pt").exists()

    wt = adapter.prepare_generation_worktree(spec, ws, 0, base_sha)
    run_dir = ws / "run0"
    _tel, metrics = adapter.run_training_entrypoint(
        spec, wt, run_dir, mock=False, workspace_root=ws
    )
    assert metrics.aux_metrics["miou"] == pytest.approx(0.81)
    assert metrics.aux_metrics["dice"] == pytest.approx(0.90)
    assert metrics.aux_metrics["aux_metrics.miou"] == pytest.approx(0.81)
    log_text = (run_dir / "train.log").read_text(encoding="utf-8")
    assert "cache_dir=" in log_text and "torch_test" in log_text

    # Failure captures redacted log tail
    fail_spec = spec.model_copy(
        update={
            "train_entrypoint": (
                sys.executable,
                "-c",
                "import sys; print('boom-trace'); raise SystemExit(3)",
            )
        }
    )
    with pytest.raises(RuntimeError, match="boom-trace"):
        adapter.run_training_entrypoint(fail_spec, wt, ws / "run_fail", mock=False)

    # Validation rejects unsafe cache env key and sensitive constraints_hint
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec.model_validate(
            {**spec.model_dump(), "shared_cache_subdirs": {"LD_PRELOAD": "evil"}}
        )
    with pytest.raises(ValidationError):
        bad_hint = "secret=" + "/" + "home" + "/alice/key.pem"
        ExternalRepoMountSpec.model_validate(
            {**spec.model_dump(), "constraints_hint": bad_hint}
        )
