"""End-to-end integration tests verifying all 4 closed loops (L1-L4) and CLI/scripts."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from src.contracts.exceptions import (
    CloudEgressPrivacyError,
    MetaCooldownActiveError,
    ReadOnlyViolationError,
)
from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    BenchmarkSpec,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
)
from src.contracts.schemas.eval_report import EvalReport, ExperimentRecord, HardwareTelemetry
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import (
    EvolutionHypothesis,
    FailureSliceSummary,
    FileEditProposal,
)
from src.contracts.schemas.meta_review import HarnessRevisionProposal
from src.knowledge_engine.retriever import KnowledgeRetriever
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import PY_END_MARKER, PY_START_MARKER, PatchEngine
from src.orchestrator.scheduler import OrchestratorScheduler
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.outer.planner import CloudPlanner
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger, format_pareto_dashboard
from src.runtime.sandbox_runner import SandboxRunner

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _workspace_snapshot() -> list[str]:
    ws = _REPO_ROOT / "workspace"
    if not ws.exists():
        return []
    entries: list[str] = []
    for path in sorted(ws.rglob("*")):
        rel = path.relative_to(ws).as_posix()
        stat = path.stat()
        entries.append(f"{rel}:{stat.st_size}:{stat.st_mtime_ns}")
    return entries


def _build_isolated_repo(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    tmp_repo = tmp_path / "repo"
    tmp_workspace = tmp_path / "workspace"
    ledger_db = tmp_path / "ledger.sqlite"
    knowledge_db = tmp_workspace / "knowledge.sqlite"

    tmp_repo.mkdir(parents=True, exist_ok=True)
    tmp_workspace.mkdir(parents=True, exist_ok=True)

    ignore_cache = shutil.ignore_patterns("__pycache__", "*.pyc")
    for subdir in ("configs", "eval_readonly", "tracks", "harnesses", "knowledge"):
        shutil.copytree(_REPO_ROOT / subdir, tmp_repo / subdir, ignore=ignore_cache)

    system_yaml_path = tmp_repo / "configs" / "system.yaml"
    system_data = yaml.safe_load(system_yaml_path.read_text(encoding="utf-8"))
    assert isinstance(system_data, dict)
    system_data["workspace_root"] = str(tmp_workspace)
    system_data["ledger_db_path"] = str(ledger_db)
    system_yaml_path.write_text(
        yaml.safe_dump(system_data, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    return tmp_repo, tmp_workspace, ledger_db, knowledge_db


def _assert_valid_repro_quadruple(exp: ExperimentRecord) -> None:
    assert _HEX40_RE.fullmatch(exp.code_commit_hash), (
        f"Invalid code_commit_hash: {exp.code_commit_hash!r}"
    )
    assert _HEX40_RE.fullmatch(exp.harness_commit_hash), (
        f"Invalid harness_commit_hash: {exp.harness_commit_hash!r}"
    )
    assert _HEX64_RE.fullmatch(exp.eval_manifest_sha256), (
        f"Invalid eval_manifest_sha256: {exp.eval_manifest_sha256!r}"
    )
    assert _HEX64_RE.fullmatch(exp.config_sha256), f"Invalid config_sha256: {exp.config_sha256!r}"


def _extract_py_evolve_body(source: str) -> str:
    lines = source.splitlines(keepends=True)
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == PY_START_MARKER:
            start_idx = idx
        elif stripped == PY_END_MARKER:
            end_idx = idx
    assert start_idx is not None and end_idx is not None and start_idx < end_idx
    return "".join(lines[start_idx : end_idx - 1])


class _HyphenBucketInjectingJudge:
    """Delegate JudgeAdapter injecting hyphenated error buckets on specified rounds."""

    def __init__(
        self,
        inner: JudgeAdapter,
        injected_buckets_by_bench: Mapping[str, dict[str, int]],
    ) -> None:
        self._inner = inner
        self._injected = dict(injected_buckets_by_bench)
        self._calls: dict[str, int] = {}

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
        report = self._inner.evaluate(
            benchmark=benchmark,
            predictions_path=predictions_path,
            telemetry=telemetry,
            repro=repro,
            island_id=island_id,
            judge_module=judge_module,
        )
        call_num = self._calls.get(benchmark.benchmark_id, 0) + 1
        self._calls[benchmark.benchmark_id] = call_num
        if call_num == 1 and benchmark.benchmark_id in self._injected:
            merged_buckets = dict(report.error_buckets)
            merged_buckets.update(self._injected[benchmark.benchmark_id])
            return report.model_copy(update={"error_buckets": merged_buckets})
        return report


class _ControlledAbPlanner:
    """Planner reading harness directives and emitting deterministic A/B trial mutations."""

    def __init__(self, *, force_invalid_on_cand_trial: int | None = None) -> None:
        self._force_invalid_on_cand_trial = force_invalid_on_cand_trial
        self._cand_calls = 0
        self._base_calls = 0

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
        _ = (slice_summary, retrieved_triplets)
        assert "tracks/track_a_llm/local_harness.py" in allowed_files
        target_file = "tracks/track_a_llm/local_harness.py"
        harness_text = "\n".join(harness_files.values())

        if "MODE_CAND_GOOD" in harness_text:
            self._cand_calls += 1
            if (
                self._force_invalid_on_cand_trial is not None
                and self._cand_calls == self._force_invalid_on_cand_trial
            ):
                return EvolutionHypothesis(
                    hypothesis_id=f"hyp-invalid-{self._cand_calls}",
                    track_id=track_id,
                    benchmark_id=benchmark_id,
                    axis_id=axis_id,
                    parent_commit=parent_commit,
                    summary="Intentional invalid AST trial for A/B failure accounting",
                    expected_primary_delta=0.0,
                    edit=FileEditProposal(
                        target_file=target_file,
                        evolve_block_content="import os\nBAD = 1\n",
                        rationale="Intentionally trigger PatchValidationError",
                    ),
                )
            good_seq = ("0.652", "0.655", "0.658")
            ratio = good_seq[(self._cand_calls - 1) % len(good_seq)]
        else:
            self._base_calls += 1
            base_seq = ("0.58", "0.59", "0.60")
            ratio = base_seq[(self._base_calls - 1) % len(base_seq)]

        body = _extract_py_evolve_body(file_contents[target_file])
        mutated = re.sub(
            r"DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = [0-9.]+",
            f"DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = {ratio}",
            body,
        )
        return EvolutionHypothesis(
            hypothesis_id=f"hyp-ab-{ratio}",
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis_id,
            parent_commit=parent_commit,
            summary=f"Set token budget ratio to {ratio}",
            expected_primary_delta=0.1,
            edit=FileEditProposal(
                target_file=target_file,
                evolve_block_content=mutated,
                rationale=f"Deterministic A/B trial ratio={ratio}",
            ),
        )


def test_l1_ingest_drop_post_cutoff_and_dual_layer_baselines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L1: Verify fail-closed & --drop-post-cutoff ingest and all 4 dual-layer baselines."""
    ws_before = _workspace_snapshot()
    tmp_repo, _, ledger_db, knowledge_db = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()

    fail_ingest = runner.invoke(cli_mod.app, ["ingest", "--repo-root", str(tmp_repo)])
    assert fail_ingest.exit_code != 0, "Default rsi ingest must fail closed on post-cutoff seeds"

    ok_ingest = runner.invoke(
        cli_mod.app,
        ["ingest", "--drop-post-cutoff", "--repo-root", str(tmp_repo)],
    )
    assert ok_ingest.exit_code == 0, f"rsi ingest --drop-post-cutoff failed: {ok_ingest.output}"
    assert "quarantined_post_cutoff=4" in ok_ingest.output
    assert knowledge_db.is_file()

    with sqlite3.connect(knowledge_db) as kconn:
        indexed_ids = {
            str(row[0])
            for row in kconn.execute("SELECT triplet_id FROM evolution_triplets;").fetchall()
        }
        fts_ids = {
            str(row[0])
            for row in kconn.execute("SELECT triplet_id FROM evolution_triplets_fts;").fetchall()
        }
    expected_pre = {
        "llm_t1_tool_retry",
        "llm_t2_paged_kv",
        "llm_t3_quant_sink",
        "vis_t1_copy_paste",
        "vis_t2_bifpn_neck",
        "vis_t3_int8_softnms",
    }
    expected_post = {"llm_t4_post_cutoff_future", "vis_t4_post_cutoff_future"}
    assert expected_pre <= indexed_ids
    assert expected_pre <= fts_ids
    assert indexed_ids.isdisjoint(expected_post)
    assert fts_ids.isdisjoint(expected_post)

    combos = (
        ("track_a", "ood_bench_llm"),
        ("track_a", "lineage_bench_llm"),
        ("track_b", "ood_bench_vision"),
        ("track_b", "lineage_bench_vision"),
    )
    for track_str, bench_id in combos:
        res = runner.invoke(
            cli_mod.app,
            [
                "baseline",
                "--track",
                track_str,
                "--benchmark",
                bench_id,
                "--mock",
                "--repo-root",
                str(tmp_repo),
            ],
        )
        assert res.exit_code == 0, f"rsi baseline failed for {track_str}/{bench_id}: {res.output}"
        payload = json.loads(res.output.strip())
        assert payload["track_id"] == track_str
        assert payload["benchmark_id"] == bench_id
        assert payload["valid"] is True

    with sqlite3.connect(ledger_db) as lconn:
        rows = lconn.execute(
            """
            SELECT track_id, benchmark_id, valid, eval_manifest_sha256, config_sha256,
                   code_commit_hash, harness_commit_hash, primary_score
            FROM baselines
            ORDER BY baseline_id ASC;
            """
        ).fetchall()
    assert len(rows) == 4
    seen_pairs: set[tuple[str, str]] = set()
    for row in rows:
        track_val, bench_val, valid_int, manifest_sha, config_sha, code_sha, harn_sha, score = row
        seen_pairs.add((str(track_val), str(bench_val)))
        assert int(valid_int) == 1
        assert _HEX64_RE.fullmatch(str(manifest_sha))
        assert _HEX64_RE.fullmatch(str(config_sha))
        assert _HEX40_RE.fullmatch(str(code_sha))
        assert _HEX40_RE.fullmatch(str(harn_sha))
        assert 0.0 <= float(score) <= 1.0
    assert seen_pairs == set(combos)
    assert _workspace_snapshot() == ws_before


