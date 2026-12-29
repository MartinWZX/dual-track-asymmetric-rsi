from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from src.contracts.exceptions import IntegrityViolationError, PatchValidationError
from src.contracts.interfaces.s1_outer import HarnessRegistryProtocol, PlannerProtocol
from src.contracts.interfaces.s2_knowledge import KnowledgeRetrieverProtocol
from src.contracts.interfaces.s3_orchestrator import (
    IslandRatchetProtocol,
    PatchEngineProtocol,
    SchedulerProtocol,
)
from src.contracts.interfaces.s6_runtime import (
    JudgeAdapterProtocol,
    LedgerProtocol,
    SandboxRunnerProtocol,
)
from src.contracts.schemas.common import (
    ApiCostRecord,
    ReproQuadruple,
    RunStatus,
    TrackId,
)
from src.contracts.schemas.config import (
    AxisSpec,
    BenchmarkSpec,
    ExtrapolationBenchConfig,
    SystemConfig,
    TrackScheduleConfig,
    TrackSpec,
)
from src.contracts.schemas.eval_report import (
    EvalReport,
    ExperimentRecord,
    HardwareTelemetry,
)
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import (
    EvolutionHypothesis,
    FailureSliceSummary,
    FileEditProposal,
    PatchApplyResult,
)
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    HarnessRevisionProposal,
    MetaRevisionDecision,
)
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import PatchEngine
from src.orchestrator.scheduler import OrchestratorScheduler

