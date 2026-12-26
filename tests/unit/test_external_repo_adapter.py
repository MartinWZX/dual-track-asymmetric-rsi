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
    ExternalInputContract,
    ExternalMetricsMapping,
    ExternalOutputParserSpec,
    ExternalRepoMountSpec,
    ExternalTrainingMetrics,
    load_external_repos_config,
)
from src.contracts.schemas.hypothesis import FailureSliceSummary, FileEditProposal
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


def test_universal_repo_analyze_route_codify_and_lock(tmp_path: Path) -> None:
    """Verify Analyze -> Track A/B routing -> Codify & Lock -> overwrite guard lifecycle."""
    from src.outer.planner import CloudPlanner

    # 1. Synthetic LLM repo -> Track A (3 layers)
    llm_dir = tmp_path / "llm_demo"
    llm_dir.mkdir()
    (llm_dir / "LICENSE").write_text("Apache License\nVersion 2.0\n", encoding="utf-8")
    (llm_dir / "requirements.txt").write_text(
        "transformers>=4.51.0\npeft>=0.12\n", encoding="utf-8"
    )
    (llm_dir / "train_sft.py").write_text("print('train')\n", encoding="utf-8")
    secret_tok = "sk-proj-" + ("A1b2C3d4" * 3)
    (llm_dir / "README.md").write_text(
        f"# Demo Qwen3 SFT\nAPI_KEY={secret_tok}\n", encoding="utf-8"
    )

    # 2. Synthetic Vision OCR repo -> Track B (2 layers, no prompt layer)
    vis_dir = tmp_path / "ocr_demo"
    vis_dir.mkdir()
    (vis_dir / "LICENSE").write_text("Apache License\nVersion 2.0\n", encoding="utf-8")
    (vis_dir / "requirements.txt").write_text("paddlepaddle\npaddleocr\n", encoding="utf-8")
    (vis_dir / "tools").mkdir()
    (vis_dir / "tools" / "train.py").write_text("print('ocr')\n", encoding="utf-8")
    (vis_dir / "README.md").write_text("# Demo PP-OCRv6 training\n", encoding="utf-8")

    adapter = ExternalRepoAdapter()
    llm_info = adapter.inspect_repo_structure(str(llm_dir), tmp_path)
    assert llm_info.detected_license == "Apache-2.0"
    assert secret_tok not in llm_info.readme_excerpt
    assert "train_sft.py" in llm_info.training_candidates

    # Live-style CloudPlanner.analyze_external_repo self-repairs invalid Track B 3-layer output
    class _OnboardingRouter:
        def __init__(self) -> None:
            self.calls = 0

        def complete_json(
            self,
            *,
            model: str,
            system_prompt: str,
            user_prompt: str,
            max_output_tokens: int | None = None,
            call_kind: str = "planner",
            json_schema: object | None = None,
        ) -> dict[str, object]:
            _ = (model, system_prompt, user_prompt, max_output_tokens, json_schema)
            assert call_kind == "onboarding"
            self.calls += 1
            bad_axes = [
                {"axis_id": "local_prompt_harness", "mutable_files": ["p.md"]},
                {"axis_id": "data_and_training", "mutable_files": ["d.py"]},
            ]
            good_axes = [
                {"axis_id": "data_and_training", "mutable_files": ["rsi_recipes/d.py"]},
                {"axis_id": "model_arch_loss_optim", "mutable_files": ["rsi_recipes/o.py"]},
            ]
            return {
                "recommended_track": "track_b",
                "model_family": "ppocrv6",
                "detected_framework": "paddlepaddle",
                "license_spdx": "Apache-2.0",
                "analysis_rationale": "Vision OCR repository",
                "suggested_spec": {
                    "repo_id": "ocr_demo",
                    "track_id": "track_b",
                    "display_name": "OCR Demo",
                    "local_path": "/should/be/overridden",
                    "train_entrypoint": ["python", "tools/train.py"],
                    "mutable_axes": bad_axes if self.calls == 1 else good_axes,
                    "pipeline_status": "codified_locked",
                },
            }

        def get_run_spent_usd(self) -> float:
            return 0.0

    spy_router = _OnboardingRouter()
    planner = CloudPlanner(spy_router, model="local-cli/agy", max_schema_retries=1)
    vis_info = adapter.inspect_repo_structure(str(vis_dir), tmp_path)
    plan = planner.analyze_external_repo(inspection=vis_info, harness_files={}, mock=False)
    assert spy_router.calls == 2
    assert plan.recommended_track == TrackId.TRACK_B
    assert plan.suggested_spec.local_path == str(vis_dir)
    assert plan.suggested_spec.pipeline_status == "analyzed"
    assert plan.suggested_spec.codified_profile_sha256 is None

    # Full API lifecycle: analyze -> register -> codify & lock -> reject accidental overwrite
    with _make_api_client(tmp_path) as client:
        an_llm = client.post(
            "/api/v1/external-repos/analyze",
            headers=_auth_headers(),
            json={"local_path": str(llm_dir), "mock": True},
        )
        assert an_llm.status_code == 200
        llm_plan = an_llm.json()["data"]["plan"]
        assert llm_plan["recommended_track"] == "track_a"
        assert len(llm_plan["suggested_spec"]["mutable_axes"]) == 3

        an_vis = client.post(
            "/api/v1/external-repos/analyze",
            headers=_auth_headers(),
            json={"local_path": str(vis_dir), "mock": True},
        )
        assert an_vis.status_code == 200
        vis_plan = an_vis.json()["data"]["plan"]
        assert vis_plan["recommended_track"] == "track_b"
        assert len(vis_plan["suggested_spec"]["mutable_axes"]) == 2

        reg = client.post(
            "/api/v1/external-repos/register",
            headers=_auth_headers(),
            json={"spec": vis_plan["suggested_spec"]},
        )
        assert reg.status_code == 200

        codify = client.post(
            f"/api/v1/external-repos/{vis_plan['suggested_spec']['repo_id']}/codify",
            headers=_auth_headers(),
            json={"scaffold_missing_recipes": True},
        )
        assert codify.status_code == 200
        cdata = codify.json()["data"]
        assert cdata["pipeline_status"] == "codified_locked"
        assert len(cdata["codified_profile_sha256"]) == 64
        assert len(cdata["created_files"]) == 2
        for created in cdata["created_files"]:
            assert (vis_dir / created).is_file()

        # Re-analyze reports already_codified=True
        an_again = client.post(
            "/api/v1/external-repos/analyze",
            headers=_auth_headers(),
            json={"local_path": str(vis_dir), "mock": True},
        )
        assert an_again.json()["data"]["already_codified"] is True

        # Locked repo rejects overwrite unless unlock_codified=True
        blocked = client.post(
            "/api/v1/external-repos/register",
            headers=_auth_headers(),
            json={"spec": vis_plan["suggested_spec"]},
        )
        assert blocked.status_code == 403

        unlocked = client.post(
            "/api/v1/external-repos/register",
            headers=_auth_headers(),
            json={"spec": vis_plan["suggested_spec"], "unlock_codified": True},
        )
        assert unlocked.status_code == 200

        # Cleanup test-created registry entry from shared workspace
        client.post(
            f"/api/v1/external-repos/{vis_plan['suggested_spec']['repo_id']}/delete",
            headers=_auth_headers(),
        )