def test_l2_dual_track_ratchet_isolation_and_crash_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L2: >=6 rounds ratchet, 2-phase isolation, expected-root, mock sensitivity, crash heal."""
    ws_before = _workspace_snapshot()
    tmp_repo, tmp_workspace, ledger_db, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()

    assert runner.invoke(
        cli_mod.app, ["ingest", "--drop-post-cutoff", "--repo-root", str(tmp_repo)]
    ).exit_code == 0
    for track_str, bench_id in (
        ("track_a", "ood_bench_llm"),
        ("track_a", "lineage_bench_llm"),
        ("track_b", "ood_bench_vision"),
        ("track_b", "lineage_bench_vision"),
    ):
        assert (
            runner.invoke(
                cli_mod.app,
                [
                    "baseline",
                    "--track",
                    track_str,
                    "--benchmark",
                    bench_id,
                    "--mock",
                    "--repo-root",
                    str(tmp_repo),
                ],
            ).exit_code
            == 0
        )

    # 2 + 1 + 2 + 1 = 6 rounds across Track A & Track B over Layer A & Layer B
    assert (
        runner.invoke(
            cli_mod.app,
            [
                "run",
                "--track",
                "track_a",
                "--benchmark",
                "ood_bench_llm",
                "--rounds",
                "2",
                "--mock",
                "--repo-root",
                str(tmp_repo),
            ],
        ).exit_code
        == 0
    )
    ledger = SqliteLedger(ledger_db)
    fsm_a_after_ood = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_a_after_ood.benchmark_axis_cursors == {"ood_bench_llm": 2}
    frontier_a_before = _git(
        tmp_workspace / "track_a" / "track_repo",
        "rev-parse",
        "refs/heads/frontier-ood_bench_llm",
    )

    assert (
        runner.invoke(
            cli_mod.app,
            [
                "run",
                "--track",
                "track_a",
                "--benchmark",
                "lineage_bench_llm",
                "--rounds",
                "1",
                "--mock",
                "--repo-root",
                str(tmp_repo),
            ],
        ).exit_code
        == 0
    )
    fsm_a_after_lin = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_a_after_lin.benchmark_axis_cursors == {
        "ood_bench_llm": 2,
        "lineage_bench_llm": 1,
    }

    assert (
        runner.invoke(
            cli_mod.app,
            [
                "run",
                "--track",
                "track_b",
                "--benchmark",
                "ood_bench_vision",
                "--rounds",
                "2",
                "--mock",
                "--repo-root",
                str(tmp_repo),
            ],
        ).exit_code
        == 0
    )
    fsm_b_after_ood = ledger.get_fsm_state(TrackId.TRACK_B)
    assert fsm_b_after_ood.benchmark_axis_cursors == {"ood_bench_vision": 2}
    frontier_b_before = _git(
        tmp_workspace / "track_b" / "track_repo",
        "rev-parse",
        "refs/heads/frontier-ood_bench_vision",
    )

    assert (
        runner.invoke(
            cli_mod.app,
            [
                "run",
                "--track",
                "track_b",
                "--benchmark",
                "lineage_bench_vision",
                "--rounds",
                "1",
                "--mock",
                "--repo-root",
                str(tmp_repo),
            ],
        ).exit_code
        == 0
    )
    fsm_b_after_lin = ledger.get_fsm_state(TrackId.TRACK_B)
    assert fsm_b_after_lin.benchmark_axis_cursors == {
        "ood_bench_vision": 2,
        "lineage_bench_vision": 1,
    }

    experiments = ledger.list_experiments()
    assert len(experiments) == 6
    for exp in experiments:
        assert exp.valid is True
        assert exp.vram_scope == "cpu_mock_zero"
        _assert_valid_repro_quadruple(exp)

    # Verify 2-phase prediction isolation on disk and via build_docker_command
    system_cfg = load_system_config(tmp_repo / "configs" / "system.yaml")
    benches = load_extrapolation_bench_config(tmp_repo / "configs" / "extrapolation_bench.yaml")
    sandbox = SandboxRunner(system_cfg)

    for track_dir in ("track_a", "track_b"):
        runs_root = tmp_workspace / track_dir / "runs"
        exp_run_dirs = [
            p
            for p in sorted(runs_root.iterdir())
            if p.is_dir() and not p.name.startswith("baseline")
        ]
        assert len(exp_run_dirs) >= 3
        for rdir in exp_run_dirs:
            assert (rdir / "phase1_out" / "artifact" / "manifest.json").is_file()
            assert not (rdir / "phase1_out" / "predictions.jsonl").exists()
            assert (rdir / "phase2_out" / "predictions.jsonl").is_file()
            assert (rdir / "m16_telemetry.json").is_file()

    with pytest.raises(ReadOnlyViolationError):
        sandbox.build_docker_command(
            phase="train",
            runner_module="tracks.track_a_llm.runner",
            workspace_worktree=tmp_repo,
            run_dir=tmp_path / "ro_probe",
            inputs_path=tmp_repo / benches.benchmarks["ood_bench_llm"].inputs_path,
            train_data=tmp_repo / "eval_readonly" / "datasets" / "ood_bench_llm_inputs.jsonl",
            mock=True,
        )
    with pytest.raises(ReadOnlyViolationError):
        sandbox.build_docker_command(
            phase="infer",
            runner_module="tracks.track_b_vision.runner",
            workspace_worktree=tmp_repo,
            run_dir=tmp_path / "ro_probe",
            inputs_path=tmp_repo / benches.benchmarks["ood_bench_vision"].truth_path,
            mock=True,
        )
    p1_cmd = sandbox.build_docker_command(
        phase="train",
        runner_module="tracks.track_a_llm.runner",
        workspace_worktree=tmp_repo,
        run_dir=tmp_path / "docker_probe",
        inputs_path=tmp_repo / benches.benchmarks["ood_bench_llm"].inputs_path,
        mock=True,
    )
    p2_cmd = sandbox.build_docker_command(
        phase="infer",
        runner_module="tracks.track_a_llm.runner",
        workspace_worktree=tmp_repo,
        run_dir=tmp_path / "docker_probe",
        inputs_path=tmp_repo / benches.benchmarks["ood_bench_llm"].inputs_path,
        mock=True,
    )
    assert "--read-only" in p1_cmd and "--network=none" in p1_cmd
    assert not any("/inputs" in tok or "_truth" in tok for tok in p1_cmd)
    assert any("/artifact:ro" in tok for tok in p2_cmd)
    assert not any("harnesses" in tok or "judges" in tok or "_truth" in tok for tok in p2_cmd)

    # Verify --expected-root anti-shadowing check for both tracks
    wrong_root = tmp_path / "wrong_root"
    wrong_root.mkdir(parents=True, exist_ok=True)
    for runner_mod in ("tracks.track_a_llm.runner", "tracks.track_b_vision.runner"):
        bad_proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                runner_mod,
                "--phase",
                "train",
                "--expected-root",
                str(wrong_root),
                "--artifact-out",
                str(tmp_path / "shadow_out"),
                "--mock",
            ],
            cwd=tmp_repo,
            env={"PYTHONPATH": str(tmp_repo), "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
        )
        assert bad_proc.returncode != 0
        assert "Anti-shadowing check failed" in bad_proc.stderr

    # Verify --mock sensitivity & determinism on both Track A & Track B
    for track_id, bench_id in (
        (TrackId.TRACK_A, "ood_bench_llm"),
        (TrackId.TRACK_B, "ood_bench_vision"),
    ):
        bench_spec = benches.benchmarks[bench_id]
        track_spec = system_cfg.tracks[track_id]
        island_dir = tmp_workspace / track_id.value / "islands" / f"island-{bench_id}-island-0"
        tel_m1, preds_m1 = sandbox.run_two_phase(
            runner_module=track_spec.runner_module,
            workspace_worktree=island_dir,
            run_dir=tmp_path / f"sens_{track_id.value}_m1",
            inputs_path=tmp_repo / bench_spec.inputs_path,
            mock=True,
        )
        tel_m2, preds_m2 = sandbox.run_two_phase(
            runner_module=track_spec.runner_module,
            workspace_worktree=island_dir,
            run_dir=tmp_path / f"sens_{track_id.value}_m2",
            inputs_path=tmp_repo / bench_spec.inputs_path,
            mock=True,
        )
        _, preds_nomock = sandbox.run_two_phase(
            runner_module=track_spec.runner_module,
            workspace_worktree=island_dir,
            run_dir=tmp_path / f"sens_{track_id.value}_nomock",
            inputs_path=tmp_repo / bench_spec.inputs_path,
            mock=False,
        )
        assert tel_m1.vram_scope == "cpu_mock_zero"
        assert tel_m2.vram_scope == "cpu_mock_zero"
        assert preds_m1.read_bytes() == preds_m2.read_bytes()
        assert preds_nomock.is_file()
        m_true = json.loads(
            (tmp_path / f"sens_{track_id.value}_m1" / "phase1_out" / "artifact" / "manifest.json")
            .read_text(encoding="utf-8")
        )
        m_false = json.loads(
            (
                tmp_path
                / f"sens_{track_id.value}_nomock"
                / "phase1_out"
                / "artifact"
                / "manifest.json"
            ).read_text(encoding="utf-8")
        )
        assert m_true["mock"] is True
        assert m_false["mock"] is False

    # Verify per-benchmark frontier isolation across Layer A and Layer B
    expected_before_frontiers = {
        TrackId.TRACK_A: frontier_a_before,
        TrackId.TRACK_B: frontier_b_before,
    }
    for track_id, bench_a, bench_b in (
        (TrackId.TRACK_A, "ood_bench_llm", "lineage_bench_llm"),
        (TrackId.TRACK_B, "ood_bench_vision", "lineage_bench_vision"),
    ):
        track_repo = tmp_workspace / track_id.value / "track_repo"
        bootstrap_sha = _git(track_repo, "rev-parse", "refs/heads/bootstrap")
        frontier_a = _git(track_repo, "rev-parse", f"refs/heads/frontier-{bench_a}")
        frontier_b = _git(track_repo, "rev-parse", f"refs/heads/frontier-{bench_b}")
        assert frontier_a == expected_before_frontiers[track_id]
        assert frontier_a != bootstrap_sha
        assert frontier_b != bootstrap_sha
        commits_a = {
            e.code_commit_hash
            for e in experiments
            if e.track_id == track_id and e.benchmark_id == bench_a
        }
        commits_b = {
            e.code_commit_hash
            for e in experiments
            if e.track_id == track_id and e.benchmark_id == bench_b
        }
        assert frontier_a in commits_a
        assert frontier_b in commits_b

    # Verify dual-repo crash recovery on BOTH Track A and Track B
    ratchet = IslandRatchet(tmp_workspace, tmp_repo)
    harness_registry = HarnessRegistry(tmp_workspace, tmp_repo)
    patch_engine = PatchEngine()
    judge = JudgeAdapter(system_cfg, repo_root=tmp_repo)
    pricing_cfg = load_pricing_config(tmp_repo / "configs" / "pricing.yaml")
    router = ApiRouter(system_cfg, pricing_cfg, ledger)

    for track_id, bench_id in (
        (TrackId.TRACK_A, "ood_bench_llm"),
        (TrackId.TRACK_B, "ood_bench_vision"),
    ):
        schedule = load_track_schedule_config(
            tmp_repo / system_cfg.tracks[track_id].schedule_path
        )
        scheduler = OrchestratorScheduler(
            config=system_cfg,
            schedule=schedule,
            benchmarks=benches,
            repo_root=tmp_repo,
            ledger=ledger,
            ratchet=ratchet,
            patch_engine=patch_engine,
            sandbox_runner=sandbox,
            judge_adapter=judge,
            planner=CloudPlanner(router, model="mock-coding"),
            harness_registry=harness_registry,
            mock=True,
        )
        track_repo = tmp_workspace / track_id.value / "track_repo"
        harness_repo = tmp_workspace / track_id.value / "harness_repo"
        island_dir = tmp_workspace / track_id.value / "islands" / f"island-{bench_id}-island-0"

        expected_island_sha = ledger.get_latest_island_commit(track_id, bench_id, "island-0")
        assert expected_island_sha is not None
        expected_active_harness = ledger.get_fsm_state(track_id).active_harness_commit

        # Corrupt track_repo, island worktree, orphan A/B worktrees, and harness_repo
        _git(track_repo, "checkout", "--detach", "bootstrap")
        (island_dir / "dirty_crash_artifact.txt").write_text("corrupt\n", encoding="utf-8")
        _git(island_dir, "commit", "--allow-empty", "-m", "crash moved island head")
        orphan_base, orphan_cand = ratchet.prepare_ab_worktrees(
            track_id, 999, expected_island_sha
        )
        assert orphan_base.is_dir() and orphan_cand.is_dir()

        _git(harness_repo, "commit", "--allow-empty", "-m", "crash moved harness active")
        bogus_harness = _git(harness_repo, "rev-parse", "HEAD")
        _git(harness_repo, "update-ref", "refs/heads/cand-r999", bogus_harness)

        scheduler.reconcile_on_startup(track_id, bench_id)

        assert _git(track_repo, "rev-parse", "--abbrev-ref", "HEAD") == "bootstrap"
        assert _git(island_dir, "rev-parse", "HEAD") == expected_island_sha
        assert _git(island_dir, "status", "--porcelain") == ""
        assert not orphan_base.exists() and not orphan_cand.exists()
        assert _git(harness_repo, "rev-parse", "refs/heads/active") == expected_active_harness
        cand_refs = _git(
            harness_repo, "for-each-ref", "--format=%(refname)", "refs/heads/cand-r*"
        )
        assert cand_refs == ""

    assert _workspace_snapshot() == ws_before


def test_l3_hyphenated_slice_fts5_to_m12_m14_zero_egress_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: Hyphenated FailureSliceSummary -> M7 FTS5 -> CloudPlanner -> M12/M14 effect."""
    ws_before = _workspace_snapshot()
    tmp_repo, tmp_workspace, ledger_db, knowledge_db = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    assert (
        CliRunner()
        .invoke(cli_mod.app, ["ingest", "--drop-post-cutoff", "--repo-root", str(tmp_repo)])
        .exit_code
        == 0
    )

    retriever = KnowledgeRetriever(knowledge_db)
    for tid, hyphen_query, expected_id in (
        (TrackId.TRACK_A, "tool-parse-error", "llm_t1_tool_retry"),
        (TrackId.TRACK_A, "quant-drop", "llm_t3_quant_sink"),
        (TrackId.TRACK_B, "small-object-miss", "vis_t1_copy_paste"),
    ):
        hits = retriever.retrieve_for_slice(hyphen_query, track_id=tid, limit=5)
        hit_ids = {t.triplet_id for t in hits}
        assert expected_id in hit_ids, f"{hyphen_query!r} missed {expected_id}: {hit_ids}"
        assert "llm_t4_post_cutoff_future" not in hit_ids
        assert "vis_t4_post_cutoff_future" not in hit_ids

    system_cfg = load_system_config(tmp_repo / "configs" / "system.yaml")
    pricing_cfg = load_pricing_config(tmp_repo / "configs" / "pricing.yaml")
    benches = load_extrapolation_bench_config(tmp_repo / "configs" / "extrapolation_bench.yaml")
    ledger = SqliteLedger(ledger_db)
    ratchet = IslandRatchet(tmp_workspace, tmp_repo)
    harness_registry = HarnessRegistry(tmp_workspace, tmp_repo)
    patch_engine = PatchEngine()
    sandbox = SandboxRunner(system_cfg)

    captured_requests: list[dict[str, object]] = []

    def _mock_http_handler(request: httpx.Request) -> httpx.Response:
        req_obj = json.loads(request.content.decode("utf-8"))
        user_msg = str(req_obj["messages"][1]["content"])
        ctx = json.loads(user_msg)
        captured_requests.append(ctx)

        track_val = str(ctx["track_id"])
        bench_val = str(ctx["benchmark_id"])
        axis_val = str(ctx["axis_id"])
        parent_val = str(ctx["parent_commit"])
        allowed = list(ctx["allowed_files"])
        file_contents = dict(ctx["file_contents"])
        triplets = list(ctx["retrieved_triplets"])
        cited = [str(t["triplet_id"]) for t in triplets[:2]]

        if axis_val == "data_train_arch":
            target = "tracks/track_a_llm/data_flywheel.py"
            body = _extract_py_evolve_body(file_contents[target])
            mutated = body.replace(
                "DEFAULT_HARD_CASE_UPSAMPLE: float = 0.60",
                "DEFAULT_HARD_CASE_UPSAMPLE: float = 0.91",
            ).replace(
                "DEFAULT_BUCKET_CAP_RATIO: float = 0.45",
                "DEFAULT_BUCKET_CAP_RATIO: float = 0.78",
            )
        elif axis_val == "data_augment":
            target = "tracks/track_b_vision/data_augment.py"
            body = _extract_py_evolve_body(file_contents[target])
            buckets = dict(ctx["slice_summary"]["error_buckets"])
            if "small-object-miss" in buckets:
                mutated = re.sub(
                    r"DEFAULT_SCALE_JITTER: float = [0-9.]+",
                    "DEFAULT_SCALE_JITTER: float = 0.85",
                    body,
                )
                mutated = re.sub(
                    r"DEFAULT_SMALL_OBJECT_OVERSAMPLE: float = [0-9.]+",
                    "DEFAULT_SMALL_OBJECT_OVERSAMPLE: float = 0.90",
                    mutated,
                )
            else:
                mutated = body.replace(
                    "DEFAULT_SCALE_JITTER: float = 0.25",
                    "DEFAULT_SCALE_JITTER: float = 0.30",
                )
        elif track_val == "track_a":
            target = "tracks/track_a_llm/local_harness.py"
            body = _extract_py_evolve_body(file_contents[target])
            mutated = body.replace(
                "DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = 0.65",
                "DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = 0.67",
            )
        else:
            target = allowed[0]
            body = _extract_py_evolve_body(file_contents[target])
            mutated = body.replace("0.20", "0.28")

        hyp_payload = {
            "hypothesis_id": f"hyp-l3-{track_val}-{axis_val}",
            "track_id": track_val,
            "benchmark_id": bench_val,
            "axis_id": axis_val,
            "parent_commit": parent_val,
            "summary": f"Apply retrieved strategies {cited} to {target}",
            "expected_primary_delta": 0.05,
            "expected_fps_delta": 0.0,
            "expected_vram_delta_mb": 0.0,
            "edit": {
                "target_file": target,
                "evolve_block_content": mutated,
                "rationale": f"Injected FTS5 triplets {cited}",
            },
            "cited_triplet_ids": cited,
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(hyp_payload)}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 60},
            },
        )

    transport = httpx.MockTransport(_mock_http_handler)
    synthetic_api_key = "test-" + "bearer-" + "0001"
    router = ApiRouter(
        system_cfg,
        pricing_cfg,
        ledger,
        api_keys={"openai": synthetic_api_key},
        transport=transport,
    )
    cloud_planner = CloudPlanner(router, model="gpt-4o-mini")

    # Track A: Round 1 (harness_prompt -> hyphenated buckets) -> Round 2 (M12 data_flywheel.py)
    ratchet.init_or_open(TrackId.TRACK_A, ["ood_bench_llm"])
    active_a = harness_registry.init_or_open(TrackId.TRACK_A)
    ledger.upsert_fsm_state(
        ledger.get_fsm_state(TrackId.TRACK_A, default_harness_commit=active_a)
    )
    sched_a = OrchestratorScheduler(
        config=system_cfg,
        schedule=load_track_schedule_config(tmp_repo / "configs" / "schedule_track_a.yaml"),
        benchmarks=benches,
        repo_root=tmp_repo,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=patch_engine,
        sandbox_runner=sandbox,
        judge_adapter=_HyphenBucketInjectingJudge(
            JudgeAdapter(system_cfg, repo_root=tmp_repo),
            {"ood_bench_llm": {"tool-parse-error": 3, "quant-drop": 2}},
        ),
        planner=cloud_planner,
        harness_registry=harness_registry,
        retriever=retriever,
        mock=True,
    )
    rep_a1 = sched_a.run_cycle(TrackId.TRACK_A, "ood_bench_llm", island_id="l3-a")
    rep_a2 = sched_a.run_cycle(TrackId.TRACK_A, "ood_bench_llm", island_id="l3-a")
    assert rep_a1.valid and rep_a2.valid

    # Track B: Run Round 1 (small-object-miss), then cycle back to data_augment (M14)
    ratchet.init_or_open(TrackId.TRACK_B, ["ood_bench_vision"])
    active_b = harness_registry.init_or_open(TrackId.TRACK_B)
    ledger.upsert_fsm_state(
        ledger.get_fsm_state(TrackId.TRACK_B, default_harness_commit=active_b)
    )
    sched_b = OrchestratorScheduler(
        config=system_cfg,
        schedule=load_track_schedule_config(tmp_repo / "configs" / "schedule_track_b.yaml"),
        benchmarks=benches,
        repo_root=tmp_repo,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=patch_engine,
        sandbox_runner=sandbox,
        judge_adapter=_HyphenBucketInjectingJudge(
            JudgeAdapter(system_cfg, repo_root=tmp_repo),
            {"ood_bench_vision": {"small-object-miss": 4}},
        ),
        planner=cloud_planner,
        harness_registry=harness_registry,
        retriever=retriever,
        mock=True,
    )
    # Run Round 1 (data_augment), Round 2 (model_and_loss), Round 3 (export_and_kernel),
    # then Round 4 cycles back to data_augment with hyphenated slice injected
    rep_b1 = sched_b.run_cycle(TrackId.TRACK_B, "ood_bench_vision", island_id="l3-b")
    # Force next cursor back to 0 (data_augment) while keeping Round 1's hyphenated report
    fsm_b_cur = ledger.get_fsm_state(TrackId.TRACK_B)
    ledger.upsert_fsm_state(
        fsm_b_cur.model_copy(update={"benchmark_axis_cursors": {"ood_bench_vision": 0}})
    )
    rep_b2 = sched_b.run_cycle(TrackId.TRACK_B, "ood_bench_vision", island_id="l3-b")
    assert rep_b1.valid and rep_b2.valid

    # Inspect captured outbound payloads for M12 (req index 1) and M14 (req index 3)
    assert len(captured_requests) == 4
    m12_ctx = captured_requests[1]
    m14_ctx = captured_requests[3]
    assert m12_ctx["axis_id"] == "data_train_arch"
    assert m12_ctx["slice_summary"]["error_buckets"]["tool-parse-error"] == 3  # type: ignore[index]
    assert m12_ctx["slice_summary"]["error_buckets"]["quant-drop"] == 2  # type: ignore[index]
    m12_triplet_ids = {t["triplet_id"] for t in m12_ctx["retrieved_triplets"]}  # type: ignore[attr-defined]
    assert "llm_t1_tool_retry" in m12_triplet_ids
    assert "llm_t3_quant_sink" in m12_triplet_ids

    assert m14_ctx["axis_id"] == "data_augment"
    assert m14_ctx["slice_summary"]["error_buckets"]["small-object-miss"] == 4  # type: ignore[index]
    m14_triplet_ids = {t["triplet_id"] for t in m14_ctx["retrieved_triplets"]}  # type: ignore[attr-defined]
    assert "vis_t1_copy_paste" in m14_triplet_ids

    # Verify zero ground truth or PII in ALL outbound HTTP payloads
    for ctx in captured_requests:
        serialized = json.dumps(ctx, ensure_ascii=False)
        assert contains_sensitive_data(serialized) == []
        assert "eval_readonly/datasets/" not in serialized
        assert "_truth.jsonl" not in serialized
        assert "ground_truth" not in serialized.lower()
        assert "expected_answer" not in serialized.lower()

    # Verify measurable next-round output differences for M12 and M14
    run_a1 = (
        tmp_workspace
        / "track_a"
        / "runs"
        / f"ood_bench_llm_l3-a_harness_prompt_{rep_a1.repro.code_commit_hash[:12]}"
    )
    run_a2 = (
        tmp_workspace
        / "track_a"
        / "runs"
        / f"ood_bench_llm_l3-a_data_train_arch_{rep_a2.repro.code_commit_hash[:12]}"
    )
    m_a1 = json.loads((run_a1 / "phase1_out" / "artifact" / "manifest.json").read_text())
    m_a2 = json.loads((run_a2 / "phase1_out" / "artifact" / "manifest.json").read_text())
    assert float(m_a2["flywheel_gain"]) > float(m_a1["flywheel_gain"])

    run_b1 = (
        tmp_workspace
        / "track_b"
        / "runs"
        / f"ood_bench_vision_l3-b_data_augment_{rep_b1.repro.code_commit_hash[:12]}"
    )
    run_b2 = (
        tmp_workspace
        / "track_b"
        / "runs"
        / f"ood_bench_vision_l3-b_data_augment_{rep_b2.repro.code_commit_hash[:12]}"
    )
    m_b1 = json.loads((run_b1 / "phase1_out" / "artifact" / "manifest.json").read_text())
    m_b2 = json.loads((run_b2 / "phase1_out" / "artifact" / "manifest.json").read_text())
    assert float(m_b2["aug_gain"]) > float(m_b1["aug_gain"])
    assert (run_b1 / "phase2_out" / "predictions.jsonl").read_bytes() != (
        run_b2 / "phase2_out" / "predictions.jsonl"
    ).read_bytes()
    assert rep_b2.primary_score != rep_b1.primary_score

    # Verify R-M4-EGRESS fail-closed blocks truth path and dynamic PII before HTTP send
    calls_before_block = len(captured_requests)
    with pytest.raises(CloudEgressPrivacyError):
        cloud_planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ood_bench_llm",
            axis_id="data_train_arch",
            parent_commit=rep_a2.repro.code_commit_hash,
            allowed_files=["tracks/track_a_llm/data_flywheel.py"],
            file_contents={"tracks/track_a_llm/data_flywheel.py": "eval_readonly/datasets/x"},
            slice_summary=FailureSliceSummary(
                track_id=TrackId.TRACK_A,
                benchmark_id="ood_bench_llm",
                total_samples=1,
                error_buckets={"tool-parse-error": 1},
                avg_primary_score=0.5,
            ),
            retrieved_triplets=(),
            harness_files={},
        )
    dyn_secret = "sk-" + "proj-" + ("AbCd1234" * 3)
    with pytest.raises(CloudEgressPrivacyError):
        cloud_planner.propose_edit(
            track_id=TrackId.TRACK_A,
            benchmark_id="ood_bench_llm",
            axis_id="data_train_arch",
            parent_commit=rep_a2.repro.code_commit_hash,
            allowed_files=["tracks/track_a_llm/data_flywheel.py"],
            file_contents={"tracks/track_a_llm/data_flywheel.py": f"KEY = '{dyn_secret}'\n"},
            slice_summary=FailureSliceSummary(
                track_id=TrackId.TRACK_A,
                benchmark_id="ood_bench_llm",
                total_samples=1,
                error_buckets={"tool-parse-error": 1},
                avg_primary_score=0.5,
            ),
            retrieved_triplets=(),
            harness_files={},
        )
    assert len(captured_requests) == calls_before_block
    assert _workspace_snapshot() == ws_before