_HEX64_MANIFEST = "a" * 64
_HEX64_CONFIG = "b" * 64
_HEX64_CONSTRAINTS = "c" * 64
_HARNESS_ACTIVE = "1" * 40
_HARNESS_BASE = "2" * 40
_HARNESS_CAND = "3" * 40


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_git_island(root: Path, files: Mapping[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    _git(root, "config", "user.name", "RSI Test Bot")
    _git(root, "config", "user.email", "rsi-bot@example.com")
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial island commit")
    return root


def _make_py_file(body: str, *, prefix: str = "", suffix: str = "") -> str:
    default_prefix = prefix or '"""Frozen module header."""\n\nFROZEN_BEFORE = 10\n'
    default_suffix = suffix or "\nFROZEN_AFTER = 20\n"
    return (
        f"{default_prefix}"
        "# EVOLVE-BLOCK-START\n"
        f"{body}\n"
        "# EVOLVE-BLOCK-END\n"
        f"{default_suffix}"
    )


def _make_md_file(body: str) -> str:
    return (
        "# Frozen Prompt Header\n\n"
        "<!-- EVOLVE-BLOCK-START -->\n"
        f"{body}\n"
        "<!-- EVOLVE-BLOCK-END -->\n\n"
        "## Frozen Prompt Footer\n"
    )


def _build_source_repo(root: Path) -> Path:
    files: dict[str, str] = {
        "tracks/__init__.py": '"""Tracks package."""\n',
        "tracks/track_a_llm/__init__.py": '"""Track A LLM."""\n',
        "tracks/track_a_llm/runner.py": (
            '"""Frozen runner."""\n\ndef main() -> int:\n    return 0\n'
        ),
        "tracks/track_a_llm/local_harness.py": _make_py_file(
            "def score_boost(x: float) -> float:\n    return x + 0.1"
        ),
        "tracks/track_a_llm/local_prompt.md": _make_md_file("Solve carefully step by step."),
        "tracks/track_a_llm/data_flywheel.py": _make_py_file("WEIGHT = 1.0"),
        "tracks/track_a_llm/train_lora.py": _make_py_file("LR = 1e-4"),
        "tracks/track_a_llm/proxy_arch.py": _make_py_file("HIDDEN_DIM = 64"),
        "tracks/track_a_llm/infra_config.py": _make_py_file("QUANT_BITS = 8"),
        "tracks/track_b_vision/__init__.py": '"""Track B Vision."""\n',
        "tracks/track_b_vision/runner.py": '"""Frozen vision runner."""\n',
        "tracks/track_b_vision/model_blocks.py": _make_py_file("CHANNELS = 32"),
        "eval_readonly/integrity_manifest.sha256": (
            f"{_HEX64_MANIFEST}  datasets/ci_mock_inputs.jsonl\n"
        ),
        "eval_readonly/datasets/ci_mock_inputs.jsonl": '{"sample_id": "s1", "x": 1}\n',
        "eval_readonly/datasets/ci_mock_truth.jsonl": '{"sample_id": "s1", "y": 1}\n',
    }
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    return root


def _make_system_config(workspace_root: Path) -> SystemConfig:
    tracks = {
        TrackId.TRACK_A: TrackSpec(
            track_id=TrackId.TRACK_A,
            track_dir="tracks/track_a_llm",
            runner_module="tracks.track_a_llm.runner",
            harness_dir="harnesses/track_a_llm",
            judge_module="eval_readonly.judges.track_a_judge",
            baseline_runner_module="eval_readonly.baselines.llm_baseline_runner",
            schedule_path="configs/schedule_track_a.yaml",
        ),
        TrackId.TRACK_B: TrackSpec(
            track_id=TrackId.TRACK_B,
            track_dir="tracks/track_b_vision",
            runner_module="tracks.track_b_vision.runner",
            harness_dir="harnesses/track_b_vision",
            judge_module="eval_readonly.judges.track_b_judge",
            baseline_runner_module="eval_readonly.baselines.vision_baseline_runner",
            schedule_path="configs/schedule_track_b.yaml",
        ),
    }
    return SystemConfig(
        workspace_root=str(workspace_root),
        ledger_db_path=str(workspace_root / "ledger.sqlite"),
        eval_manifest_path="eval_readonly/integrity_manifest.sha256",
        eval_manifest_anchor_sha256=_HEX64_MANIFEST,
        knowledge_cutoff_date="2026-01-01",
        tracks=tracks,
    )


def _make_track_a_schedule() -> TrackScheduleConfig:
    return TrackScheduleConfig(
        track_id=TrackId.TRACK_A,
        max_cycles_per_axis=1,
        axes=(
            AxisSpec(
                axis_id="harness_prompt",
                mutable_files=(
                    "tracks/track_a_llm/local_prompt.md",
                    "tracks/track_a_llm/local_harness.py",
                ),
            ),
            AxisSpec(
                axis_id="data_train_arch",
                mutable_files=(
                    "tracks/track_a_llm/data_flywheel.py",
                    "tracks/track_a_llm/train_lora.py",
                    "tracks/track_a_llm/proxy_arch.py",
                ),
            ),
            AxisSpec(
                axis_id="infra",
                mutable_files=("tracks/track_a_llm/infra_config.py",),
            ),
        ),
    )


def _make_benchmarks() -> ExtrapolationBenchConfig:
    return ExtrapolationBenchConfig(
        benchmarks={
            "ci_mock_a": BenchmarkSpec(
                benchmark_id="ci_mock_a",
                track_id=TrackId.TRACK_A,
                tier="ci_mock",
                inputs_path="eval_readonly/datasets/ci_mock_inputs.jsonl",
                truth_path="eval_readonly/datasets/ci_mock_truth.jsonl",
                max_vram_mb=4096.0,
                min_fps=5.0,
            ),
            "ood_bench_llm": BenchmarkSpec(
                benchmark_id="ood_bench_llm",
                track_id=TrackId.TRACK_A,
                tier="layer_b_ood",
                inputs_path="eval_readonly/datasets/ci_mock_inputs.jsonl",
                truth_path="eval_readonly/datasets/ci_mock_truth.jsonl",
                max_vram_mb=8192.0,
                min_fps=10.0,
            ),
        }
    )


class FakeLedger:
    def __init__(self, initial_state: FsmStateRecord) -> None:
        self.fsm_state = initial_state
        self.experiments: list[tuple[EvalReport, str, int]] = []
        self.island_commits: dict[tuple[TrackId, str, str], str] = {}
        self.anchor_scores: dict[tuple[TrackId, str], float] = {}
        self.upsert_calls: list[FsmStateRecord] = []

    def get_daily_cost(self, utc_date: str) -> float:
        return 0.0

    def record_api_cost(self, record: ApiCostRecord) -> None:
        return None

    def record_experiment(
        self,
        report: EvalReport,
        *,
        axis_id: str,
        created_utc: str | None = None,
    ) -> int:
        exp_id = len(self.experiments) + 1
        self.experiments.append((report, axis_id, exp_id))
        key = (report.track_id, report.benchmark_id, report.island_id)
        self.island_commits[key] = report.repro.code_commit_hash
        if report.valid:
            score_key = (report.track_id, report.benchmark_id)
            prev = self.anchor_scores.get(score_key, 0.0)
            if report.primary_score > prev:
                self.anchor_scores[score_key] = report.primary_score
        return exp_id

    def record_baseline(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        baseline_name: str,
        report: EvalReport,
    ) -> int:
        return 1

    def get_fsm_state(
        self,
        track_id: TrackId,
        *,
        default_harness_commit: str = "",
    ) -> FsmStateRecord:
        return self.fsm_state

    def upsert_fsm_state(self, state: FsmStateRecord) -> None:
        self.fsm_state = state
        self.upsert_calls.append(state)

    def get_ab_arm_experiments(
        self,
        track_id: TrackId,
        benchmark_id: str,
        meta_revision_id: int,
    ) -> tuple[list[ExperimentRecord], list[ExperimentRecord]]:
        return ([], [])

    def get_latest_island_commit(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_id: str,
    ) -> str | None:
        return self.island_commits.get((track_id, benchmark_id, island_id))

    def get_anchor_frontier_score(self, track_id: TrackId, benchmark_id: str) -> float:
        return self.anchor_scores.get((track_id, benchmark_id), 0.0)

    def get_best_valid_ab_candidate(
        self,
        track_id: TrackId,
        benchmark_id: str,
        meta_revision_id: int,
    ) -> ExperimentRecord | None:
        return None

    def commit_meta_decision(
        self,
        decision: MetaRevisionDecision,
        new_state: FsmStateRecord,
    ) -> None:
        self.fsm_state = new_state

    def prune_non_frontier_artifacts(
        self,
        workspace_root: Path,
        protected_paths: Sequence[Path],
    ) -> list[Path]:
        return []


class FakeSandboxRunner:
    def __init__(self, tmp_path: Path, *, fail_on_verify_call: int | None = None) -> None:
        self.tmp_path = tmp_path
        self.fail_on_verify_call = fail_on_verify_call
        self.verify_calls: int = 0
        self.run_calls: list[dict[str, object]] = []

    def verify_eval_manifest(
        self,
        repo_root: Path,
        manifest_path: Path,
        anchor_sha256: str | None,
    ) -> str:
        self.verify_calls += 1
        if self.fail_on_verify_call is not None and self.verify_calls == self.fail_on_verify_call:
            raise IntegrityViolationError("manifest hash mismatch")
        return anchor_sha256 or _HEX64_MANIFEST

    def run_two_phase(
        self,
        *,
        runner_module: str,
        workspace_worktree: Path,
        run_dir: Path,
        inputs_path: Path,
        train_data: Path | None = None,
        slices_path: Path | None = None,
        mock: bool = False,
    ) -> tuple[HardwareTelemetry, Path]:
        self.run_calls.append(
            {
                "runner_module": runner_module,
                "workspace_worktree": workspace_worktree,
                "run_dir": run_dir,
                "inputs_path": inputs_path,
                "mock": mock,
            }
        )
        run_dir.mkdir(parents=True, exist_ok=True)
        pred_path = run_dir / "predictions.jsonl"
        pred_path.write_text('{"sample_id": "s1", "pred": 1}\n', encoding="utf-8")
        telemetry = HardwareTelemetry(
            peak_vram_mb=128.0,
            vram_scope="cpu_mock_zero",
            elapsed_sec=0.05,
            effective_fps=20.0,
            exit_code=0,
            sample_count=1,
        )
        return telemetry, pred_path


class FakeJudgeAdapter:
    def __init__(self, scores: Sequence[tuple[float, bool]] = ((0.75, True),)) -> None:
        self.scores = list(scores)
        self.calls: int = 0

    def evaluate(
        self,
        *,
        benchmark: BenchmarkSpec,
        predictions_path: Path,
        telemetry: HardwareTelemetry,
        repro: ReproQuadruple,
        island_id: str,
        judge_module: str,
    ) -> EvalReport:
        idx = min(self.calls, len(self.scores) - 1)
        score, valid = self.scores[idx]
        self.calls += 1
        return EvalReport(
            track_id=benchmark.track_id,
            benchmark_id=benchmark.benchmark_id,
            island_id=island_id,
            primary_score=score,
            effective_fps=telemetry.effective_fps,
            peak_vram_mb=telemetry.peak_vram_mb,
            vram_scope=telemetry.vram_scope,
            valid=valid,
            veto_reasons=() if valid else ("constraint_veto",),
            error_buckets={"ok": 1} if valid else {"fail": 1},
            applied_constraints_sha256=_HEX64_CONSTRAINTS,
            repro=repro,
        )


class FakePlanner:
    def __init__(self, *, bad_patch: bool = False) -> None:
        self.bad_patch = bad_patch
        self.seen_axes: list[str] = []
        self.seen_triplets: list[Sequence[EvolutionDiffTriplet]] = []
        self.seen_harness: list[Mapping[str, str]] = []
        self.counter: int = 0

    def propose_edit(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        axis_id: str,
        parent_commit: str,
        allowed_files: Sequence[str],
        file_contents: Mapping[str, str],
        slice_summary: FailureSliceSummary,
        retrieved_triplets: Sequence[EvolutionDiffTriplet],
        harness_files: Mapping[str, str],
    ) -> EvolutionHypothesis:
        self.counter += 1
        self.seen_axes.append(axis_id)
        self.seen_triplets.append(list(retrieved_triplets))
        self.seen_harness.append(dict(harness_files))

        py_targets = [p for p in allowed_files if p.endswith(".py")]
        target = py_targets[0] if py_targets else allowed_files[0]
        if self.bad_patch:
            body = "import os\nBAD = os.getpid()"
        elif target.endswith(".md"):
            body = f"Prompt iteration {self.counter}: prioritize exact reasoning."
        else:
            body = f"STEP_SCALE = {self.counter}.0"
        return EvolutionHypothesis(
            hypothesis_id=f"hyp-{self.counter}",
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis_id,
            parent_commit=parent_commit,
            summary=f"Update {target} for {axis_id}",
            expected_primary_delta=0.05,
            edit=FileEditProposal(
                target_file=target,
                evolve_block_content=body,
                rationale="Deterministic test hypothesis",
            ),
            cited_triplet_ids=tuple(t.triplet_id for t in retrieved_triplets),
        )


class FakeHarnessRegistry:
    def __init__(self) -> None:
        self.loaded_refs: list[tuple[TrackId, str]] = []
        self.reconciled_refs: list[tuple[TrackId, str]] = []

    def init_or_open(self, track_id: TrackId) -> str:
        return _HARNESS_ACTIVE

    def commit_candidate_revision(
        self,
        track_id: TrackId,
        rev_id: int,
        proposal: HarnessRevisionProposal,
    ) -> str:
        return _HARNESS_CAND

    def load_harness(self, track_id: TrackId, ref: str) -> dict[str, str]:
        self.loaded_refs.append((track_id, ref))
        return {"system_prompt.md": f"harness@{ref}"}

    def sync_active_and_cleanup(
        self,
        track_id: TrackId,
        active_commit: str,
        rev_id: int,
    ) -> None:
        return None

    def reconcile_active_ref(self, track_id: TrackId, active_commit: str) -> None:
        self.reconciled_refs.append((track_id, active_commit))


class FakeKnowledgeRetriever:
    def __init__(self) -> None:
        self.calls: list[tuple[str, TrackId | None]] = []

    def index_batch(self, batch: object) -> int:
        return 0

    def retrieve_for_slice(
        self,
        query_text: str,
        *,
        track_id: TrackId | None = None,
        limit: int = 5,
    ) -> list[EvolutionDiffTriplet]:
        self.calls.append((query_text, track_id))
        return [
            EvolutionDiffTriplet(
                triplet_id="trip-1",
                parent_node_id="p1",
                child_node_id="c1",
                track_id=track_id or TrackId.TRACK_A,
                axis_hint="harness_prompt",
                problem_slice="reasoning",
                mechanism_delta="Use structured verification",
                expected_tradeoff="Minimal latency cost",
                published_date="2025-06-01",
            )
        ]


# ---------------------------------------------------------------------------
# 1. PatchEngine (M9) tests
# ---------------------------------------------------------------------------


def test_patch_engine_protocol_conformance() -> None:
    engine = PatchEngine()
    assert isinstance(engine, PatchEngineProtocol)


def test_patch_engine_rejects_disallowed_file_traversal_and_symlinks(tmp_path: Path) -> None:
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_py = outside_dir / "escape.py"
    outside_orig = _make_py_file("SECRET = 1")
    outside_py.write_text(outside_orig, encoding="utf-8")

    island = _init_git_island(
        tmp_path / "island",
        {
            "tracks/track_a_llm/local_harness.py": _make_py_file("VAL = 1"),
            "tracks/track_a_llm/frozen.py": _make_py_file("VAL = 2"),
            "tracks/track_a_llm/notes.txt": "plain text\n",
        },
    )
    symlink_outside = island / "tracks/track_a_llm/sym_out.py"
    os.symlink(outside_py, symlink_outside)
    symlink_inside = island / "tracks/track_a_llm/sym_in.py"
    os.symlink(island / "tracks/track_a_llm/local_harness.py", symlink_inside)
    _git(island, "add", "-A")
    _git(island, "commit", "-m", "add symlinks for test")

    engine = PatchEngine()
    allowed = ["tracks/track_a_llm/local_harness.py"]

    # File not in allowed_files
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file="tracks/track_a_llm/frozen.py",
                evolve_block_content="VAL = 99",
                rationale="not allowed",
            ),
            allowed,
        )
    assert (island / "tracks/track_a_llm/frozen.py").read_text(encoding="utf-8") == _make_py_file(
        "VAL = 2"
    )

    # Path traversal escaping island_root (even if listed in allowed_files)
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file="../outside/escape.py",
                evolve_block_content="SECRET = 999",
                rationale="traversal",
            ),
            ["../outside/escape.py"],
        )
    assert outside_py.read_text(encoding="utf-8") == outside_orig

    # Symlink target pointing outside island_root
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file="tracks/track_a_llm/sym_out.py",
                evolve_block_content="SECRET = 999",
                rationale="symlink outside",
            ),
            ["tracks/track_a_llm/sym_out.py"],
        )
    assert outside_py.read_text(encoding="utf-8") == outside_orig

    # Symlink target pointing inside island_root
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file="tracks/track_a_llm/sym_in.py",
                evolve_block_content="VAL = 999",
                rationale="symlink inside",
            ),
            ["tracks/track_a_llm/sym_in.py"],
        )
    assert (island / "tracks/track_a_llm/local_harness.py").read_text(
        encoding="utf-8"
    ) == _make_py_file("VAL = 1")

    # Unsupported extension
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file="tracks/track_a_llm/notes.txt",
                evolve_block_content="updated",
                rationale="bad ext",
            ),
            ["tracks/track_a_llm/notes.txt"],
        )
    assert _git(island, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    ("file_content", "new_body"),
    [
        # Missing markers
        ("X = 1\n", "X = 2"),
        # Duplicate START marker in file
        (
            "# EVOLVE-BLOCK-START\nX = 1\n# EVOLVE-BLOCK-START\n# EVOLVE-BLOCK-END\n",
            "X = 2",
        ),
        # Indented marker line
        ("    # EVOLVE-BLOCK-START\nX = 1\n# EVOLVE-BLOCK-END\n", "X = 2"),
        # Executable node on boundary line
        ("X = 0  # EVOLVE-BLOCK-START\nY = 1\n# EVOLVE-BLOCK-END\n", "Y = 2"),
        # Outer statement spanning boundary (function body)
        (
            "def outer():\n# EVOLVE-BLOCK-START\n    return 1\n# EVOLVE-BLOCK-END\n",
            "    return 2",
        ),
        # Multiline string spanning boundary
        (
            'DOC = """\n# EVOLVE-BLOCK-START\nhi\n# EVOLVE-BLOCK-END\n"""\n',
            "bye",
        ),
        # Proposed content injecting extra marker
        (
            _make_py_file("X = 1"),
            "X = 2\n# EVOLVE-BLOCK-END\nimport os",
        ),
        # Syntax error in proposed content
        (
            _make_py_file("X = 1"),
            "def broken(:\n    pass",
        ),
    ],
)
def test_patch_engine_py_boundary_and_syntax_invariants(
    tmp_path: Path,
    file_content: str,
    new_body: str,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    island = _init_git_island(tmp_path / "island", {rel: file_content})
    head_before = _git(island, "rev-parse", "HEAD")

    engine = PatchEngine()
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(target_file=rel, evolve_block_content=new_body, rationale="bad"),
            [rel],
        )

    assert (island / rel).read_text(encoding="utf-8") == file_content
    assert _git(island, "rev-parse", "HEAD") == head_before
    assert _git(island, "status", "--porcelain") == ""