def test_universal_output_parsers_via_real_subprocess(tmp_path: Path) -> None:
    """Verify all 5 native output parsers (json, jsonl_last, csv_last_row, yaml, regex_log)."""
    adapter = ExternalRepoAdapter()
    ws = tmp_path / "ws"
    ws.mkdir()

    # 1. csv_last_row with glob path & whitespace-padded headers
    csv_repo = tmp_path / "csv_repo"
    csv_repo.mkdir()
    (csv_repo / "rsi_recipes").mkdir()
    (csv_repo / "rsi_recipes" / "cfg.yaml").write_text(
        "# EVOLVE-BLOCK-START\nepochs: 2\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    (csv_repo / "train_csv.py").write_text(
        "import argparse\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--run-dir', required=True)\n"
        "a = p.parse_args()\n"
        "out = Path(a.run_dir) / 'runs' / 'exp1' / 'results.csv'\n"
        "out.parent.mkdir(parents=True, exist_ok=True)\n"
        "out.write_text(\n"
        "    chr(10).join([\n"
        "        '  epoch, train/box_loss, val/box_loss, metrics/mAP50(B) ',\n"
        "        '1, 0.90, 0.95, 0.412',\n"
        "        '2, 0.55, 0.61, 0.784',\n"
        "        '',\n"
        "    ]),\n"
        "    encoding='utf-8',\n"
        ")\n",
        encoding="utf-8",
    )
    csv_spec = ExternalRepoMountSpec(
        repo_id="csv_demo",
        track_id=TrackId.TRACK_B,
        display_name="CSV Demo",
        local_path=str(csv_repo),
        train_entrypoint=(sys.executable, "train_csv.py", "--run-dir", "{run_dir}"),
        metrics_output_path="runs/**/results.csv",
        metrics_mapping=ExternalMetricsMapping(
            primary_score_key="metrics/mAP50(B)",
            train_loss_key="train/box_loss",
            val_loss_key="val/box_loss",
        ),
        output_parser=ExternalOutputParserSpec(format="csv_last_row", source="file"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", mutable_files=("rsi_recipes/cfg.yaml",)),
        ),
    )
    _, csv_metrics = adapter.run_training_entrypoint(
        csv_spec, csv_repo, tmp_path / "run_csv", mock=False, workspace_root=ws
    )
    assert csv_metrics.primary_score == pytest.approx(0.784)
    assert csv_metrics.train_loss == pytest.approx(0.55)
    assert csv_metrics.val_loss == pytest.approx(0.61)

    # 2. regex_log over train_log with scientific notation (last vs max)
    log_repo = tmp_path / "log_repo"
    log_repo.mkdir()
    (log_repo / "cfg.py").write_text("# EVOLVE-BLOCK-START\nLR = 0.01\n# EVOLVE-BLOCK-END\n")
    (log_repo / "train_log.py").write_text(
        "print('epoch 1 loss: 2.50e-01 cur metric, acc: 0.9100')\n"
        "print('epoch 2 loss: 1.25e-02 cur metric, acc: 0.8750')\n",
        encoding="utf-8",
    )
    regex_patterns = {
        "primary_score": r"acc:\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)",
        "train_loss": r"loss:\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)",
    }
    log_spec_last = ExternalRepoMountSpec(
        repo_id="log_demo",
        track_id=TrackId.TRACK_B,
        display_name="Log Demo",
        local_path=str(log_repo),
        train_entrypoint=(sys.executable, "train_log.py"),
        output_parser=ExternalOutputParserSpec(
            format="regex_log",
            source="train_log",
            regex_patterns=regex_patterns,
            aggregation="last",
        ),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    _, log_last = adapter.run_training_entrypoint(
        log_spec_last, log_repo, tmp_path / "run_log_last", mock=False, workspace_root=ws
    )
    assert log_last.primary_score == pytest.approx(0.875)
    assert log_last.train_loss == pytest.approx(0.0125)

    log_spec_max = log_spec_last.model_copy(
        update={
            "output_parser": log_spec_last.output_parser.model_copy(update={"aggregation": "max"})
        }
    )
    _, log_max = adapter.run_training_entrypoint(
        log_spec_max, log_repo, tmp_path / "run_log_max", mock=False, workspace_root=ws
    )
    assert log_max.primary_score == pytest.approx(0.91)

    # 3. jsonl_last with interleaved non-JSON lines
    jsonl_repo = tmp_path / "jsonl_repo"
    jsonl_repo.mkdir()
    (jsonl_repo / "cfg.py").write_text("# EVOLVE-BLOCK-START\nLR = 0.01\n# EVOLVE-BLOCK-END\n")
    (jsonl_repo / "train_jsonl.py").write_text(
        "import argparse\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser(); p.add_argument('--out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.out).write_text(\n"
        "    chr(10).join([\n"
        "        'training started',\n"
        "        '{\"step\": 1, \"loss\": 0.9, \"eval_score\": 0.5}',\n"
        "        '{\"step\": 2, \"loss\": 0.4, \"eval_score\": 0.82}',\n"
        "        '{\"step\": 3, \"loss\": 0.25}',\n"
        "    ]),\n"
        "    encoding='utf-8',\n"
        ")\n",
        encoding="utf-8",
    )
    jsonl_spec = ExternalRepoMountSpec(
        repo_id="jsonl_demo",
        track_id=TrackId.TRACK_A,
        display_name="JSONL Demo",
        local_path=str(jsonl_repo),
        train_entrypoint=(sys.executable, "train_jsonl.py", "--out", "{metrics_path}"),
        metrics_output_path="trainer_log.jsonl",
        metrics_mapping=ExternalMetricsMapping(
            primary_score_key="eval_score", train_loss_key="loss"
        ),
        output_parser=ExternalOutputParserSpec(format="jsonl_last", source="file"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    _, jsonl_metrics = adapter.run_training_entrypoint(
        jsonl_spec, jsonl_repo, tmp_path / "run_jsonl", mock=False, workspace_root=ws
    )
    assert jsonl_metrics.primary_score == pytest.approx(0.82)
    assert jsonl_metrics.train_loss == pytest.approx(0.25)

    # 4. yaml output file
    yaml_repo = tmp_path / "yaml_repo"
    yaml_repo.mkdir()
    (yaml_repo / "cfg.py").write_text("# EVOLVE-BLOCK-START\nLR = 0.01\n# EVOLVE-BLOCK-END\n")
    (yaml_repo / "train_yaml.py").write_text(
        "import argparse\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser(); p.add_argument('--out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.out).write_text(\n"
        "    chr(10).join(['primary_score: 0.93', 'train_loss: 0.12', 'val_loss: 0.18']),\n"
        "    encoding='utf-8',\n"
        ")\n",
        encoding="utf-8",
    )
    yaml_spec = ExternalRepoMountSpec(
        repo_id="yaml_demo",
        track_id=TrackId.TRACK_B,
        display_name="YAML Demo",
        local_path=str(yaml_repo),
        train_entrypoint=(sys.executable, "train_yaml.py", "--out", "{metrics_path}"),
        metrics_output_path="metrics.yaml",
        output_parser=ExternalOutputParserSpec(format="yaml", source="file"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    _, yaml_metrics = adapter.run_training_entrypoint(
        yaml_spec, yaml_repo, tmp_path / "run_yaml", mock=False, workspace_root=ws
    )
    assert yaml_metrics.primary_score == pytest.approx(0.93)
    assert yaml_metrics.val_loss == pytest.approx(0.18)

    # 5. json with dot-path nested key
    nested_repo = tmp_path / "nested_repo"
    nested_repo.mkdir()
    (nested_repo / "cfg.py").write_text("# EVOLVE-BLOCK-START\nLR = 0.01\n# EVOLVE-BLOCK-END\n")
    (nested_repo / "train_nested.py").write_text(
        "import argparse, json\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser(); p.add_argument('--out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.out).write_text(\n"
        "    json.dumps({'metrics': {'top1': 0.96, 'loss': 0.08}}), encoding='utf-8'\n"
        ")\n",
        encoding="utf-8",
    )
    nested_spec = ExternalRepoMountSpec(
        repo_id="nested_demo",
        track_id=TrackId.TRACK_A,
        display_name="Nested JSON Demo",
        local_path=str(nested_repo),
        train_entrypoint=(sys.executable, "train_nested.py", "--out", "{metrics_path}"),
        metrics_mapping=ExternalMetricsMapping(
            primary_score_key="metrics.top1",
            train_loss_key="metrics.loss",
        ),
        output_parser=ExternalOutputParserSpec(format="json", source="file"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    _, nested_metrics = adapter.run_training_entrypoint(
        nested_spec, nested_repo, tmp_path / "run_nested", mock=False, workspace_root=ws
    )
    assert nested_metrics.primary_score == pytest.approx(0.96)
    assert nested_metrics.train_loss == pytest.approx(0.08)


def test_universal_input_contract_and_yaml_json_evolve_editing(tmp_path: Path) -> None:
    """Verify working_subdir, placeholders, env_overrides, YAML/JSON splicing & self-repair."""
    from src.outer.planner import CloudPlanner

    repo_dir = tmp_path / "sub_repo"
    sub_dir = repo_dir / "trainer"
    sub_dir.mkdir(parents=True)
    (repo_dir / "configs").mkdir()
    (repo_dir / "configs" / "train.yaml").write_text(
        "name: demo\n# EVOLVE-BLOCK-START\n"
        "learning_rate: 0.001\nbatch_size: 4\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
        newline="\n",
    )
    (sub_dir / "run.py").write_text(
        "import argparse, json, os\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--data', required=True)\n"
        "p.add_argument('--cfg', required=True)\n"
        "p.add_argument('--tag', required=True)\n"
        "p.add_argument('--out', required=True)\n"
        "a = p.parse_args()\n"
        "assert Path.cwd().name == 'trainer'\n"
        "assert Path(a.cfg).is_file()\n"
        "assert a.tag == 'tiny-v1'\n"
        "assert os.environ.get('OMP_NUM_THREADS') == '2'\n"
        "assert os.environ.get('TOKENIZERS_PARALLELISM') == 'false'\n"
        "Path(a.out).write_text(\n"
        "    json.dumps({'primary_score': 0.88, 'train_loss': 0.12}), encoding='utf-8'\n"
        ")\n",
        encoding="utf-8",
    )
    ws = tmp_path / "ws"
    ws.mkdir()
    dataset_dir = tmp_path / "tiny_ds"
    dataset_dir.mkdir()
    spec = ExternalRepoMountSpec(
        repo_id="input_contract_demo",
        track_id=TrackId.TRACK_B,
        display_name="Input Contract Demo",
        local_path=str(repo_dir),
        input_contract=ExternalInputContract(
            dataset_dir="tiny_ds",
            config_path="configs/train.yaml",
            working_subdir="trainer",
            extra_placeholders={"run_tag": "tiny-v1"},
            env_overrides={"OMP_NUM_THREADS": "2", "TOKENIZERS_PARALLELISM": "false"},
        ),
        train_entrypoint=(
            sys.executable,
            "run.py",
            "--data",
            "{dataset_dir}",
            "--cfg",
            "{config_path}",
            "--tag",
            "{run_tag}",
            "--out",
            "{metrics_path}",
        ),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", mutable_files=("configs/train.yaml",)),
        ),
    )
    adapter = ExternalRepoAdapter()
    base_sha = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    wt = adapter.prepare_generation_worktree(spec, ws, 1, base_sha)
    _, metrics = adapter.run_training_entrypoint(
        spec, wt, tmp_path / "run_ic", mock=False, workspace_root=ws, repo_root=tmp_path
    )
    assert metrics.primary_score == pytest.approx(0.88)

    # YAML EVOLVE-BLOCK splicing preserves content outside markers
    adapter.apply_file_edit(
        wt,
        FileEditProposal(
            target_file="configs/train.yaml",
            evolve_block_content="learning_rate: 0.002\nbatch_size: 8",
            rationale="Update YAML block",
        ),
        ("configs/train.yaml",),
    )
    updated_yaml = (wt / "configs" / "train.yaml").read_text(encoding="utf-8")
    assert updated_yaml.startswith("name: demo\n")
    assert "learning_rate: 0.002" in updated_yaml
    assert "batch_size: 8" in updated_yaml

    # CloudPlanner rejects broken YAML / JSON and succeeds after bounded self-repair
    class _SyntaxRepairRouter:
        def __init__(self, target: str, bad_body: str, good_body: str) -> None:
            self._target = target
            self._bad = bad_body
            self._good = good_body
            self.calls = 0

        def complete_json(
            self,
            *,
            model: str,
            system_prompt: str,
            user_prompt: str,
            max_output_tokens: int | None = None,
            call_kind: str = "planner",
            json_schema: object | None = None,
        ) -> dict[str, object]:
            _ = (model, system_prompt, user_prompt, max_output_tokens, call_kind, json_schema)
            self.calls += 1
            return {
                "hypothesis_id": f"hyp-{self.calls}",
                "track_id": "track_b",
                "benchmark_id": "b1",
                "axis_id": "data_and_training",
                "parent_commit": "a" * 40,
                "summary": "Tune config",
                "expected_primary_delta": 0.02,
                "edit": {
                    "target_file": self._target,
                    "evolve_block_content": self._bad if self.calls == 1 else self._good,
                    "rationale": "Adjust learning rate",
                },
                "cited_triplet_ids": [],
            }

        def get_run_spent_usd(self) -> float:
            return 0.0

    yaml_router = _SyntaxRepairRouter(
        "configs/train.yaml",
        "learning_rate: [unclosed",
        "learning_rate: 0.003\nbatch_size: 4",
    )
    yaml_hyp = CloudPlanner(yaml_router, model="local-cli/agy", max_schema_retries=1).propose_edit(
        track_id=TrackId.TRACK_B,
        benchmark_id="b1",
        axis_id="data_and_training",
        parent_commit="a" * 40,
        allowed_files=("configs/train.yaml",),
        file_contents={"configs/train.yaml": updated_yaml},
        slice_summary=FailureSliceSummary(
            track_id=TrackId.TRACK_B,
            benchmark_id="b1",
            total_samples=10,
            error_buckets={"miss": 2},
            avg_primary_score=0.8,
        ),
        retrieved_triplets=(),
        harness_files={},
    )
    assert yaml_router.calls == 2
    assert "0.003" in yaml_hyp.edit.evolve_block_content

    json_router = _SyntaxRepairRouter(
        "configs/train.json",
        '{"learning_rate": ',
        '{"learning_rate": 0.003}',
    )
    json_hyp = CloudPlanner(json_router, model="local-cli/agy", max_schema_retries=1).propose_edit(
        track_id=TrackId.TRACK_B,
        benchmark_id="b1",
        axis_id="data_and_training",
        parent_commit="a" * 40,
        allowed_files=("configs/train.json",),
        file_contents={"configs/train.json": '{"learning_rate": 0.001}'},
        slice_summary=FailureSliceSummary(
            track_id=TrackId.TRACK_B,
            benchmark_id="b1",
            total_samples=10,
            error_buckets={"miss": 2},
            avg_primary_score=0.8,
        ),
        retrieved_triplets=(),
        harness_files={},
    )
    assert json_router.calls == 2
    assert "0.003" in json_hyp.edit.evolve_block_content


def test_universal_framework_schema_guards_and_onboarding(tmp_path: Path) -> None:
    """Reject unsafe parser/input contracts and onboard heterogeneous native frameworks."""
    # Missing primary_score_key in regex_log
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="bad_regex_missing",
            track_id=TrackId.TRACK_B,
            display_name="Bad Regex",
            local_path=str(tmp_path),
            train_entrypoint=("python", "train.py"),
            output_parser=ExternalOutputParserSpec(
                format="regex_log",
                source="train_log",
                regex_patterns={"train_loss": r"loss:\s*([0-9.]+)"},
            ),
            mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
        )

    # Zero-capture-group regex & nested-quantifier ReDoS regex
    with pytest.raises(ValidationError):
        ExternalOutputParserSpec(
            format="regex_log",
            regex_patterns={"primary_score": r"acc:\s*[0-9.]+"},
        )
    with pytest.raises(ValidationError):
        ExternalOutputParserSpec(
            format="regex_log",
            regex_patterns={"primary_score": r"(a+)+([0-9.]+)"},
        )

    # Disallowed env override & eval_readonly in dataset_dir
    with pytest.raises(ValidationError):
        ExternalInputContract(env_overrides={"LD_PRELOAD": "/tmp/evil.so"})
    with pytest.raises(ValidationError):
        ExternalInputContract(dataset_dir="eval_readonly/datasets/leak")

    # Inspection extracts cli_entry_points, entry_script_excerpts, config_excerpts safely
    secret_tok = "sk-" + "insp" + "9999" + "0000111122223333"
    yolo_repo = tmp_path / "det_cli_repo"
    (yolo_repo / "cfg").mkdir(parents=True)
    (yolo_repo / "pyproject.toml").write_text(
        '[project]\nname = "det-cli-demo"\n[project.scripts]\nyolo = "demo.cli:main"\n',
        encoding="utf-8",
    )
    (yolo_repo / "train.py").write_text(
        f"# key={secret_tok}\nprint('ground_truth')\n",
        encoding="utf-8",
    )
    (yolo_repo / "cfg" / "default.yaml").write_text(
        "epochs: 10\n# data:image/png;base64,AAAA\n",
        encoding="utf-8",
    )

    ocr_repo = tmp_path / "ppocr_native"
    (ocr_repo / "tools").mkdir(parents=True)
    (ocr_repo / "configs").mkdir()
    (ocr_repo / "tools" / "train.py").write_text("print('ocr')\n", encoding="utf-8")
    (ocr_repo / "configs" / "rec.yml").write_text("Global:\n  epoch_num: 5\n", encoding="utf-8")
    (ocr_repo / "README.md").write_text("# PaddleOCR v6\n", encoding="utf-8")

    lf_repo = tmp_path / "qwen_lf_native"
    (lf_repo / "configs").mkdir(parents=True)
    (lf_repo / "pyproject.toml").write_text(
        '[project]\nname = "qwen-sft-demo"\n[project.scripts]\n'
        'llamafactory-cli = "lf.cli:main"\n',
        encoding="utf-8",
    )
    (lf_repo / "configs" / "sft.yaml").write_text("model_name_or_path: qwen3\n", encoding="utf-8")

    adapter = ExternalRepoAdapter()
    det_info = adapter.inspect_repo_structure(str(yolo_repo), tmp_path)
    assert "yolo" in det_info.cli_entry_points
    assert "train.py" in det_info.entry_script_excerpts
    assert secret_tok not in det_info.entry_script_excerpts["train.py"]
    assert "ground_truth" not in det_info.entry_script_excerpts["train.py"]
    assert "cfg/default.yaml" in det_info.config_excerpts

    with _make_api_client(tmp_path) as client:
        for repo_path, exp_track, exp_fmt in (
            (yolo_repo, "track_b", "csv_last_row"),
            (ocr_repo, "track_b", "regex_log"),
            (lf_repo, "track_a", "jsonl_last"),
        ):
            res = client.post(
                "/api/v1/external-repos/analyze",
                headers=_auth_headers(),
                json={"local_path": str(repo_path), "mock": True},
            )
            assert res.status_code == 200
            plan = res.json()["data"]["plan"]
            assert plan["recommended_track"] == exp_track
            spec_dict = plan["suggested_spec"]
            assert spec_dict["output_parser"]["format"] == exp_fmt

            reg = client.post(
                "/api/v1/external-repos/register",
                headers=_auth_headers(),
                json={"spec": spec_dict},
            )
            assert reg.status_code == 200
            cod = client.post(
                f"/api/v1/external-repos/{spec_dict['repo_id']}/codify",
                headers=_auth_headers(),
                json={"scaffold_missing_recipes": True},
            )
            assert cod.status_code == 200
            assert cod.json()["data"]["pipeline_status"] == "codified_locked"
            assert len(cod.json()["data"]["codified_profile_sha256"]) == 64

            client.post(
                f"/api/v1/external-repos/{spec_dict['repo_id']}/delete",
                headers=_auth_headers(),
            )
