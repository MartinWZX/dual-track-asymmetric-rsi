"""Tests for External GitHub Training Repo Adapter, Part 1 frozen guard, and 3/2-layer tracks."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
import yaml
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
    iso_repo = tmp_path / "_iso_api_repo"
    iso_ws = tmp_path / "_iso_api_ws"
    iso_ws.mkdir(parents=True, exist_ok=True)
    if not (iso_repo / "configs" / "system.yaml").is_file():
        for subdir in ("configs", "harnesses"):
            src_dir = _REPO_ROOT / subdir
            dst_dir = iso_repo / subdir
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
        sys_yaml = iso_repo / "configs" / "system.yaml"
        data = yaml.safe_load(sys_yaml.read_text(encoding="utf-8"))
        data["workspace_root"] = str(iso_ws)
        data["ledger_db_path"] = str(iso_ws / "ledger.sqlite")
        sys_yaml.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8", newline="\n")
    cfg = ApiConfig(
        repo_root=iso_repo,
        host="127.0.0.1",
        port=8000,
        api_token=_AUTH_TOKEN,
        enable_docs=False,
        jobs_db_path=iso_ws / "_api_state" / "api_jobs.sqlite",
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


def test_e2e_alignment_constraints_recovery_siglip_export_and_user_prompt(
    tmp_path: Path,
) -> None:
    """Verify resource vetoes, anomaly recovery, SigLIP routing, user_prompt, and export."""
    import json as _json

    from src.contracts.schemas.api import ExternalRepoRunRequest
    from src.contracts.schemas.common import TrackId
    from src.contracts.schemas.config import AxisSpec
    from src.contracts.schemas.external_repo import (
        ExternalMetricsMapping,
        ExternalRepoInspectionSummary,
        ExternalRepoMountSpec,
        ExternalResourceConstraints,
        ExternalTrainingMetrics,
        load_external_repos_config,
    )
    from src.contracts.schemas.hypothesis import FailureSliceSummary
    from src.outer.planner import CloudPlanner, build_heuristic_onboarding_plan
    from src.runtime.external_repo_adapter import (
        ExternalRepoAdapter,
        ExternalTrainingFailure,
        _map_metrics_dict,
    )

    # 1. Built-in permissive Track B templates include SigLIP, ViT, YOLOX (2 layers, no prompt)
    repos_cfg = load_external_repos_config(_REPO_ROOT / "configs" / "external_repos.yaml")
    for tid in ("siglip_official_vision", "vit_timm_vision", "yolox_apache_vision"):
        assert tid in repos_cfg.repos
        tpl = repos_cfg.repos[tid]
        assert tpl.track_id == TrackId.TRACK_B
        assert len(tpl.mutable_axes) == 2
        assert tpl.license_spdx == "Apache-2.0"

    # 2. SigLIP repo routes to Track B even when transformers is a dependency
    siglip_info = ExternalRepoInspectionSummary(
        repo_id_hint="my_siglip_repo",
        local_path="workspace/mounted_repos/my_siglip_repo",
        github_url="https://github.com/google-research/big_vision",
        top_level_entries=("train.py", "siglip_model.py"),
        dependency_hints=("transformers", "torch"),
        detected_license="Apache-2.0",
    )
    siglip_plan = build_heuristic_onboarding_plan(
        siglip_info,
        user_prompt="Keep VRAM under 12GB",
    )
    assert siglip_plan.recommended_track == TrackId.TRACK_B
    assert siglip_plan.model_family == "siglip"
    assert len(siglip_plan.suggested_spec.mutable_axes) == 2
    assert "12GB" in siglip_plan.suggested_spec.constraints_hint

    # 3. Specialized Track A & B metrics parsing
    parsed_a = _map_metrics_dict(
        {
            "primary_score": 0.88,
            "format_compliance": 0.96,
            "hallucination_rate": 0.04,
            "general_retention": 0.91,
        },
        ExternalMetricsMapping(
            format_compliance_key="format_compliance",
            hallucination_rate_key="hallucination_rate",
            general_retention_key="general_retention",
        ),
    )
    assert parsed_a.format_compliance_rate == pytest.approx(0.96)
    assert parsed_a.hallucination_rate == pytest.approx(0.04)
    assert parsed_a.general_retention_score == pytest.approx(0.91)

    parsed_b = _map_metrics_dict(
        {
            "primary_score": 0.77,
            "map_50": 0.81,
            "map_50_95": 0.56,
            "miou": 0.74,
            "dice": 0.85,
            "top1_accuracy": 0.89,
            "top5_accuracy": 0.97,
        },
        ExternalMetricsMapping(
            map50_key="map_50",
            map50_95_key="map_50_95",
            miou_key="miou",
            dice_key="dice",
            top1_acc_key="top1_accuracy",
            top5_acc_key="top5_accuracy",
        ),
    )
    assert parsed_b.map_50 == pytest.approx(0.81)
    assert parsed_b.map_50_95 == pytest.approx(0.56)
    assert parsed_b.miou == pytest.approx(0.74)
    assert parsed_b.dice == pytest.approx(0.85)
    assert parsed_b.top1_accuracy == pytest.approx(0.89)
    assert parsed_b.top5_accuracy == pytest.approx(0.97)

    # 4. user_prompt validation & CloudPlanner passthrough
    with pytest.raises(ValueError, match="eval_readonly"):
        ExternalRepoRunRequest(user_prompt="read eval_readonly/datasets/secret")
    captured_prompts: list[str] = []

    class _FakeRouter:
        def complete_json(
            self,
            *,
            model: str,
            system_prompt: str,
            user_prompt: str,
            max_output_tokens: int | None = None,
            call_kind: str = "planner",
            json_schema: object = None,
        ) -> dict[str, object]:
            assert model and system_prompt and call_kind
            captured_prompts.append(user_prompt)
            return {
                "hypothesis_id": "h-1",
                "track_id": "track_a",
                "benchmark_id": "ci_mock_a",
                "axis_id": "data_and_training",
                "parent_commit": "abc123",
                "summary": "Reduce LR",
                "expected_primary_delta": 0.01,
                "edit": {
                    "target_file": "recipes/train.py",
                    "evolve_block_content": "LR = 0.0001\n",
                    "rationale": "Stability",
                },
            }

        def get_run_spent_usd(self) -> float:
            return 0.0

    planner = CloudPlanner(_FakeRouter(), model="mock-coding")
    planner.propose_edit(
        track_id=TrackId.TRACK_A,
        benchmark_id="ci_mock_a",
        axis_id="data_and_training",
        parent_commit="abc123",
        allowed_files=("recipes/train.py",),
        file_contents={
            "recipes/train.py": "# EVOLVE-BLOCK-START\nLR = 0.001\n# EVOLVE-BLOCK-END\n"
        },
        slice_summary=FailureSliceSummary(
            track_id=TrackId.TRACK_A,
            benchmark_id="ci_mock_a",
            total_samples=10,
            error_buckets={"hallucination": 2},
            avg_primary_score=0.70,
            user_prompt="Minimize hallucination rate",
        ),
        retrieved_triplets=(),
        harness_files={},
    )
    assert "Minimize hallucination rate" in captured_prompts[0]
    assert _json.loads(captured_prompts[0])["user_guidance"] == "Minimize hallucination rate"

    # 5. Hard local VRAM/hallucination/time constraint gate rolls back higher-score candidate
    adapter = ExternalRepoAdapter()
    ws = tmp_path / "ws"
    repo_dir = tmp_path / "mounted_ext"
    (repo_dir / "recipes").mkdir(parents=True)
    (repo_dir / "recipes" / "train.py").write_text(
        "# EVOLVE-BLOCK-START\nLR = 0.001\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    spec = ExternalRepoMountSpec(
        repo_id="constrained_repo",
        track_id=TrackId.TRACK_A,
        display_name="Constrained Repo",
        local_path=str(repo_dir),
        train_entrypoint=("python", "train.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", mutable_files=("recipes/train.py",)),
        ),
        resource_constraints=ExternalResourceConstraints(
            max_vram_mb=8000.0,
            max_hallucination_rate=0.10,
            target_primary_score=0.85,
        ),
    )
    base_sha = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    base_m = ExternalTrainingMetrics(
        primary_score=0.70, peak_vram_mb=6000.0, hallucination_rate=0.08
    )
    vetoed_m = ExternalTrainingMetrics(
        primary_score=0.92, peak_vram_mb=12000.0, hallucination_rate=0.20
    )
    vetoed_cmp = adapter.compare_and_ratchet(
        spec,
        ws,
        generation=1,
        axis_id="data_and_training",
        candidate_commit=base_sha,
        candidate_metrics=vetoed_m,
        baseline_metrics=base_m,
        valid=True,
    )
    assert vetoed_cmp.promoted is False
    assert vetoed_cmp.rolled_back is True
    assert any("vram_exceeded" in r for r in vetoed_cmp.veto_reasons)
    assert any("hallucination_exceeded" in r for r in vetoed_cmp.veto_reasons)
    assert vetoed_cmp.target_reached is False

    # Passing candidate meeting target promotes & marks target_reached=True + recovered_from_error
    ok_m = ExternalTrainingMetrics(
        primary_score=0.88, peak_vram_mb=7200.0, hallucination_rate=0.05
    )
    ok_cmp = adapter.compare_and_ratchet(
        spec,
        ws,
        generation=2,
        axis_id="data_and_training",
        candidate_commit=base_sha,
        candidate_metrics=ok_m,
        baseline_metrics=base_m,
        valid=True,
        recovered_from_error=True,
    )
    assert ok_cmp.promoted is True
    assert ok_cmp.target_reached is True
    assert ok_cmp.recovered_from_error is True

    # 6. Anomaly recovery via ExternalTrainingFailure inside run_training_entrypoint
    (repo_dir / "train_oom.py").write_text(
        "import sys\nsys.stderr.write('RuntimeError: CUDA out of memory\\n')\nsys.exit(1)\n",
        encoding="utf-8",
    )
    oom_spec = spec.model_copy(
        update={"repo_id": "oom_repo", "train_entrypoint": ("python", "train_oom.py")}
    )
    oom_sha = adapter.init_or_mirror_repo(oom_spec, ws, tmp_path)
    oom_wt = adapter.prepare_generation_worktree(oom_spec, ws, 1, oom_sha)
    with pytest.raises(ExternalTrainingFailure) as exc_info:
        adapter.run_training_entrypoint(
            oom_spec,
            oom_wt,
            ws / "external_repos" / "oom_repo" / "runs" / "gen-1",
            mock=False,
        )
    assert exc_info.value.category == "oom"
    assert "gradient_checkpointing" in exc_info.value.recovery_hint

    # 7. Direct export (mock + live API endpoint)
    export_res = adapter.export_baseline_model(spec, ws, tmp_path, mock=True)
    assert export_res["export_dir"] == "exports/constrained_repo/exported_model"
    assert len(str(export_res["manifest_sha256"])) == 64
    exported_files = export_res["exported_files"]
    assert isinstance(exported_files, tuple)
    assert "recipes/recipes/train.py" in exported_files

    with _make_api_client(tmp_path) as client:
        reg = client.post(
            "/api/v1/external-repos/register",
            headers=_auth_headers(),
            json={"spec": spec.model_dump(mode="json")},
        )
        assert reg.status_code == 200
        exp = client.post(
            "/api/v1/external-repos/constrained_repo/export",
            headers=_auth_headers(),
            json={"export_format": "native", "mock": True},
        )
        assert exp.status_code == 200
        assert exp.json()["data"]["export_dir"] == "exports/constrained_repo/exported_model"


def test_external_repo_job_oom_recovery_and_early_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify live job loop recovers from gen-1 OOM, feeds logs to planner, and stops on target."""
    import threading
    import time

    from src.api.job_manager import ApiJobManager
    from src.api.job_store import ApiJobStore
    from src.contracts.schemas.api import ExternalRepoRunRequest
    from src.contracts.schemas.common import TrackId
    from src.contracts.schemas.config import AxisSpec
    from src.contracts.schemas.external_repo import (
        ExternalRepoMountSpec,
        ExternalResourceConstraints,
    )
    from src.contracts.schemas.hypothesis import EvolutionHypothesis, FileEditProposal

    (tmp_path / "configs").mkdir(parents=True, exist_ok=True)
    for cfg_name in ("system.yaml", "pricing.yaml"):
        src_cfg = _REPO_ROOT / "configs" / cfg_name
        (tmp_path / "configs" / cfg_name).write_bytes(src_cfg.read_bytes())
    (tmp_path / "harnesses" / "shared").mkdir(parents=True, exist_ok=True)
    (tmp_path / "harnesses" / "track_a_llm").mkdir(parents=True, exist_ok=True)
    (tmp_path / "harnesses" / "track_b_vision").mkdir(parents=True, exist_ok=True)
    for rel in (
        "harnesses/shared/constitution.md",
        "harnesses/shared/output_contract.md",
        "harnesses/track_a_llm/system_prompt.md",
        "harnesses/track_b_vision/system_prompt.md",
    ):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("# harness\n", encoding="utf-8")

    repo_dir = tmp_path / "recover_repo"
    (repo_dir / "recipes").mkdir(parents=True)
    (repo_dir / "recipes" / "cfg.py").write_text(
        "# EVOLVE-BLOCK-START\nBATCH_SIZE = 16\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    (repo_dir / "train.py").write_text(
        "import argparse, json, sys\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--metrics-out', required=True)\n"
        "args = p.parse_args()\n"
        "txt = Path('recipes/cfg.py').read_text(encoding='utf-8')\n"
        "if 'BATCH_SIZE = 64' in txt:\n"
        "    sys.stderr.write('RuntimeError: CUDA out of memory\\n')\n"
        "    sys.exit(1)\n"
        "score = 0.90 if 'BATCH_SIZE = 8' in txt else 0.70\n"
        "Path(args.metrics_out).write_text(json.dumps({\n"
        "    'primary_score': score, 'train_loss': 0.2, 'val_loss': 0.25,\n"
        "    'effective_fps': 50.0, 'peak_vram_mb': 4000.0, 'error_buckets': {}\n"
        "}), encoding='utf-8')\n",
        encoding="utf-8",
    )

    spec = ExternalRepoMountSpec(
        repo_id="recover_repo",
        track_id=TrackId.TRACK_A,
        display_name="Recover Repo",
        local_path=str(repo_dir),
        train_entrypoint=(sys.executable, "train.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", mutable_files=("recipes/cfg.py",)),
        ),
        resource_constraints=ExternalResourceConstraints(
            max_vram_mb=8000.0,
            target_primary_score=0.85,
        ),
    )

    seen_notes: list[str] = []
    seen_prompts: list[str] = []
    calls = 0

    def _fake_propose_edit(
        self: object,
        *,
        track_id: TrackId,
        benchmark_id: str,
        axis_id: str,
        parent_commit: str,
        allowed_files: tuple[str, ...],
        file_contents: dict[str, str],
        slice_summary: object,
        retrieved_triplets: object,
        harness_files: object,
    ) -> EvolutionHypothesis:
        nonlocal calls
        assert self is not None and file_contents and retrieved_triplets is not None
        assert harness_files is not None
        calls += 1
        seen_notes.append(str(getattr(slice_summary, "notes", "")))
        seen_prompts.append(str(getattr(slice_summary, "user_prompt", "")))
        batch_val = 64 if calls == 1 else 8
        return EvolutionHypothesis(
            hypothesis_id=f"h-{calls}",
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis_id,
            parent_commit=parent_commit,
            summary=f"Try batch={batch_val}",
            expected_primary_delta=0.05,
            edit=FileEditProposal(
                target_file=allowed_files[0],
                evolve_block_content=f"BATCH_SIZE = {batch_val}\n",
                rationale=f"Batch {batch_val}",
            ),
        )

    monkeypatch.setattr("src.outer.planner.CloudPlanner.propose_edit", _fake_propose_edit)

    store = ApiJobStore(tmp_path / "workspace" / "jobs.sqlite")
    mgr = ApiJobManager(repo_root=tmp_path, job_store=store, max_workers=1)
    try:
        req = ExternalRepoRunRequest(
            rounds=3,
            mock=False,
            provider="local_cli",
            cli_agent="agy",
            confirm_live=True,
            run_budget_usd=1.0,
            user_prompt="Keep memory safe and stop once target hit",
            stop_on_target=True,
        )
        job = store.create_job(
            kind="external_repo_run",
            track_id=spec.track_id,
            benchmark_id=spec.repo_id,
            lock_key=f"ext:{spec.repo_id}",
            request_payload=req.model_dump(mode="json"),
        )
        mgr._run_external_repo_evolution(job.job_id, spec, req, threading.Event())
        deadline = time.monotonic() + 2.0
        final = store.get_job(job.job_id)
        while final is not None and final.status not in ("succeeded", "failed") and (
            time.monotonic() < deadline
        ):
            time.sleep(0.05)
            final = store.get_job(job.job_id)
        assert final is not None
        assert final.status == "succeeded", final.error
        assert final.result_payload is not None
        gens = final.result_payload["generations"]
        assert isinstance(gens, list)
        assert len(gens) == 2
        assert final.result_payload["target_reached"] is True
        assert gens[0]["promoted"] is False
        assert gens[0]["rolled_back"] is True
        assert "oom" in gens[0]["reason"].lower()
        assert gens[1]["promoted"] is True
        assert gens[1]["recovered_from_error"] is True
        assert gens[1]["target_reached"] is True
        assert seen_prompts == [
            "Keep memory safe and stop once target hit",
            "Keep memory safe and stop once target hit",
        ]
        assert "last_failure=" in seen_notes[1]
        assert "oom" in seen_notes[1].lower()
        assert "gradient_checkpointing" in seen_notes[1]
    finally:
        mgr.shutdown()