def test_patch_engine_py_valid_patch_and_allowed_constructs(tmp_path: Path) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    prefix = '"""Prefix."""\n\nFROZEN_TOP = "keep_top"\n'
    suffix = '\nFROZEN_BOTTOM = "keep_bottom"\n'
    original = _make_py_file("BASE = 1", prefix=prefix, suffix=suffix)
    island = _init_git_island(tmp_path / "island", {rel: original})
    head_before = _git(island, "rev-parse", "HEAD")

    valid_body = "\n".join(
        [
            "import math",
            "from collections import defaultdict",
            "import numpy as np",
            "import torch.nn as nn",
            "",
            "class CustomBlock(nn.Module):",
            "    def __init__(self, _unused_dim: int) -> None:",
            "        super().__init__()",
            "        self.items = defaultdict(int)",
            "",
            "    def __call__(self, x: object) -> object:",
            "        _ = type(x)",
            '        if hasattr(x, "weight"):',
            '            return getattr(x, "weight", None)',
            "        return math.isfinite(1.0) and np is not None",
            "",
            "    def __len__(self) -> int:",
            "        return len(self.items)",
            "",
            "    def __getitem__(self, idx: int) -> int:",
            "        return self.items[idx]",
            "",
            "    def __repr__(self) -> str:",
            '        return "CustomBlock()"',
        ]
    )

    engine = PatchEngine()
    result = engine.apply_patch(
        island,
        FileEditProposal(target_file=rel, evolve_block_content=valid_body, rationale="valid"),
        [rel],
    )

    assert isinstance(result, PatchApplyResult)
    assert result.applied is True
    assert result.target_file == rel
    assert result.new_commit_hash is not None
    assert len(result.new_commit_hash) == 40
    assert result.new_commit_hash != head_before
    assert _git(island, "rev-parse", "HEAD") == result.new_commit_hash
    assert _git(island, "status", "--porcelain") == ""

    updated = (island / rel).read_text(encoding="utf-8")
    assert updated.startswith(f"{prefix}# EVOLVE-BLOCK-START\n")
    assert updated.endswith(f"\n# EVOLVE-BLOCK-END\n{suffix}")
    assert valid_body in updated