def test_l4_consecutive_paired_ab_accept_then_rollback_cooldown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L4: Consecutive Round 1 ACCEPT_MERGE (3-step exit) -> Round 2 ROLLBACK -> COOLDOWN."""
    ws_before = _workspace_snapshot()
    tmp_repo, tmp_workspace, ledger_db, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    assert (
        CliRunner()
        .invoke(
            cli_mod.app,
            [
                "baseline",
                "--track",
                "track_a",
                "--benchmark",
                "ood_bench_llm",
                "--mock",
                "--repo-root",
                str(tmp_repo),
            ],
        )
        .exit_code
        == 0
    )

    base_cfg = load_system_config(tmp_repo / "configs" / "system.yaml")
    cfg = base_cfg.model_copy(
        update={
            "min_trials": 2,
            "slope_epsilon": 0.005,
            "min_valid_rate_floor": 0.6,
            "max_consecutive_rollbacks": 1,
            "cooldown_cycles": 2,
        }
    )
    benches = load_extrapolation_bench_config(tmp_repo / "configs" / "extrapolation_bench.yaml")
    base_schedule = load_track_schedule_config(tmp_repo / "configs" / "schedule_track_a.yaml")
    # Keep trials pinned to harness_prompt (axis 0) for controlled paired A/B evaluation
    ab_schedule = base_schedule.model_copy(update={"max_cycles_per_axis": 20})

    ledger = SqliteLedger(ledger_db)
    ratchet = IslandRatchet(tmp_workspace, tmp_repo)
    harness_registry = HarnessRegistry(tmp_workspace, tmp_repo)
    patch_engine = PatchEngine()
    sandbox = SandboxRunner(cfg)
    judge = JudgeAdapter(cfg, repo_root=tmp_repo)

    # Record strict 3-step exit write order without altering production behavior
    exit_order: list[str] = []
    orig_advance = ratchet.advance_frontier
    orig_commit_meta = ledger.commit_meta_decision
    orig_sync_clean = harness_registry.sync_active_and_cleanup
    orig_ab_clean = ratchet.cleanup_ab_worktrees

    def _spy_advance(track_id: TrackId, benchmark_id: str, commit_hash: str) -> None:
        exit_order.append("advance_frontier")
        orig_advance(track_id, benchmark_id, commit_hash)

    def _spy_commit(decision, new_state) -> None:
        exit_order.append("commit_meta_decision")
        orig_commit_meta(decision, new_state)

    def _spy_sync(track_id: TrackId, active_commit: str, rev_id: int) -> None:
        exit_order.append("sync_active_and_cleanup")
        orig_sync_clean(track_id, active_commit, rev_id)

    def _spy_ab_clean(track_id: TrackId, rev_id: int) -> None:
        exit_order.append("cleanup_ab_worktrees")
        orig_ab_clean(track_id, rev_id)

    monkeypatch.setattr(ratchet, "advance_frontier", _spy_advance)
    monkeypatch.setattr(ledger, "commit_meta_decision", _spy_commit)
    monkeypatch.setattr(harness_registry, "sync_active_and_cleanup", _spy_sync)
    monkeypatch.setattr(ratchet, "cleanup_ab_worktrees", _spy_ab_clean)

    meta_evolver = MetaEvolver(cfg, ledger, harness_registry, ratchet)
    harness_repo = tmp_workspace / "track_a" / "harness_repo"
    track_repo = tmp_workspace / "track_a" / "track_repo"
    islands_dir = tmp_workspace / "track_a" / "islands"

    # ---------------- Round 1: ACCEPT_MERGE ----------------
    r1_planner = _ControlledAbPlanner(force_invalid_on_cand_trial=2)
    scheduler_r1 = OrchestratorScheduler(
        config=cfg,
        schedule=ab_schedule,
        benchmarks=benches,
        repo_root=tmp_repo,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=patch_engine,
        sandbox_runner=sandbox,
        judge_adapter=judge,
        planner=r1_planner,
        harness_registry=harness_registry,
        mock=True,
    )
    rev1 = meta_evolver.propose_revision(
        TrackId.TRACK_A,
        "ood_bench_llm",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ood_bench_llm",
            file_updates={
                "harnesses/track_a_llm/system_prompt.md": "MODE_CAND_GOOD\n",
            },
            rationale="Round 1 improving harness candidate",
        ),
    )
    assert rev1 == 1
    assert (islands_dir / "ab-base-r1").is_dir()
    assert (islands_dir / "ab-cand-r1").is_dir()
    assert _git(harness_repo, "show-ref", "--verify", "refs/heads/cand-r1")

    for _ in range(3):
        scheduler_r1.run_cycle(
            TrackId.TRACK_A, "ood_bench_llm", ab_arm="base", meta_revision_id=rev1
        )
        scheduler_r1.run_cycle(
            TrackId.TRACK_A, "ood_bench_llm", ab_arm="cand", meta_revision_id=rev1
        )

    base_r1, cand_r1 = ledger.get_ab_arm_experiments(TrackId.TRACK_A, "ood_bench_llm", rev1)
    assert len(base_r1) == 3 and len(cand_r1) == 3
    assert [rec.valid for rec in cand_r1] == [True, False, True]

    fsm_pending_r1 = ledger.get_fsm_state(TrackId.TRACK_A)
    expected_cand_r1_commit = fsm_pending_r1.cand_harness_commit
    assert expected_cand_r1_commit is not None

    exit_order.clear()
    dec1 = meta_evolver.evaluate_pending_revision(TrackId.TRACK_A, "ood_bench_llm")
    assert dec1.decision == "ACCEPT_MERGE"
    assert dec1.delta_k > cfg.slope_epsilon
    assert dec1.r_valid == pytest.approx(2.0 / 3.0)
    assert dec1.best_frontier_commit is not None
    assert exit_order == [
        "advance_frontier",
        "commit_meta_decision",
        "sync_active_and_cleanup",
        "cleanup_ab_worktrees",
    ]

    fsm_after_r1 = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_after_r1.status == "IDLE"
    assert fsm_after_r1.active_harness_commit == expected_cand_r1_commit
    assert fsm_after_r1.consecutive_rollbacks == 0
    assert _git(track_repo, "rev-parse", "refs/heads/frontier-ood_bench_llm") == (
        dec1.best_frontier_commit
    )
    assert _git(harness_repo, "rev-parse", "refs/heads/active") == expected_cand_r1_commit
    assert _git(harness_repo, "for-each-ref", "--format=%(refname)", "refs/heads/cand-r*") == ""
    assert not (islands_dir / "ab-base-r1").exists()
    assert not (islands_dir / "ab-cand-r1").exists()

    # ---------------- Round 2: ROLLBACK_REGRESSION -> COOLDOWN ----------------
    # Update active harness file marker for base arm to MODE_BASE_HIGH via Round 1 commit or
    # let Round 2 base harness be tested by proposing a regressing cand harness while base
    # harness contains MODE_BASE_HIGH: first verify base_harness_commit is expected_cand_r1_commit
    # Wait: Round 1's merged harness says MODE_CAND_GOOD; for Round 2, let's check both arms:
    # We configure a 2nd-round planner that reads harness_files: base arm sees cand-r1 (no
    # MODE_CAND_REGRESS) -> ratio 0.70 (0.9333 > 0.8857), cand arm sees MODE_CAND_REGRESS ->
    # ratio 0.58 (0.3302 < 0.8857)!
    class _Round2AbPlanner:
        def __init__(self) -> None:
            self._base_calls = 0
            self._cand_calls = 0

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
            _ = (allowed_files, slice_summary, retrieved_triplets)
            target_file = "tracks/track_a_llm/local_harness.py"
            harness_text = "\n".join(harness_files.values())
            if "MODE_CAND_REGRESS" in harness_text:
                self._cand_calls += 1
                ratio = ("0.58", "0.59")[self._cand_calls - 1]
            else:
                self._base_calls += 1
                ratio = ("0.70", "0.72")[self._base_calls - 1]
            body = _extract_py_evolve_body(file_contents[target_file])
            mutated = re.sub(
                r"DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = [0-9.]+",
                f"DEFAULT_VISUAL_TOKEN_BUDGET_RATIO: float = {ratio}",
                body,
            )
            return EvolutionHypothesis(
                hypothesis_id=f"hyp-r2-{ratio}",
                track_id=track_id,
                benchmark_id=benchmark_id,
                axis_id=axis_id,
                parent_commit=parent_commit,
                summary=f"Round 2 A/B ratio={ratio}",
                expected_primary_delta=0.05,
                edit=FileEditProposal(
                    target_file=target_file,
                    evolve_block_content=mutated,
                    rationale=f"Round 2 ratio={ratio}",
                ),
            )

    scheduler_r2 = OrchestratorScheduler(
        config=cfg,
        schedule=ab_schedule,
        benchmarks=benches,
        repo_root=tmp_repo,
        ledger=ledger,
        ratchet=ratchet,
        patch_engine=patch_engine,
        sandbox_runner=sandbox,
        judge_adapter=judge,
        planner=_Round2AbPlanner(),
        harness_registry=harness_registry,
        mock=True,
    )
    rev2 = meta_evolver.propose_revision(
        TrackId.TRACK_A,
        "ood_bench_llm",
        HarnessRevisionProposal(
            track_id=TrackId.TRACK_A,
            benchmark_id="ood_bench_llm",
            file_updates={
                "harnesses/track_a_llm/system_prompt.md": "MODE_CAND_REGRESS\n",
            },
            rationale="Round 2 regressing harness candidate",
        ),
    )
    assert rev2 == 2
    fsm_pending_r2 = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_pending_r2.base_harness_commit == expected_cand_r1_commit
    assert fsm_pending_r2.anchor_frontier == pytest.approx(0.8857, abs=1e-3)

    for _ in range(2):
        scheduler_r2.run_cycle(
            TrackId.TRACK_A, "ood_bench_llm", ab_arm="base", meta_revision_id=rev2
        )
        scheduler_r2.run_cycle(
            TrackId.TRACK_A, "ood_bench_llm", ab_arm="cand", meta_revision_id=rev2
        )

    exit_order.clear()
    dec2 = meta_evolver.evaluate_pending_revision(TrackId.TRACK_A, "ood_bench_llm")
    assert dec2.decision == "ROLLBACK_REGRESSION"
    assert dec2.delta_k < -cfg.slope_epsilon
    assert dec2.new_status == "COOLDOWN"
    assert dec2.consecutive_rollbacks == 1
    assert dec2.cooldown_remaining == 2
    assert dec2.best_frontier_commit is None
    assert exit_order == [
        "commit_meta_decision",
        "sync_active_and_cleanup",
        "cleanup_ab_worktrees",
    ]

    fsm_cooldown = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_cooldown.status == "COOLDOWN"
    assert fsm_cooldown.active_harness_commit == expected_cand_r1_commit
    assert fsm_cooldown.cooldown_remaining == 2
    assert _git(harness_repo, "rev-parse", "refs/heads/active") == expected_cand_r1_commit
    assert not (islands_dir / "ab-base-r2").exists()
    assert not (islands_dir / "ab-cand-r2").exists()

    probe_prop = HarnessRevisionProposal(
        track_id=TrackId.TRACK_A,
        benchmark_id="ood_bench_llm",
        file_updates={"harnesses/track_a_llm/system_prompt.md": "Cooldown recovery probe\n"},
        rationale="Probe cooldown countdown",
    )
    with pytest.raises(MetaCooldownActiveError):
        meta_evolver.propose_revision(TrackId.TRACK_A, "ood_bench_llm", probe_prop)
    fsm_cd1 = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_cd1.status == "COOLDOWN"
    assert fsm_cd1.cooldown_remaining == 1

    with pytest.raises(MetaCooldownActiveError):
        meta_evolver.propose_revision(TrackId.TRACK_A, "ood_bench_llm", probe_prop)
    fsm_recovered = ledger.get_fsm_state(TrackId.TRACK_A)
    assert fsm_recovered.status == "IDLE"
    assert fsm_recovered.cooldown_remaining == 0
    assert fsm_recovered.consecutive_rollbacks == 0

    rev3 = meta_evolver.propose_revision(TrackId.TRACK_A, "ood_bench_llm", probe_prop)
    assert rev3 == 3
    assert ledger.get_fsm_state(TrackId.TRACK_A).status == "PENDING_AB_EVAL"
    assert _workspace_snapshot() == ws_before


def test_cli_report_scripts_and_repro_quadruple(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify rsi report, export_pareto_dashboard, smoke_live_check, poc_vertical_slice, repro."""
    ws_before = _workspace_snapshot()
    tmp_repo, _, ledger_db, _ = _build_isolated_repo(tmp_path)
    monkeypatch.chdir(tmp_repo)

    cli_mod = importlib.import_module("src.cli")
    runner = CliRunner()

    assert (
        runner.invoke(
            cli_mod.app, ["ingest", "--drop-post-cutoff", "--repo-root", str(tmp_repo)]
        ).exit_code
        == 0
    )
    for track_str, bench_id in (
        ("track_a", "ood_bench_llm"),
        ("track_b", "ood_bench_vision"),
    ):
        assert (
            runner.invoke(
                cli_mod.app,
                [
                    "baseline",
                    "--track",
                    track_str,
                    "--benchmark",
                    bench_id,
                    "--mock",
                    "--repo-root",
                    str(tmp_repo),
                ],
            ).exit_code
            == 0
        )
        assert (
            runner.invoke(
                cli_mod.app,
                [
                    "run",
                    "--track",
                    track_str,
                    "--benchmark",
                    bench_id,
                    "--rounds",
                    "2",
                    "--mock",
                    "--repo-root",
                    str(tmp_repo),
                ],
            ).exit_code
            == 0
        )

    ledger = SqliteLedger(ledger_db)
    experiments = ledger.list_experiments()
    assert len(experiments) == 4
    for exp in experiments:
        _assert_valid_repro_quadruple(exp)

    rep_res = runner.invoke(cli_mod.app, ["report", "--repo-root", str(tmp_repo)])
    assert rep_res.exit_code == 0, f"rsi report failed: {rep_res.output}"
    assert "# Pareto Frontier Dashboard" in rep_res.output
    assert "track_a / ood_bench_llm" in rep_res.output
    assert "track_b / ood_bench_vision" in rep_res.output
    assert "FRONTIER" in rep_res.output

    exported_md = tmp_path / "pareto_dashboard.md"
    export_proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.export_pareto_dashboard",
            "--ledger-db",
            str(ledger_db),
            "--output",
            str(exported_md),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert export_proc.returncode == 0, f"export_pareto_dashboard failed: {export_proc.stderr}"
    expected_dashboard = format_pareto_dashboard(ledger)
    assert exported_md.read_text(encoding="utf-8") == expected_dashboard

    smoke_proc = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.smoke_live_check", "--dry-run"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert smoke_proc.returncode == 0, f"smoke_live_check failed: {smoke_proc.stderr}"
    smoke_json = json.loads(smoke_proc.stdout.strip())
    assert smoke_json["passed"] is True
    assert smoke_json["run_budget_usd"] == pytest.approx(0.10)
    assert smoke_json["max_output_tokens"] == 64
    assert smoke_json["redaction_ok"] is True
    assert smoke_json["terminate_process_tree_ok"] is True

    poc_proc = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.poc_vertical_slice", "--mock"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert poc_proc.returncode == 0, f"poc_vertical_slice failed: {poc_proc.stderr}"
    poc_json = json.loads(poc_proc.stdout.strip())
    assert poc_json["go_nogo"] == "GO"
    assert poc_json["compile_rate"] == 1.0
    assert poc_json["rollback_ok"] is True
    assert poc_json["two_phase_ok"] is True
    assert poc_json["s2_injection_ok"] is True
    assert poc_json["score_sensitivity_ok"] is True
    assert poc_json["rounds_completed"] >= 3
    assert _workspace_snapshot() == ws_before