def test_smoke_dry_run_oom_backoff_noise_guard_multiseed_and_hard_case_feedback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify smoke pre-flight, local OOM backoff, min_promotion_delta, multi-seed & feedback."""
    import json
    import sys
    import threading
    import time

    from src.api.job_manager import ApiJobManager
    from src.api.job_store import ApiJobStore
    from src.contracts.schemas.api import ExternalRepoRunRequest
    from src.contracts.schemas.config import AxisSpec
    from src.contracts.schemas.external_repo import (
        ExternalMetricsMapping,
        ExternalRepoInspectionSummary,
        ExternalRepoMountSpec,
        ExternalResourceConstraints,
        ExternalTrainingMetrics,
        load_external_repos_config,
    )
    from src.contracts.schemas.hypothesis import EvolutionHypothesis, FileEditProposal
    from src.outer.planner import build_heuristic_onboarding_plan
    from src.runtime.external_repo_adapter import (
        ExternalRepoAdapter,
        ExternalTrainingFailure,
        _map_metrics_dict,
    )

    # 1. New built-in permissive templates & Track A VLM vs Track B SAM3/MMDet routing
    repos_cfg = load_external_repos_config(_REPO_ROOT / "configs" / "external_repos.yaml")
    for tid in (
        "llamafactory_llm_vlm",
        "axolotl_trl_llm",
        "sam3_concept_vision",
        "mmdet_apache_vision",
        "unsloth_trl_llm",
    ):
        assert tid in repos_cfg.repos
        expected_lic = "SAM-License" if tid == "sam3_concept_vision" else "Apache-2.0"
        assert repos_cfg.repos[tid].license_spdx == expected_lic
    assert repos_cfg.repos["llamafactory_llm_vlm"].track_id == TrackId.TRACK_A
    assert repos_cfg.repos["llamafactory_llm_vlm"].smoke_entrypoint is not None
    assert repos_cfg.repos["axolotl_trl_llm"].train_timeout_sec == 43200.0
    assert repos_cfg.repos["sam3_concept_vision"].track_id == TrackId.TRACK_B
    assert len(repos_cfg.repos["sam3_concept_vision"].mutable_axes) == 2
    assert repos_cfg.repos["mmdet_apache_vision"].track_id == TrackId.TRACK_B

    vlm_plan = build_heuristic_onboarding_plan(
        ExternalRepoInspectionSummary(
            repo_id_hint="qwen2_5_vl_app",
            local_path="workspace/mounted_repos/qwen2_5_vl_app",
            github_url="https://github.com/QwenLM/Qwen2.5-VL",
            top_level_entries=("train.py", "vision_encoder.py"),
            dependency_hints=("torch", "torchvision", "opencv", "transformers"),
            detected_license="Apache-2.0",
        )
    )
    assert vlm_plan.recommended_track == TrackId.TRACK_A
    assert vlm_plan.model_family == "qwen_vl"
    assert len(vlm_plan.suggested_spec.mutable_axes) == 3
    assert vlm_plan.suggested_spec.metrics_mapping.grounding_acc_metric == (
        "visual_grounding_acc"
    )

    mmdet_plan = build_heuristic_onboarding_plan(
        ExternalRepoInspectionSummary(
            repo_id_hint="mmdet_custom",
            local_path="workspace/mounted_repos/mmdet_custom",
            github_url="https://github.com/open-mmlab/mmdetection",
            top_level_entries=("tools", "configs"),
            training_candidates=("tools/train.py",),
            config_candidates=("configs/faster_rcnn.py",),
            detected_license="Apache-2.0",
        )
    )
    assert mmdet_plan.recommended_track == TrackId.TRACK_B
    assert len(mmdet_plan.suggested_spec.mutable_axes) == 2

    sam3_plan = build_heuristic_onboarding_plan(
        ExternalRepoInspectionSummary(
            repo_id_hint="sam3_seg",
            local_path="workspace/mounted_repos/sam3_seg",
            github_url="https://github.com/facebookresearch/sam3",
            top_level_entries=("sam3", "train.py"),
            dependency_hints=("torch", "transformers"),
            detected_license="Apache-2.0",
        )
    )
    assert sam3_plan.recommended_track == TrackId.TRACK_B
    assert sam3_plan.suggested_spec.metrics_mapping.concept_presence_acc_metric == (
        "concept_presence_acc"
    )

    # 2. New multimodal / SAM 3 / SigLIP metrics extracted cleanly
    parsed_new = _map_metrics_dict(
        {
            "primary_score": 0.88,
            "aux_metrics": {
                "visual_grounding_acc": 0.81,
                "concept_presence_acc": 0.92,
                "retrieval_recall_at_k": 0.77,
            },
        },
        ExternalMetricsMapping(
            grounding_acc_metric="visual_grounding_acc",
            concept_presence_acc_metric="concept_presence_acc",
            retrieval_recall_at_k_metric="retrieval_recall_at_k",
        ),
    )
    assert parsed_new.visual_grounding_acc == pytest.approx(0.81)
    assert parsed_new.concept_presence_acc == pytest.approx(0.92)
    assert parsed_new.retrieval_recall_at_k == pytest.approx(0.77)

    # 3. Smoke failure blocks full training entrypoint
    smoke_repo = tmp_path / "smoke_repo"
    smoke_repo.mkdir(parents=True)
    (smoke_repo / "cfg.py").write_text(
        "# EVOLVE-BLOCK-START\nbatch_size = 8\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    train_marker = tmp_path / "train_was_called.txt"
    (smoke_repo / "smoke.py").write_text(
        "import sys; sys.stderr.write('smoke config error\\n'); sys.exit(2)\n",
        encoding="utf-8",
    )
    (smoke_repo / "train.py").write_text(
        f"from pathlib import Path; Path({str(train_marker)!r}).write_text('yes')\n",
        encoding="utf-8",
    )
    smoke_spec = ExternalRepoMountSpec(
        repo_id="smoke_fail_repo",
        track_id=TrackId.TRACK_B,
        display_name="Smoke Fail Repo",
        local_path=str(smoke_repo),
        smoke_entrypoint=(sys.executable, "smoke.py"),
        train_entrypoint=(sys.executable, "train.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    adapter = ExternalRepoAdapter(train_timeout_sec=15.0)
    ws = tmp_path / "ws"
    base_sha = adapter.init_or_mirror_repo(smoke_spec, ws, tmp_path)
    wt = adapter.prepare_generation_worktree(smoke_spec, ws, 1, base_sha)
    with pytest.raises(ExternalTrainingFailure) as exc_info:
        adapter.run_training_with_oom_backoff(
            smoke_spec,
            wt,
            ws / "external_repos" / "smoke_fail_repo" / "runs" / "gen-1",
            active_mutable_files=("cfg.py",),
            mock=False,
        )
    assert exc_info.value.category == "smoke_failed"
    assert not train_marker.exists()

    # 4. Local automatic CUDA OOM backoff halves batch_size & doubles grad_accum_steps
    oom_repo = tmp_path / "oom_backoff_repo"
    oom_repo.mkdir(parents=True)
    (oom_repo / "cfg.py").write_text(
        "# EVOLVE-BLOCK-START\n"
        "batch_size = 8\n"
        "grad_accum_steps = 2\n"
        "max_image_pixels = 589824\n"
        "# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    (oom_repo / "smoke_ok.py").write_text("print('smoke ok')\n", encoding="utf-8")
    (oom_repo / "train_oom.py").write_text(
        "import argparse, json, sys\n"
        "from pathlib import Path\n"
        "import cfg\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--metrics-out', required=True)\n"
        "p.add_argument('--seed', type=int, default=42)\n"
        "args = p.parse_args()\n"
        "if cfg.batch_size >= 8:\n"
        "    sys.stderr.write('RuntimeError: CUDA out of memory\\n')\n"
        "    sys.exit(1)\n"
        "bonus = 0.05 if args.seed == 42 else 0.07\n"
        "Path(args.metrics_out).write_text(json.dumps({\n"
        "    'primary_score': round(0.75 + bonus, 6),\n"
        "    'error_buckets': {'small_object_mask': 3, 'occlusion_boundary': 1},\n"
        "}))\n",
        encoding="utf-8",
    )
    backoff_spec = ExternalRepoMountSpec(
        repo_id="oom_backoff_repo",
        track_id=TrackId.TRACK_B,
        display_name="OOM Backoff Repo",
        local_path=str(oom_repo),
        smoke_entrypoint=(sys.executable, "smoke_ok.py"),
        train_entrypoint=(
            sys.executable,
            "train_oom.py",
            "--metrics-out",
            "{metrics_path}",
            "--seed",
            "{seed}",
        ),
        resource_constraints=ExternalResourceConstraints(
            min_promotion_delta=0.01,
            max_oom_retries=2,
            confirm_seeds=(42, 1337),
        ),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )

    # 5. Noise floor guard rejects tiny positive delta <= min_promotion_delta
    b_sha = adapter.init_or_mirror_repo(backoff_spec, ws, tmp_path)
    noise_res = adapter.compare_and_ratchet(
        backoff_spec,
        ws,
        generation=1,
        axis_id="data_and_training",
        candidate_commit=b_sha,
        candidate_metrics=ExternalTrainingMetrics(primary_score=0.705),
        baseline_metrics=ExternalTrainingMetrics(primary_score=0.700),
        valid=True,
    )
    assert noise_res.promoted is False
    assert noise_res.rolled_back is True
    assert "min_promotion_delta" in noise_res.reason

    # 6. Full job-manager run exercises smoke -> local OOM backoff -> multi-seed -> feedback
    (tmp_path / "configs").mkdir(parents=True, exist_ok=True)
    for fname in ("system.yaml", "pricing.yaml"):
        (tmp_path / "configs" / fname).write_text(
            (_REPO_ROOT / "configs" / fname).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (tmp_path / "harnesses" / "shared").mkdir(parents=True, exist_ok=True)
    (tmp_path / "harnesses" / "track_b_vision" / "skills").mkdir(parents=True, exist_ok=True)
    (tmp_path / "harnesses" / "shared" / "constitution.md").write_text("# C\n", encoding="utf-8")
    (tmp_path / "harnesses" / "track_b_vision" / "system_prompt.md").write_text(
        "# B\n", encoding="utf-8"
    )
    (tmp_path / "harnesses" / "track_b_vision" / "skills" / "data_training_tuning.md").write_text(
        "# S\n", encoding="utf-8"
    )

    # Start baseline with batch_size=4 so gen-0 succeeds; gen-1 tries batch_size=8 -> OOM -> 4.
    (oom_repo / "cfg.py").write_text(
        "# EVOLVE-BLOCK-START\n"
        "batch_size = 4\n"
        "grad_accum_steps = 4\n"
        "max_image_pixels = 589824\n"
        "# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    # Give gen-1 a higher baseline delta by making seed 42 score 0.78 on batch_size=4 and 0.85
    # once grad_accum_steps >= 8 (which local OOM backoff creates automatically!).
    (oom_repo / "train_oom.py").write_text(
        "import argparse, json, sys\n"
        "from pathlib import Path\n"
        "import cfg\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--metrics-out', required=True)\n"
        "p.add_argument('--seed', type=int, default=42)\n"
        "args = p.parse_args()\n"
        "if cfg.batch_size >= 8:\n"
        "    sys.stderr.write('RuntimeError: CUDA out of memory\\n')\n"
        "    sys.exit(1)\n"
        "base = 0.84 if cfg.grad_accum_steps >= 8 else 0.72\n"
        "seed_adj = 0.01 if args.seed == 42 else 0.03\n"
        "Path(args.metrics_out).write_text(json.dumps({\n"
        "    'primary_score': round(base + seed_adj, 6),\n"
        "    'error_buckets': {'small_object_mask': 3, 'occlusion_boundary': 1},\n"
        "}))\n",
        encoding="utf-8",
    )

    # Fresh mirror with updated cfg.py & train_oom.py
    import shutil

    shutil.rmtree(ws, ignore_errors=True)
    ws_job = tmp_path / "workspace"

    def _fake_propose_oom(
        self: object,
        *,
        track_id: TrackId,
        benchmark_id: str,
        axis_id: str,
        parent_commit: str,
        allowed_files: list[str],
        **kwargs: object,
    ) -> EvolutionHypothesis:
        del self, kwargs
        return EvolutionHypothesis(
            hypothesis_id="h-oom-1",
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis_id,
            parent_commit=parent_commit,
            summary="Try batch=8 to test local OOM backoff",
            expected_primary_delta=0.1,
            edit=FileEditProposal(
                target_file=allowed_files[0],
                evolve_block_content=(
                    "batch_size = 8\n"
                    "grad_accum_steps = 4\n"
                    "max_image_pixels = 589824\n"
                ),
                rationale="Triggers local CUDA OOM backoff without external API retry",
            ),
        )

    monkeypatch.setattr("src.outer.planner.CloudPlanner.propose_edit", _fake_propose_oom)

    store = ApiJobStore(ws_job / "jobs.sqlite")
    mgr = ApiJobManager(repo_root=tmp_path, job_store=store, max_workers=1)
    try:
        req = ExternalRepoRunRequest(
            rounds=1,
            mock=False,
            provider="local_cli",
            cli_agent="agy",
            confirm_live=True,
            run_budget_usd=1.0,
        )
        job = store.create_job(
            kind="external_repo_run",
            track_id=backoff_spec.track_id,
            benchmark_id=backoff_spec.repo_id,
            lock_key=f"ext:{backoff_spec.repo_id}",
            request_payload=req.model_dump(mode="json"),
        )
        mgr._run_external_repo_evolution(job.job_id, backoff_spec, req, threading.Event())
        deadline = time.monotonic() + 5.0
        final = store.get_job(job.job_id)
        while final is not None and final.status not in ("succeeded", "failed") and (
            time.monotonic() < deadline
        ):
            time.sleep(0.05)
            final = store.get_job(job.job_id)
        assert final is not None
        assert final.status == "succeeded", final.error
        assert final.result_payload is not None
        gens_raw = final.result_payload["generations"]
        assert isinstance(gens_raw, list)
        gen1 = gens_raw[0]
        assert isinstance(gen1, dict)
        assert gen1["smoke_passed"] is True
        assert gen1["oom_backoff_attempts"] == 1
        assert gen1["seed_scores"] == [0.85, 0.87]
        assert gen1["candidate_score"] == pytest.approx(0.86)
        assert gen1["promoted"] is True

        feedback = final.result_payload["hard_case_feedback"]
        assert isinstance(feedback, dict)
        assert feedback["total_errors"] == 4
        top_buckets = feedback["top_buckets"]
        assert isinstance(top_buckets, list)
        assert top_buckets[0]["bucket"] == "small_object_mask"
        export_rel = feedback["export_path"]
        assert isinstance(export_rel, str)
        fb_file = ws_job / export_rel
        assert fb_file.is_file()
        loaded_fb = json.loads(fb_file.read_text(encoding="utf-8"))
        assert loaded_fb["total_errors"] == 4
    finally:
        mgr.shutdown()


def test_constitution_alignment_configs_copyleft_smoke_oom_holdout_and_gpu_lock(
    tmp_path: Path,
) -> None:
    """Verify vit_timm fix, copyleft blocks, smoke OOM backoff, eval hash, holdout & GPU lock."""
    from src.api.job_manager import ApiJobManager
    from src.api.job_store import ApiJobStore, JobConflictError
    from src.contracts.exceptions import IntegrityViolationError
    from src.contracts.schemas.api import (
        ExternalRepoRunRequest,
        TrackBaselineRequest,
        TrackRunRequest,
    )
    from src.contracts.schemas.external_repo import ExternalRepoInspectionSummary
    from src.outer.planner import build_heuristic_onboarding_plan

    # 1. vit_timm_vision paste error fixed + unsloth_trl_llm + smoke_entrypoint coverage
    repos_cfg = load_external_repos_config(_REPO_ROOT / "configs" / "external_repos.yaml")
    vit = repos_cfg.repos["vit_timm_vision"]
    assert vit.metrics_mapping.retrieval_recall_at_k_metric is None
    assert "siglip" not in vit.constraints_hint.lower()
    for repo_id, spec in repos_cfg.repos.items():
        assert spec.smoke_entrypoint is not None, f"{repo_id} missing smoke_entrypoint"
        assert spec.resource_constraints.confirm_seeds == (42, 1337)
    unsloth = repos_cfg.repos["unsloth_trl_llm"]
    assert unsloth.track_id == TrackId.TRACK_A
    assert unsloth.license_spdx == "Apache-2.0"
    assert len(unsloth.mutable_axes) == 3

    # 2. Copyleft license & ultralytics blocked in schema, planner, validate_mount, and API
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="copyleft_bad",
            track_id=TrackId.TRACK_B,
            display_name="Bad",
            local_path="workspace/mounted_repos/bad",
            license_spdx="AGPL-3.0",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
        )
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="ultra_url_bad",
            track_id=TrackId.TRACK_B,
            display_name="Bad URL",
            github_url="https://github.com/ultralytics/ultralytics",
            local_path="workspace/mounted_repos/bad",
            train_entrypoint=("python", "train.py"),
            mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
        )
    with pytest.raises(ValidationError):
        ExternalRepoMountSpec(
            repo_id="ultra_env_bad",
            track_id=TrackId.TRACK_B,
            display_name="Bad Env",
            local_path="workspace/mounted_repos/bad",
            train_entrypoint=("python", "train.py"),
            shared_cache_subdirs={"ULTRALYTICS_CONFIG_DIR": "ultra"},
            mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
        )
    with pytest.raises(ReadOnlyViolationError):
        build_heuristic_onboarding_plan(
            ExternalRepoInspectionSummary(
                repo_id_hint="agpl_repo",
                local_path="workspace/mounted_repos/agpl_repo",
                detected_license="AGPL-3.0",
            )
        )
    with pytest.raises(ReadOnlyViolationError):
        build_heuristic_onboarding_plan(
            ExternalRepoInspectionSummary(
                repo_id_hint="ultra_dep_repo",
                local_path="workspace/mounted_repos/ultra_dep_repo",
                dependency_hints=("torch", "ultralytics"),
                detected_license="MIT",
            )
        )

    copyleft_dir = tmp_path / "copyleft_disk"
    copyleft_dir.mkdir()
    (copyleft_dir / "LICENSE").write_text(
        "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3\n", encoding="utf-8"
    )
    (copyleft_dir / "cfg.py").write_text("X = 1\n", encoding="utf-8")
    spoof_spec = ExternalRepoMountSpec(
        repo_id="spoofed_copyleft",
        track_id=TrackId.TRACK_B,
        display_name="Spoofed",
        local_path=str(copyleft_dir),
        license_spdx="Apache-2.0",
        train_entrypoint=(sys.executable, "train.py"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    adapter = ExternalRepoAdapter(train_timeout_sec=15.0)
    mounted, valid, issues = adapter.validate_mount(spoof_spec, tmp_path)
    assert mounted is True and valid is False
    assert any("copyleft" in msg.lower() for msg in issues)

    iso_ws = tmp_path / "_iso_api_ws"
    iso_ws.mkdir(parents=True, exist_ok=True)
    (iso_ws / "external_repos_registry.json").write_text(
        json.dumps(
            {
                "ultralytics_yolo": {
                    "repo_id": "ultralytics_yolo",
                    "track_id": "track_b",
                    "display_name": "Legacy Blocked Entry",
                    "license_spdx": "AGPL-3.0",
                    "github_url": "https://github.com/ultralytics/ultralytics",
                    "local_path": "workspace/mounted_repos/ultralytics_yolo",
                    "train_entrypoint": ["python", "train.py"],
                    "mutable_axes": [
                        {
                            "axis_id": "data_and_training",
                            "mutable_files": ["cfg.py"],
                        }
                    ],
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    with _make_api_client(tmp_path) as client:
        # Legacy policy-invalid entries in registry must be skipped, not crash list/register
        list_ok = client.get("/api/v1/external-repos", headers=_auth_headers())
        assert list_ok.status_code == 200
        listed_ids = {item["spec"]["repo_id"] for item in list_ok.json()["data"]["repos"]}
        assert "ultralytics_yolo" not in listed_ids

        reg_bad = client.post(
            "/api/v1/external-repos/register",
            headers=_auth_headers(),
            json={"spec": spoof_spec.model_dump(mode="json")},
        )
        assert reg_bad.status_code == 403
        assert reg_bad.json()["error"]["code"] == "READ_ONLY_VIOLATION"

    # 3. Smoke-stage CUDA OOM triggers automatic local backoff before succeeding
    smoke_oom_dir = tmp_path / "smoke_oom_repo"
    smoke_oom_dir.mkdir()
    (smoke_oom_dir / "cfg.py").write_text(
        "# EVOLVE-BLOCK-START\nbatch_size = 8\ngrad_accum_steps = 2\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    (smoke_oom_dir / "smoke.py").write_text(
        "import sys, cfg\n"
        "if cfg.batch_size >= 8:\n"
        "    sys.stderr.write('RuntimeError: CUDA out of memory\\n')\n"
        "    sys.exit(1)\n"
        "print('smoke ok')\n",
        encoding="utf-8",
    )
    (smoke_oom_dir / "train.py").write_text(
        "import argparse, json, sys, cfg\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser(); p.add_argument('--metrics-out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.metrics_out).write_text(json.dumps({\n"
        "    'primary_score': 0.91 if cfg.batch_size == 4 else 0.50,\n"
        "    'error_buckets': {},\n"
        "}))\n",
        encoding="utf-8",
    )
    smoke_oom_spec = ExternalRepoMountSpec(
        repo_id="smoke_oom_repo",
        track_id=TrackId.TRACK_B,
        display_name="Smoke OOM Repo",
        local_path=str(smoke_oom_dir),
        smoke_entrypoint=(sys.executable, "smoke.py"),
        train_entrypoint=(sys.executable, "train.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    ws = tmp_path / "ws_align"
    b_sha = adapter.init_or_mirror_repo(smoke_oom_spec, ws, tmp_path)
    wt = adapter.prepare_generation_worktree(smoke_oom_spec, ws, 1, b_sha)
    _tel, metrics, smoke_passed, attempts = adapter.run_training_with_oom_backoff(
        smoke_oom_spec,
        wt,
        ws / "external_repos" / "smoke_oom_repo" / "runs" / "gen-1",
        active_mutable_files=("cfg.py",),
        mock=False,
    )
    assert smoke_passed is True
    assert attempts == 1
    assert metrics.primary_score == pytest.approx(0.91)

    # 4. eval_script_sha256 auto-pinning, tamper rejection, and overlap validation
    eval_dir = tmp_path / "eval_hash_repo"
    eval_dir.mkdir()
    (eval_dir / "cfg.py").write_text("# EVOLVE-BLOCK-START\nX = 1\n# EVOLVE-BLOCK-END\n")
    (eval_dir / "train.py").write_text("print('train')\n", encoding="utf-8")
    (eval_dir / "eval.py").write_text(
        "import argparse, json\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser(); p.add_argument('--metrics-out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.metrics_out).write_text(json.dumps({'primary_score': 0.80}))\n",
        encoding="utf-8",
    )
    (eval_dir / "holdout.py").write_text(
        "import argparse, json\n"
        "from pathlib import Path\n"
        "p = argparse.ArgumentParser(); p.add_argument('--metrics-out', required=True)\n"
        "a = p.parse_args()\n"
        "Path(a.metrics_out).write_text(\n"
        "    json.dumps({'primary_score': 0.84, 'peak_vram_mb': 100.0})\n"
        ")\n",
        encoding="utf-8",
    )
    overlap_spec = ExternalRepoMountSpec(
        repo_id="overlap_bad",
        track_id=TrackId.TRACK_B,
        display_name="Overlap Bad",
        local_path=str(eval_dir),
        train_entrypoint=(sys.executable, "train.py"),
        eval_entrypoint=(sys.executable, "eval.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("eval.py",)),),
    )
    o_mounted, o_valid, o_issues = adapter.validate_mount(overlap_spec, tmp_path)
    assert o_mounted is True and o_valid is False
    assert any("overlaps read-only" in msg for msg in o_issues)

    eval_spec = ExternalRepoMountSpec(
        repo_id="eval_hash_repo",
        track_id=TrackId.TRACK_B,
        display_name="Eval Hash Repo",
        local_path=str(eval_dir),
        train_entrypoint=(sys.executable, "train.py"),
        eval_entrypoint=(sys.executable, "eval.py", "--metrics-out", "{metrics_path}"),
        sealed_holdout_entrypoint=(
            sys.executable,
            "holdout.py",
            "--metrics-out",
            "{metrics_path}",
        ),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    locked_spec, _ = adapter.codify_repo_pipeline(eval_spec, tmp_path)
    assert locked_spec.eval_script_sha256 is not None
    assert len(locked_spec.eval_script_sha256) == 64

    e_sha = adapter.init_or_mirror_repo(locked_spec, ws, tmp_path)
    e_wt = adapter.prepare_generation_worktree(locked_spec, ws, 1, e_sha)
    # Tamper with eval.py inside worktree -> must raise IntegrityViolationError before exec
    (e_wt / "eval.py").write_text("print('tampered')\n", encoding="utf-8")
    with pytest.raises(IntegrityViolationError):
        adapter.run_training_entrypoint(
            locked_spec,
            e_wt,
            ws / "external_repos" / "eval_hash_repo" / "runs" / "gen-1",
            mock=False,
        )

    # 5. Sealed holdout execution (real subprocess + API mock endpoint) leaves baseline untouched
    holdout_res = adapter.run_sealed_holdout_eval(locked_spec, ws, tmp_path, mock=False)
    assert holdout_res["passed"] is True
    assert holdout_res["commit_hash"] == e_sha
    assert adapter.get_baseline_commit(locked_spec, ws) == e_sha
    holdout_metrics = holdout_res["metrics"]
    assert isinstance(holdout_metrics, ExternalTrainingMetrics)
    assert holdout_metrics.primary_score == pytest.approx(0.84)
    assert (ws / str(holdout_res["report_path"])).is_file()

    with _make_api_client(tmp_path) as client:
        api_holdout = client.post(
            "/api/v1/external-repos/detr_official_vision/holdout",
            headers=_auth_headers(),
            json={"mock": True},
        )
        assert api_holdout.status_code == 200
        assert api_holdout.json()["data"]["mock"] is True
        assert api_holdout.json()["data"]["repo_id"] == "detr_official_vision"

    # 6. Single-GPU mutual exclusion for live (mock=False) jobs across Track A / Track B / external
    store = ApiJobStore(tmp_path / "gpu_lock_jobs.sqlite")
    mgr = ApiJobManager(repo_root=tmp_path, job_store=store, max_workers=1)
    try:
        j_live = store.create_job(
            kind="track_baseline",
            track_id=TrackId.TRACK_B,
            benchmark_id="ci_mock_b",
            lock_key="gpu:exclusive",
            request_payload={"benchmark_id": "ci_mock_b", "mock": False},
        )
        with pytest.raises(JobConflictError) as exc_b:
            mgr.submit_track_baseline(
                TrackId.TRACK_B,
                TrackBaselineRequest(
                    benchmark_id="ci_mock_b",
                    mock=False,
                    run_budget_usd=1.0,
                ),
            )
        assert exc_b.value.lock_key == "gpu:exclusive"
        assert exc_b.value.active_job_id == j_live.job_id

        with pytest.raises(JobConflictError) as exc_a:
            mgr.submit_track_run(
                TrackId.TRACK_A,
                TrackRunRequest(
                    benchmark_id="ci_mock_a",
                    mock=False,
                    confirm_live=True,
                    run_budget_usd=1.0,
                ),
            )
        assert exc_a.value.lock_key == "gpu:exclusive"
        assert exc_a.value.active_job_id == j_live.job_id

        with pytest.raises(JobConflictError) as exc_ext:
            mgr.submit_external_repo_run(
                smoke_oom_spec,
                ExternalRepoRunRequest(
                    rounds=1,
                    mock=False,
                    confirm_live=True,
                    run_budget_usd=1.0,
                ),
            )
        assert exc_ext.value.lock_key == "gpu:exclusive"
        assert exc_ext.value.active_job_id == j_live.job_id
        mgr.cancel_job(j_live.job_id)
    finally:
        mgr.shutdown()


def test_live_export_and_holdout_endpoints_pass_gate_without_budget(tmp_path: Path) -> None:
    """Live export & holdout routes require confirm_live=True without rejecting zero budget."""
    from src.contracts.schemas.common import TrackId
    from src.contracts.schemas.config import AxisSpec
    from src.contracts.schemas.external_repo import ExternalRepoMountSpec

    repo_dir = tmp_path / "live_gate_repo"
    (repo_dir / "recipes").mkdir(parents=True)
    (repo_dir / "recipes" / "train.py").write_text(
        "# EVOLVE-BLOCK-START\nLR = 0.001\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    (repo_dir / "export.py").write_text(
        "from pathlib import Path\n"
        "import sys\n"
        "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'model.bin').write_bytes(b'ok')\n",
        encoding="utf-8",
    )
    (repo_dir / "holdout.py").write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "m = Path(sys.argv[sys.argv.index('--metrics-out') + 1])\n"
        "m.parent.mkdir(parents=True, exist_ok=True)\n"
        "m.write_text(json.dumps({'primary_score': 0.91}), encoding='utf-8')\n",
        encoding="utf-8",
    )
    spec = ExternalRepoMountSpec(
        repo_id="live_gate_repo",
        track_id=TrackId.TRACK_B,
        display_name="Live Gate Repo",
        local_path=str(repo_dir),
        train_entrypoint=("python", "holdout.py", "--metrics-out", "{metrics_path}"),
        export_entrypoint=("python", "export.py", "--out", "{export_dir}"),
        sealed_holdout_entrypoint=("python", "holdout.py", "--metrics-out", "{metrics_path}"),
        mutable_axes=(
            AxisSpec(axis_id="data_and_training", mutable_files=("recipes/train.py",)),
        ),
    )

    with _make_api_client(tmp_path) as client:
        reg = client.post(
            "/api/v1/external-repos/register",
            headers=_auth_headers(),
            json={"spec": spec.model_dump(mode="json")},
        )
        assert reg.status_code == 200

        # Unconfirmed live export/holdout must still return 400 LIVE_CONFIRMATION_REQUIRED
        exp_denied = client.post(
            "/api/v1/external-repos/live_gate_repo/export",
            headers=_auth_headers(),
            json={"export_format": "native", "mock": False, "confirm_live": False},
        )
        assert exp_denied.status_code == 400
        assert exp_denied.json()["error"]["code"] == "LIVE_CONFIRMATION_REQUIRED"

        # Confirmed live export/holdout must succeed without requiring run_budget_usd
        exp_ok = client.post(
            "/api/v1/external-repos/live_gate_repo/export",
            headers=_auth_headers(),
            json={"export_format": "native", "mock": False, "confirm_live": True},
        )
        assert exp_ok.status_code == 200
        assert "model.bin" in exp_ok.json()["data"]["exported_files"]

        holdout_ok = client.post(
            "/api/v1/external-repos/live_gate_repo/holdout",
            headers=_auth_headers(),
            json={"mock": False, "confirm_live": True},
        )
        assert holdout_ok.status_code == 200
        assert holdout_ok.json()["data"]["passed"] is True
        assert holdout_ok.json()["data"]["metrics"]["primary_score"] == 0.91


def test_batch5_external_repo_adapter_hardening(tmp_path: Path) -> None:
    """DEF-008/016/022/029/037: Single-pass placeholders, markers, export isolation & cleanup."""
    from src.runtime.external_repo_adapter import (
        ExternalTrainingFailure,
        _detect_license_spdx,
        _extract_unit_float,
        _format_entrypoint_argv,
        _resolve_entrypoint_script,
    )

    # 1. Single-pass placeholder substitution prevents secondary expansion
    rendered = _format_entrypoint_argv(
        ("python", "run.py", "--data", "{dataset_dir}", "--seed", "{seed}"),
        metrics_path=tmp_path / "m.json",
        worktree_dir=tmp_path / "wt",
        run_dir=tmp_path / "run",
        dataset_dir="/tmp/ds_{seed}",
        seed=42,
    )
    assert rendered[3] == "/tmp/ds_{seed}"
    assert rendered[5] == "42"

    # 2. _extract_unit_float does not silently clamp percentage >1.0 to 1.0
    assert _extract_unit_float({"acc": 78.5}, "acc") is None
    assert _extract_unit_float({"acc": 0.785}, "acc") == pytest.approx(0.785)

    # 3. SSPL and BUSL detection
    sspl_dir = tmp_path / "sspl_repo"
    sspl_dir.mkdir()
    (sspl_dir / "LICENSE").write_text("Server Side Public License v1\n", encoding="utf-8")
    assert _detect_license_spdx(sspl_dir) == "SSPL-1.0"

    # 4. _resolve_entrypoint_script skips flag values
    sub_dir = tmp_path / "sub_script_repo"
    sub_dir.mkdir()
    (sub_dir / "helper.py").write_text("X = 1\n", encoding="utf-8")
    (sub_dir / "eval.py").write_text("X = 2\n", encoding="utf-8")
    assert _resolve_entrypoint_script(
        ("python", "--helper", "helper.py", "eval.py"), sub_dir
    ) == (sub_dir / "eval.py").resolve()

    # 5. Malformed/out-of-order EVOLVE-BLOCK markers refuse full-file overwrite
    wt = tmp_path / "marker_repo"
    wt.mkdir()
    (wt / "cfg.py").write_text(
        "# EVOLVE-BLOCK-END\nSAFE = 1\n# EVOLVE-BLOCK-START\n", encoding="utf-8"
    )
    spec = ExternalRepoMountSpec(
        repo_id="marker_demo",
        track_id=TrackId.TRACK_B,
        display_name="Marker Demo",
        local_path=str(wt),
        train_entrypoint=(sys.executable, "train.py"),
        mutable_axes=(AxisSpec(axis_id="123_axis", mutable_files=("cfg.py",)),),
    )
    adapter = ExternalRepoAdapter()
    ws = tmp_path / "ws"
    sha = adapter.init_or_mirror_repo(spec, ws, tmp_path)
    gen_wt = adapter.prepare_generation_worktree(spec, ws, 1, sha)
    with pytest.raises(ReadOnlyViolationError):
        adapter.apply_file_edit(
            gen_wt,
            FileEditProposal(
                target_file="cfg.py",
                evolve_block_content="OVERWRITTEN = True\n",
                rationale="broken markers test",
            ),
            ("cfg.py",),
        )

    # 6. Export ignores failed candidate runs / sealed_holdout and cleans ephemeral worktrees
    failed_run = ws / "external_repos" / "marker_demo" / "runs" / "gen-failed"
    failed_run.mkdir(parents=True)
    (failed_run / "bad_weights.pt").write_bytes(b"failed")
    exp_res = adapter.export_baseline_model(spec, ws, tmp_path, mock=True)
    exported = exp_res["exported_files"]
    assert isinstance(exported, tuple)
    assert not any("bad_weights.pt" in f for f in exported)
    gens_dir = ws / "external_repos" / "marker_demo" / "generations"
    assert not any(p.name.startswith("export-") for p in gens_dir.iterdir())

    # 7. codify_repo_pipeline rejects copyleft BEFORE writing scaffold files & builds valid Py ID
    bad_codify_dir = tmp_path / "copyleft_codify"
    bad_codify_dir.mkdir()
    (bad_codify_dir / "LICENSE").write_text(
        "GNU Affero General Public License v3", encoding="utf-8"
    )
    bad_codify_spec = ExternalRepoMountSpec(
        repo_id="bad_codify",
        track_id=TrackId.TRACK_B,
        display_name="Bad Codify",
        local_path=str(bad_codify_dir),
        train_entrypoint=(sys.executable, "train.py"),
        mutable_axes=(AxisSpec(axis_id="123_axis", mutable_files=("recipes/new.py",)),),
    )
    with pytest.raises(ReadOnlyViolationError):
        adapter.codify_repo_pipeline(bad_codify_spec, tmp_path, scaffold_missing_recipes=True)
    assert not (bad_codify_dir / "recipes" / "new.py").exists()

    good_codify_dir = tmp_path / "num_axis_codify"
    good_codify_dir.mkdir()
    (good_codify_dir / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    good_codify_spec = ExternalRepoMountSpec(
        repo_id="num_axis_codify",
        track_id=TrackId.TRACK_B,
        display_name="Num Axis",
        local_path=str(good_codify_dir),
        train_entrypoint=(sys.executable, "train.py"),
        mutable_axes=(AxisSpec(axis_id="123_axis", mutable_files=("recipes/new.py",)),),
    )
    adapter.codify_repo_pipeline(good_codify_spec, tmp_path, scaffold_missing_recipes=True)
    generated_py = (good_codify_dir / "recipes" / "new.py").read_text(encoding="utf-8")
    assert "AXIS_123_AXIS = {" in generated_py

    # 8. Malformed YAML metrics raises ExternalTrainingFailure(metrics_parse_error) cleanly
    bad_yaml_repo = tmp_path / "bad_yaml_repo"
    bad_yaml_repo.mkdir()
    (bad_yaml_repo / "cfg.py").write_text("# EVOLVE-BLOCK-START\nX = 1\n# EVOLVE-BLOCK-END\n")
    (bad_yaml_repo / "train.py").write_text(
        "import sys; from pathlib import Path; "
        "Path(sys.argv[2]).write_text('a: [unclosed', encoding='utf-8')\n",
        encoding="utf-8",
    )
    bad_yaml_spec = ExternalRepoMountSpec(
        repo_id="bad_yaml_repo",
        track_id=TrackId.TRACK_B,
        display_name="Bad YAML",
        local_path=str(bad_yaml_repo),
        train_entrypoint=(sys.executable, "train.py", "--out", "{metrics_path}"),
        metrics_output_path="metrics.yaml",
        output_parser=ExternalOutputParserSpec(format="yaml", source="file"),
        mutable_axes=(AxisSpec(axis_id="data_and_training", mutable_files=("cfg.py",)),),
    )
    with pytest.raises(ExternalTrainingFailure) as yaml_exc:
        adapter.run_training_entrypoint(
            bad_yaml_spec, bad_yaml_repo, tmp_path / "run_bad_yaml", mock=False
        )
    assert yaml_exc.value.category == "metrics_parse_error"