@pytest.mark.parametrize(
    "bad_import",
    [
        "import os",
        "import sys",
        "import subprocess",
        "import pathlib",
        "import io",
        "import importlib",
        "import pickle",
        "import onnx",
        "from os import path",
        "from math import *",
        "from .local_harness import FROZEN_BEFORE",
        "import math as _m",
        "import math as os",
        "from torch import hub",
        "from torch.utils import data",
    ],
)
def test_patch_engine_py_blocks_forbidden_imports(tmp_path: Path, bad_import: str) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    original = _make_py_file("X = 1")
    island = _init_git_island(tmp_path / "island", {rel: original})

    engine = PatchEngine()
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(target_file=rel, evolve_block_content=bad_import, rationale="import"),
            [rel],
        )

    assert (island / rel).read_text(encoding="utf-8") == original
    assert _git(island, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    "bad_code",
    [
        "def f(x):\n    return x._hidden",
        "def f(x):\n    return x.__class__",
        "class BadChild:\n    def __init__(self):\n        super(BadChild, self).__init__()",
        "_private_var = 1",
        'eval("1 + 1")',
        'exec("x = 1")',
        'open("secret.txt")',
        'compile("1", "", "eval")',
        '__import__("os")',
        "globals()",
        "locals()",
        "vars()",
        "dir()",
        'setattr(object, "x", 1)',
        'delattr(object, "x")',
        'type("Dyn", (), {})',
        "FN = type",
        "type(x=1)",
        'getattr(object, "_secret")',
        'getattr(object, "__dict__")',
        'getattr(object, "system")',
        'def f(x, k):\n    return getattr(x, k)',
        'hasattr(object, "_priv")',
        'getattr(object, "x", default=None)',
        'def f(d):\n    return d["__globals__"]',
        'def f(x):\n    x.save("a.pt")',
        'def f(x):\n    x.load("a.pt")',
        'def f(x):\n    x.dump("a.pkl")',
        'def f(x):\n    x.tofile("a.bin")',
        'def f(x):\n    x.export_chrome_trace("t.json")',
        "def f(x):\n    return x.mro()",
        'def f(x):\n    return "{}".format(x)',
        "def f(x):\n    return x.f_globals",
        "class Bad:\n    def __del__(self):\n        pass",
        "class Bad:\n    def __getattr__(self, name):\n        return None",
        "def f():\n    global FROZEN_BEFORE\n    FROZEN_BEFORE = 2",
        "def outer():\n    x = 1\n    def inner():\n        nonlocal x\n        x = 2",
        "def f(x):\n    del x",
        "async def f():\n    return 1",
    ],
)
def test_patch_engine_py_blocks_forbidden_ast_and_reflection(
    tmp_path: Path,
    bad_code: str,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    original = _make_py_file("X = 1")
    island = _init_git_island(tmp_path / "island", {rel: original})

    engine = PatchEngine()
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(target_file=rel, evolve_block_content=bad_code, rationale="ast"),
            [rel],
        )

    assert (island / rel).read_text(encoding="utf-8") == original
    assert _git(island, "status", "--porcelain") == ""


def test_patch_engine_md_validation_and_commit(tmp_path: Path) -> None:
    rel = "tracks/track_a_llm/local_prompt.md"
    original = _make_md_file("Initial reasoning instructions.")
    island = _init_git_island(tmp_path / "island", {rel: original})
    engine = PatchEngine()

    # Valid commit
    res = engine.apply_patch(
        island,
        FileEditProposal(
            target_file=rel,
            evolve_block_content="Verify units and intermediate equations before answering.",
            rationale="improve prompt",
        ),
        [rel],
    )
    assert res.applied is True
    assert res.new_commit_hash is not None
    updated = (island / rel).read_text(encoding="utf-8")
    assert updated.startswith("# Frozen Prompt Header\n\n<!-- EVOLVE-BLOCK-START -->\n")
    assert updated.endswith("\n<!-- EVOLVE-BLOCK-END -->\n\n## Frozen Prompt Footer\n")
    assert "Verify units and intermediate equations" in updated

    # Dynamic secret/PII/host-path counterexamples + structural violations
    dyn_secret = "sk" + "-proj-" + ("A" * 24)
    dyn_host_path = "/" + "Users" + "/alice/private.txt"
    dyn_private_ip = "192." + "168.1.42"
    dyn_email = "alice" + "@private-corp.org"

    invalid_bodies = [
        "",
        "   \n\t  ",
        "x" * 300_000,
        "bad\ud800surrogate",
        "Inject <!-- EVOLVE-BLOCK-END --> early",
        f"Leak {dyn_secret}",
        f"Read {dyn_host_path}",
        f"Connect {dyn_private_ip}",
        f"Contact {dyn_email}",
    ]
    for bad_body in invalid_bodies:
        with pytest.raises(PatchValidationError):
            engine.apply_patch(
                island,
                FileEditProposal(
                    target_file=rel,
                    evolve_block_content=bad_body,
                    rationale="invalid md",
                ),
                [rel],
            )
        assert (island / rel).read_text(encoding="utf-8") == updated
        assert _git(island, "status", "--porcelain") == ""

    # Missing markers in target markdown file
    no_marker_rel = "tracks/track_a_llm/no_marker.md"
    (island / no_marker_rel).write_text("# No markers\n", encoding="utf-8")
    _git(island, "add", no_marker_rel)
    _git(island, "commit", "-m", "add markerless md")
    with pytest.raises(PatchValidationError):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file=no_marker_rel,
                evolve_block_content="Hello",
                rationale="missing markers",
            ),
            [no_marker_rel],
        )


# ---------------------------------------------------------------------------
# 2. IslandRatchet (M10) tests
# ---------------------------------------------------------------------------


def test_island_ratchet_protocol_bootstrap_mirror_and_idempotency(tmp_path: Path) -> None:
    source_repo = _build_source_repo(tmp_path / "source_repo")
    workspace_root = tmp_path / "workspace"

    ratchet = IslandRatchet(workspace_root=workspace_root, source_repo_root=source_repo)
    assert isinstance(ratchet, IslandRatchetProtocol)

    bootstrap_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a", "ood_bench_llm"])
    assert len(bootstrap_sha) == 40

    track_repo = workspace_root / "track_a" / "track_repo"
    assert track_repo.is_dir()
    assert _git(track_repo, "rev-parse", "--abbrev-ref", "HEAD") == "bootstrap"
    assert _git(track_repo, "rev-parse", "HEAD") == bootstrap_sha
    email = _git(track_repo, "config", "user.email")
    assert email.endswith(("@users.noreply.github.com", "@example.com", ".invalid"))

    # Mirrors tracks/__init__.py + tracks/track_a_llm/** only
    assert (track_repo / "tracks" / "__init__.py").is_file()
    assert (track_repo / "tracks" / "track_a_llm" / "local_harness.py").is_file()
    assert not (track_repo / "tracks" / "track_b_vision").exists()
    assert not (track_repo / "eval_readonly").exists()

    # Initialized detached frontier refs point to bootstrap
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a") == bootstrap_sha
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ood_bench_llm") == bootstrap_sha

    # Idempotent reopen with an additional benchmark preserves existing commit
    bootstrap_again = ratchet.init_or_open(
        TrackId.TRACK_A,
        ["ci_mock_a", "ood_bench_llm", "lineage_bench_llm"],
    )
    assert bootstrap_again == bootstrap_sha
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "lineage_bench_llm") == bootstrap_sha


def test_island_ratchet_frontier_isolation_and_bootstrap_immutability(tmp_path: Path) -> None:
    source_repo = _build_source_repo(tmp_path / "source_repo")
    workspace_root = tmp_path / "workspace"
    ratchet = IslandRatchet(workspace_root=workspace_root, source_repo_root=source_repo)
    bootstrap_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a", "ood_bench_llm"])

    island_dir = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    patch_res = PatchEngine().apply_patch(
        island_dir,
        FileEditProposal(
            target_file="tracks/track_a_llm/local_harness.py",
            evolve_block_content="def score_boost(x: float) -> float:\n    return x + 0.5",
            rationale="advance ci_mock_a",
        ),
        ["tracks/track_a_llm/local_harness.py"],
    )
    assert patch_res.new_commit_hash is not None

    ratchet.advance_frontier(TrackId.TRACK_A, "ci_mock_a", patch_res.new_commit_hash)

    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a") == patch_res.new_commit_hash
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ood_bench_llm") == bootstrap_sha
    track_repo = workspace_root / "track_a" / "track_repo"
    assert _git(track_repo, "rev-parse", "bootstrap") == bootstrap_sha


def test_island_ratchet_worktrees_and_ab_cleanup(tmp_path: Path) -> None:
    source_repo = _build_source_repo(tmp_path / "source_repo")
    workspace_root = tmp_path / "workspace"
    ratchet = IslandRatchet(workspace_root=workspace_root, source_repo_root=source_repo)
    bootstrap_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a"])

    island_dir = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    assert island_dir == workspace_root / "track_a" / "islands" / "island-ci_mock_a-0"
    assert _git(island_dir, "rev-parse", "HEAD") == bootstrap_sha

    base_dir, cand_dir = ratchet.prepare_ab_worktrees(TrackId.TRACK_A, 3, bootstrap_sha)
    assert base_dir == workspace_root / "track_a" / "islands" / "ab-base-r3"
    assert cand_dir == workspace_root / "track_a" / "islands" / "ab-cand-r3"
    assert _git(base_dir, "rev-parse", "HEAD") == bootstrap_sha
    assert _git(cand_dir, "rev-parse", "HEAD") == bootstrap_sha

    ratchet.cleanup_ab_worktrees(TrackId.TRACK_A, 3)
    assert not base_dir.exists()
    assert not cand_dir.exists()

    track_repo = workspace_root / "track_a" / "track_repo"
    worktree_list = _git(track_repo, "worktree", "list", "--porcelain")
    assert "ab-base-r3" not in worktree_list
    assert "ab-cand-r3" not in worktree_list
    branches = _git(track_repo, "branch", "--list", "ab-*-r3")
    assert branches == ""

    # Idempotent repeat cleanup
    ratchet.cleanup_ab_worktrees(TrackId.TRACK_A, 3)


def test_island_ratchet_reconcile_islands_resets_and_cleans(tmp_path: Path) -> None:
    source_repo = _build_source_repo(tmp_path / "source_repo")
    workspace_root = tmp_path / "workspace"
    ratchet = IslandRatchet(workspace_root=workspace_root, source_repo_root=source_repo)
    bootstrap_sha = ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a"])

    island_dir = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    PatchEngine().apply_patch(
        island_dir,
        FileEditProposal(
            target_file="tracks/track_a_llm/local_harness.py",
            evolve_block_content="def score_boost(x: float) -> float:\n    return x + 1.0",
            rationale="move ahead of target",
        ),
        ["tracks/track_a_llm/local_harness.py"],
    )
    tracked_file = island_dir / "tracks" / "track_a_llm" / "local_harness.py"
    tracked_file.write_text("# dirty uncommitted edit\n", encoding="utf-8")
    untracked_file = island_dir / "untracked_junk.txt"
    untracked_file.write_text("junk\n", encoding="utf-8")

    ratchet.reconcile_islands(TrackId.TRACK_A, "ci_mock_a", {"0": bootstrap_sha})

    assert _git(island_dir, "rev-parse", "HEAD") == bootstrap_sha
    assert not untracked_file.exists()
    assert "return x + 0.1" in tracked_file.read_text(encoding="utf-8")
    assert _git(island_dir, "status", "--porcelain") == ""


# ---------------------------------------------------------------------------
# 3. OrchestratorScheduler (M8) tests
# ---------------------------------------------------------------------------


def _build_scheduler(
    tmp_path: Path,
    *,
    status: RunStatus = "IDLE",
    pending_revision_id: int | None = None,
    ab_benchmark_id: str | None = None,
    anchor_code_commit: str | None = None,
    scores: Sequence[tuple[float, bool]] = ((0.75, True),),
    bad_patch: bool = False,
    with_retriever: bool = True,
    fail_on_verify_call: int | None = None,
) -> tuple[
    OrchestratorScheduler,
    Path,
    IslandRatchet,
    FakeLedger,
    FakeSandboxRunner,
    FakeJudgeAdapter,
    FakePlanner,
    FakeHarnessRegistry,
    FakeKnowledgeRetriever | None,
]:
    source_repo = _build_source_repo(tmp_path / "source_repo")
    workspace_root = tmp_path / "workspace"
    config = _make_system_config(workspace_root)
    schedule = _make_track_a_schedule()
    benchmarks = _make_benchmarks()

    ratchet = IslandRatchet(workspace_root=workspace_root, source_repo_root=source_repo)
    ratchet.init_or_open(TrackId.TRACK_A, ["ci_mock_a", "ood_bench_llm"])

    state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status=status,
        active_harness_commit=_HARNESS_ACTIVE,
        pending_revision_id=pending_revision_id,
        ab_benchmark_id=ab_benchmark_id,
        base_harness_commit=_HARNESS_BASE if status == "PENDING_AB_EVAL" else None,
        cand_harness_commit=_HARNESS_CAND if status == "PENDING_AB_EVAL" else None,
        anchor_code_commit=anchor_code_commit,
    )
    ledger = FakeLedger(state)
    sandbox = FakeSandboxRunner(tmp_path, fail_on_verify_call=fail_on_verify_call)
    judge = FakeJudgeAdapter(scores=scores)
    planner = FakePlanner(bad_patch=bad_patch)
    harness_registry = FakeHarnessRegistry()
    retriever = FakeKnowledgeRetriever() if with_retriever else None

    scheduler = OrchestratorScheduler(
        config=config,
        schedule=schedule,
        benchmarks=benchmarks,
        repo_root=source_repo,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=PatchEngine(),
        sandbox_runner=sandbox,
        judge_adapter=judge,
        planner=planner,
        harness_registry=harness_registry,
        retriever=retriever,
        mock=True,
    )
    assert isinstance(ledger, LedgerProtocol)
    assert isinstance(sandbox, SandboxRunnerProtocol)
    assert isinstance(judge, JudgeAdapterProtocol)
    assert isinstance(planner, PlannerProtocol)
    assert isinstance(harness_registry, HarnessRegistryProtocol)
    if retriever is not None:
        assert isinstance(retriever, KnowledgeRetrieverProtocol)

    return (
        scheduler,
        source_repo,
        ratchet,
        ledger,
        sandbox,
        judge,
        planner,
        harness_registry,
        retriever,
    )


def test_scheduler_protocol_conformance(tmp_path: Path) -> None:
    scheduler, *_ = _build_scheduler(tmp_path)
    assert isinstance(scheduler, SchedulerProtocol)


def test_scheduler_reconcile_on_startup_ledger_ssot_and_orphan_cleanup(tmp_path: Path) -> None:
    scheduler, _, ratchet, ledger, _, _, _, harness_registry, _ = _build_scheduler(tmp_path)
    bootstrap_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")

    island0 = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "0", bootstrap_sha)
    island1 = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "1", bootstrap_sha)

    patch_res = PatchEngine().apply_patch(
        island0,
        FileEditProposal(
            target_file="tracks/track_a_llm/local_harness.py",
            evolve_block_content="def score_boost(x: float) -> float:\n    return x + 0.3",
            rationale="commit for island 0",
        ),
        ["tracks/track_a_llm/local_harness.py"],
    )
    assert patch_res.new_commit_hash is not None
    commit_0 = patch_res.new_commit_hash

    # Ledger knows commit_0 for island "0" (and has 0 records for island "1")
    ledger.island_commits[(TrackId.TRACK_A, "ci_mock_a", "0")] = commit_0

    # Dirty both islands and leave orphan A/B worktrees from rev 99
    (island0 / "dirty0.txt").write_text("junk0\n", encoding="utf-8")
    (island1 / "dirty1.txt").write_text("junk1\n", encoding="utf-8")
    orphan_base, orphan_cand = ratchet.prepare_ab_worktrees(TrackId.TRACK_A, 99, bootstrap_sha)

    scheduler.reconcile_on_startup(TrackId.TRACK_A, "ci_mock_a")

    assert _git(island0, "rev-parse", "HEAD") == commit_0
    assert not (island0 / "dirty0.txt").exists()
    # Island 1 falls back to frontier-<benchmark_id>
    assert _git(island1, "rev-parse", "HEAD") == bootstrap_sha
    assert not (island1 / "dirty1.txt").exists()
    # Orphan A/B worktrees removed
    assert not orphan_base.exists()
    assert not orphan_cand.exists()
    # Harness registry synced to active_harness_commit
    assert harness_registry.reconciled_refs == [(TrackId.TRACK_A, _HARNESS_ACTIVE)]


def test_scheduler_reconcile_on_startup_preserves_inflight_ab_at_anchor(tmp_path: Path) -> None:
    scheduler, _, ratchet, ledger, _, _, _, harness_registry, _ = _build_scheduler(tmp_path)
    bootstrap_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")

    ledger.fsm_state = FsmStateRecord(
        track_id=TrackId.TRACK_A,
        status="PENDING_AB_EVAL",
        active_harness_commit=_HARNESS_ACTIVE,
        pending_revision_id=7,
        ab_benchmark_id="ci_mock_a",
        base_harness_commit=_HARNESS_BASE,
        cand_harness_commit=_HARNESS_CAND,
        anchor_code_commit=bootstrap_sha,
    )

    ab_base, ab_cand = ratchet.prepare_ab_worktrees(TrackId.TRACK_A, 7, bootstrap_sha)
    (ab_base / "stale.txt").write_text("stale\n", encoding="utf-8")
    (ab_cand / "stale.txt").write_text("stale\n", encoding="utf-8")
    orphan_base, orphan_cand = ratchet.prepare_ab_worktrees(TrackId.TRACK_A, 8, bootstrap_sha)

    scheduler.reconcile_on_startup(TrackId.TRACK_A, "ci_mock_a")

    # Active rev 7 A/B worktrees kept and reset/cleaned to anchor_code_commit
    assert ab_base.exists()
    assert ab_cand.exists()
    assert _git(ab_base, "rev-parse", "HEAD") == bootstrap_sha
    assert _git(ab_cand, "rev-parse", "HEAD") == bootstrap_sha
    assert not (ab_base / "stale.txt").exists()
    assert not (ab_cand / "stale.txt").exists()
    # Unrelated rev 8 orphan A/B worktrees removed
    assert not orphan_base.exists()
    assert not orphan_cand.exists()
    assert harness_registry.reconciled_refs == [(TrackId.TRACK_A, _HARNESS_ACTIVE)]


def test_scheduler_run_cycle_manifest_cursor_retriever_and_frontier(tmp_path: Path) -> None:
    scheduler, _, ratchet, ledger, sandbox, judge, planner, harness_registry, retriever = (
        _build_scheduler(
            tmp_path,
            scores=((0.75, True), (0.90, True), (0.60, True), (0.95, True)),
            with_retriever=True,
        )
    )
    assert retriever is not None
    bootstrap_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")

    # Cycle 1: axis 0 (harness_prompt), score 0.75 -> advances frontier
    report1 = scheduler.run_cycle(TrackId.TRACK_A, "ci_mock_a", island_id="0")
    assert report1.valid is True
    assert report1.primary_score == 0.75
    assert sandbox.verify_calls == 2
    assert len(retriever.calls) == 1
    assert len(planner.seen_triplets[0]) == 1
    assert planner.seen_axes == ["harness_prompt"]
    assert harness_registry.loaded_refs == [(TrackId.TRACK_A, _HARNESS_ACTIVE)]
    assert (
        ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
        == report1.repro.code_commit_hash
    )
    assert report1.repro.code_commit_hash != bootstrap_sha
    # Second benchmark cursor remains untouched
    assert "ood_bench_llm" not in ledger.fsm_state.benchmark_axis_cursors

    # Cycle 2: axis 1 (data_train_arch), score 0.90 -> advances frontier
    report2 = scheduler.run_cycle(TrackId.TRACK_A, "ci_mock_a", island_id="0")
    assert report2.primary_score == 0.90
    assert planner.seen_axes == ["harness_prompt", "data_train_arch"]
    assert (
        ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
        == report2.repro.code_commit_hash
    )

    # Cycle 3: axis 2 (infra), score 0.60 (< 0.90) -> does NOT regress frontier
    report3 = scheduler.run_cycle(TrackId.TRACK_A, "ci_mock_a", island_id="0")
    assert report3.primary_score == 0.60
    assert planner.seen_axes == ["harness_prompt", "data_train_arch", "infra"]
    assert (
        ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
        == report2.repro.code_commit_hash
    )

    # Cycle 4: wraps back to axis 0 (harness_prompt), score 0.95 -> advances frontier
    report4 = scheduler.run_cycle(TrackId.TRACK_A, "ci_mock_a", island_id="0")
    assert report4.primary_score == 0.95
    assert planner.seen_axes == ["harness_prompt", "data_train_arch", "infra", "harness_prompt"]
    assert (
        ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
        == report4.repro.code_commit_hash
    )
    assert len(ledger.experiments) == 4


def test_scheduler_run_cycle_without_retriever_succeeds(tmp_path: Path) -> None:
    scheduler, *_ , planner, _, _ = _build_scheduler(
        tmp_path,
        scores=((0.80, True),),
        with_retriever=False,
    )
    report = scheduler.run_cycle(TrackId.TRACK_A, "ci_mock_a")
    assert report.valid is True
    assert planner.seen_triplets[0] == []


def test_scheduler_run_cycle_failed_patch_records_invalid_without_sandbox(tmp_path: Path) -> None:
    scheduler, _, ratchet, ledger, sandbox, judge, *_ = _build_scheduler(
        tmp_path,
        bad_patch=True,
    )
    bootstrap_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")

    report = scheduler.run_cycle(TrackId.TRACK_A, "ci_mock_a", island_id="0")

    assert report.valid is False
    assert len(sandbox.run_calls) == 0
    assert judge.calls == 0
    assert len(ledger.experiments) == 1
    recorded_report, recorded_axis, _ = ledger.experiments[0]
    assert recorded_report.valid is False
    assert recorded_axis == "harness_prompt"
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a") == bootstrap_sha


def test_scheduler_run_cycle_ab_arm_does_not_advance_frontier(tmp_path: Path) -> None:
    scheduler, _, ratchet, ledger, _, _, _, harness_registry, _ = _build_scheduler(
        tmp_path,
        status="PENDING_AB_EVAL",
        pending_revision_id=5,
        ab_benchmark_id="ci_mock_a",
        scores=((0.99, True),),
    )
    bootstrap_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    ledger.fsm_state = ledger.fsm_state.model_copy(update={"anchor_code_commit": bootstrap_sha})

    report = scheduler.run_cycle(
        TrackId.TRACK_A,
        "ci_mock_a",
        island_id="ab-cand-r5",
        ab_arm="cand",
        meta_revision_id=5,
    )

    assert report.valid is True
    assert report.ab_arm == "cand"
    assert report.meta_revision_id == 5
    assert harness_registry.loaded_refs == [(TrackId.TRACK_A, _HARNESS_CAND)]
    assert len(ledger.experiments) == 1
    assert ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a") == bootstrap_sha


def test_scheduler_run_cycle_fails_closed_on_manifest_tamper(tmp_path: Path) -> None:
    # Pre-trial manifest failure
    scheduler_pre, _, ratchet_pre, ledger_pre, sandbox_pre, _, planner_pre, _, _ = (
        _build_scheduler(tmp_path / "pre", fail_on_verify_call=1)
    )
    with pytest.raises(IntegrityViolationError):
        scheduler_pre.run_cycle(TrackId.TRACK_A, "ci_mock_a")
    assert len(planner_pre.seen_axes) == 0
    assert len(sandbox_pre.run_calls) == 0
    assert len(ledger_pre.experiments) == 0
    assert ratchet_pre is not None

    # Post-trial manifest failure
    scheduler_post, _, ratchet_post, _, _, _, _, _, _ = _build_scheduler(
        tmp_path / "post", fail_on_verify_call=2
    )
    bootstrap_sha = ratchet_post.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    with pytest.raises(IntegrityViolationError):
        scheduler_post.run_cycle(TrackId.TRACK_A, "ci_mock_a")
    assert ratchet_post.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a") == bootstrap_sha


def test_batch2_patch_engine_nfkc_and_scheduler_track_mismatch(tmp_path: Path) -> None:
    """Verify Batch 2: NFKC Unicode RCE guard & scheduler track-benchmark alignment."""
    scheduler, _, ratchet, *_ = _build_scheduler(tmp_path / "sched")
    base_sha = ratchet.get_frontier_commit(TrackId.TRACK_A, "ci_mock_a")
    wt = ratchet.prepare_island(TrackId.TRACK_A, "ci_mock_a", "island-0", base_sha)

    engine = PatchEngine()
    # Fullwidth "eval" normalizes to "eval" under PEP 3131 NFKC
    fullwidth_eval = "\uff45\uff56\uff41\uff4c('1')"
    proposal = FileEditProposal(
        target_file="tracks/track_a_llm/local_harness.py",
        evolve_block_content=f"X = {fullwidth_eval}\n",
        rationale="NFKC escape attempt",
    )
    with pytest.raises(PatchValidationError):
        engine.apply_patch(wt, proposal, allowed_files=["tracks/track_a_llm/local_harness.py"])

    with pytest.raises(ValueError, match="belongs to"):
        scheduler.run_cycle(TrackId.TRACK_B, "ci_mock_a")
