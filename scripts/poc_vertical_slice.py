"""L4 Track B vertical-slice PoC validating S1->S2->S3->S5->S6 loops in TemporaryDirectory."""

from __future__ import annotations

import argparse
import ast
import json
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from src.contracts.exceptions import PatchValidationError
from src.contracts.redactor import redact_exception_message
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    EffectiveRunConfig,
    apply_runtime_overrides,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
    resolve_runtime_env,
)
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet
from src.contracts.schemas.hypothesis import (
    EvolutionHypothesis,
    FailureSliceSummary,
    FileEditProposal,
)
from src.contracts.schemas.meta_review import HarnessRevisionProposal
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.genealogy_parser import GenealogyParser
from src.knowledge_engine.retriever import KnowledgeRetriever
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import PY_END_MARKER, PY_START_MARKER, PatchEngine
from src.orchestrator.scheduler import OrchestratorScheduler
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.outer.planner import CloudPlanner
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import SandboxRunner, verify_eval_manifest

_DEFAULT_LIVE_MAX_CLI_CALLS: int = 12
_DEFAULT_LIVE_MAX_COST_USD: float = 1.0


def _extract_evolve_body(source: str) -> tuple[str, int, int]:
    lines = source.splitlines(keepends=True)
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == PY_START_MARKER:
            start_idx = idx
        elif stripped == PY_END_MARKER:
            end_idx = idx
    if start_idx is None or end_idx is None or start_idx >= end_idx:
        raise ValueError("Source missing valid EVOLVE-BLOCK markers")
    return "".join(lines[start_idx : end_idx - 1]), start_idx, end_idx


def _mutate_first_unit_float_body(source: str, delta: float = 0.08) -> str:
    _, start_line, end_line = _extract_evolve_body(source)
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if isinstance(node.value, bool) or not isinstance(node.value, float):
            continue
        lineno = getattr(node, "lineno", None)
        end_lineno = getattr(node, "end_lineno", None)
        col = getattr(node, "col_offset", None)
        end_col = getattr(node, "end_col_offset", None)
        if lineno is None or end_lineno is None or col is None or end_col is None:
            continue
        if lineno != end_lineno or not (start_line < lineno < end_line):
            continue
        val = node.value
        if not (0.0 < val < 1.0):
            continue
        new_val = round(val + delta, 4) if val < 0.80 else round(val - delta, 4)
        line_bytes = lines[lineno - 1].encode("utf-8")
        mutated = line_bytes[:col] + repr(new_val).encode("utf-8") + line_bytes[end_col:]
        lines[lineno - 1] = mutated.decode("utf-8")
        body, _, _ = _extract_evolve_body("".join(lines))
        return body
    raise ValueError("No mutable unit float found inside EVOLVE-BLOCK")


class _VerticalSliceMockPlanner:
    """Mock-only adapter combining CloudPlanner egress checks with deterministic float shifts."""

    def __init__(self, cloud_planner: CloudPlanner, delta: float = 0.08) -> None:
        self._cloud_planner = cloud_planner
        self._delta = delta
        self._step = 0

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
        self._step += 1
        base_hyp = self._cloud_planner.propose_edit(
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis_id,
            parent_commit=parent_commit,
            allowed_files=allowed_files,
            file_contents=file_contents,
            slice_summary=slice_summary,
            retrieved_triplets=retrieved_triplets,
            harness_files=harness_files,
        )
        target_file = base_hyp.edit.target_file
        raw_source = file_contents[target_file]
        mutated_body = _mutate_first_unit_float_body(
            raw_source,
            delta=self._delta * float(self._step),
        )
        return base_hyp.model_copy(
            update={
                "edit": FileEditProposal(
                    target_file=target_file,
                    evolve_block_content=mutated_body,
                    rationale=f"Vertical slice mock step {self._step} mutation on {axis_id}",
                )
            }
        )


def _resolve_poc_model(
    *,
    mock: bool,
    provider: str | None,
    cli_agent: str | None,
    model: str | None,
    env_vars: Mapping[str, str],
    configured_models: set[str],
) -> tuple[str, str | None, str]:
    eff_provider = (
        "mock"
        if mock
        else (provider or env_vars.get("RSI_PROVIDER") or "openai").strip().lower()
    )
    eff_agent: str | None = None
    if eff_provider == "local_cli":
        eff_agent = cli_agent or env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy"
    if model is not None:
        return eff_provider, eff_agent, model
    if eff_provider == "mock":
        return eff_provider, eff_agent, "mock-coding"
    if eff_provider == "local_cli":
        candidate = f"local-cli/{eff_agent}"
        return eff_provider, eff_agent, (
            candidate if candidate in configured_models else "local-cli/custom"
        )
    if eff_provider == "anthropic":
        return eff_provider, eff_agent, "claude-3-5-haiku-20241022"
    return eff_provider, eff_agent, "gpt-4o-mini"


def _verify_rollback_paths(
    *,
    patch_engine: PatchEngine,
    ratchet: IslandRatchet,
    meta_evolver: MetaEvolver,
    ledger: SqliteLedger,
    sandbox: SandboxRunner,
    judge: JudgeAdapter,
    bench_spec_id: str,
    benchmarks_cfg: Mapping[str, object],
    eval_manifest_sha: str,
    config_sha: str,
    runner_module: str,
    judge_module: str,
    tmp_workspace: Path,
    repo_root: Path,
    mock: bool,
) -> bool:
    probe_dir = ratchet.prepare_island(
        TrackId.TRACK_B,
        bench_spec_id,
        "rollback-probe",
        ratchet.get_frontier_commit(TrackId.TRACK_B, bench_spec_id),
    )
    target_rel = "tracks/track_b_vision/data_augment.py"
    before_bytes = (probe_dir / target_rel).read_bytes()
    patch_rejected = False
    try:
        patch_engine.apply_patch(
            probe_dir,
            FileEditProposal(
                target_file=target_rel,
                evolve_block_content="import os\nBAD = 1\n",
                rationale="Probe rollback on forbidden AST import",
            ),
            allowed_files=[target_rel],
        )
    except PatchValidationError:
        patch_rejected = True
    patch_clean = (probe_dir / target_rel).read_bytes() == before_bytes

    proposal = HarnessRevisionProposal(
        track_id=TrackId.TRACK_B,
        benchmark_id=bench_spec_id,
        file_updates={
            "harnesses/track_b_vision/system_prompt.md": "Candidate prompt probe for rollback.\n"
        },
        rationale="Probe paired A/B regression rollback",
    )
    rev_id = meta_evolver.propose_revision(TrackId.TRACK_B, bench_spec_id, proposal)
    fsm_before = ledger.get_fsm_state(TrackId.TRACK_B)
    base_harness = fsm_before.base_harness_commit or fsm_before.active_harness_commit
    cand_harness = fsm_before.cand_harness_commit or fsm_before.active_harness_commit
    anchor_sha = fsm_before.anchor_code_commit or ratchet.get_frontier_commit(
        TrackId.TRACK_B, bench_spec_id
    )

    from src.contracts.schemas.config import BenchmarkSpec

    bench_obj = benchmarks_cfg[bench_spec_id]
    assert isinstance(bench_obj, BenchmarkSpec)
    tel, preds_path = sandbox.run_two_phase(
        runner_module=runner_module,
        workspace_worktree=probe_dir,
        run_dir=tmp_workspace / "ab_probe_run",
        inputs_path=repo_root / bench_obj.inputs_path,
        mock=mock,
    )
    repro = ReproQuadruple(
        code_commit_hash=anchor_sha,
        harness_commit_hash=base_harness,
        eval_manifest_sha256=eval_manifest_sha,
        config_sha256=config_sha,
    )
    base_eval = judge.evaluate(
        benchmark=bench_obj,
        predictions_path=preds_path,
        telemetry=tel,
        repro=repro,
        island_id="ab-base",
        judge_module=judge_module,
    )
    for trial in range(2):
        ledger.record_experiment(
            base_eval.model_copy(
                update={
                    "primary_score": 0.70 + 0.05 * float(trial),
                    "ab_arm": "base",
                    "meta_revision_id": rev_id,
                }
            ),
            axis_id="data_augment",
        )
        ledger.record_experiment(
            base_eval.model_copy(
                update={
                    "primary_score": 0.40,
                    "repro": repro.model_copy(update={"harness_commit_hash": cand_harness}),
                    "ab_arm": "cand",
                    "meta_revision_id": rev_id,
                }
            ),
            axis_id="data_augment",
        )
    decision = meta_evolver.evaluate_pending_revision(TrackId.TRACK_B, bench_spec_id)
    fsm_after = ledger.get_fsm_state(TrackId.TRACK_B)
    return (
        patch_rejected
        and patch_clean
        and decision.decision == "ROLLBACK_REGRESSION"
        and fsm_after.active_harness_commit == base_harness
        and fsm_after.consecutive_rollbacks >= 1
    )


def run_poc_vertical_slice(
    *,
    mock: bool = True,
    provider: str | None = None,
    cli_agent: str | None = None,
    model: str | None = None,
    max_cost_usd: float | None = None,
    max_cli_calls: int | None = None,
    sandbox_mode: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Run 3-round Track B vertical-slice PoC inside an isolated TemporaryDirectory."""
    resolved_root = (
        repo_root.resolve() if repo_root is not None else Path(__file__).resolve().parents[1]
    )
    env_vars = resolve_runtime_env(
        env_file=resolved_root / ".env",
        cli_overrides={
            "RSI_PROVIDER": "mock" if mock else provider,
            "RSI_LOCAL_CLI_AGENT": cli_agent,
            "RSI_SANDBOX_MODE": sandbox_mode,
        },
    )
    base_cfg = load_system_config(resolved_root / "configs" / "system.yaml")
    eff_max_cost = (
        max_cost_usd
        if max_cost_usd is not None
        else (None if mock else _DEFAULT_LIVE_MAX_COST_USD)
    )
    eff_max_cli = (
        max_cli_calls
        if max_cli_calls is not None
        else (None if mock else _DEFAULT_LIVE_MAX_CLI_CALLS)
    )
    system_cfg = apply_runtime_overrides(
        base_cfg,
        env_vars=env_vars,
        sandbox_mode=sandbox_mode,
        max_cli_calls_per_run=eff_max_cli,
        run_budget_usd=eff_max_cost,
    )
    pricing_cfg = load_pricing_config(resolved_root / "configs" / "pricing.yaml")
    schedule_b = load_track_schedule_config(resolved_root / "configs" / "schedule_track_b.yaml")
    benches = load_extrapolation_bench_config(
        resolved_root / "configs" / "extrapolation_bench.yaml"
    )
    bench_id = "ci_mock_b"
    bench = benches.benchmarks[bench_id]
    track_spec = system_cfg.tracks[TrackId.TRACK_B]

    eff_provider, eff_agent, target_model = _resolve_poc_model(
        mock=mock,
        provider=provider,
        cli_agent=cli_agent,
        model=model,
        env_vars=env_vars,
        configured_models=set(pricing_cfg.models.keys()),
    )

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_workspace = Path(tmp_dir_str) / "workspace"
        tmp_workspace.mkdir(parents=True, exist_ok=True)
        cfg = system_cfg.model_copy(
            update={
                "workspace_root": str(tmp_workspace),
                "ledger_db_path": str(tmp_workspace / "ledger.sqlite"),
                "eval_manifest_path": str(resolved_root / system_cfg.eval_manifest_path),
            }
        )

        manifest_sha = verify_eval_manifest(
            resolved_root,
            Path(cfg.eval_manifest_path),
            cfg.eval_manifest_anchor_sha256,
        )

        seed_path = resolved_root / "knowledge" / "seed_lineages" / "vision_lineage_seed.json"
        nodes, triplets = GenealogyParser().parse_file(seed_path)
        sanitized = DiffSanitizer().ingest_batch(
            nodes,
            triplets,
            cfg.knowledge_cutoff_date,
            drop_post_cutoff=True,
        )
        retriever = KnowledgeRetriever(tmp_workspace / "knowledge.sqlite")
        retriever.index_batch(sanitized)
        retrieved = retriever.retrieve_for_slice(
            "small_object_miss occlusion_false_negative",
            track_id=TrackId.TRACK_B,
            limit=5,
        )
        s2_injection_ok = len(retrieved) >= 1 and sanitized.quarantined_post_cutoff_count >= 1

        ledger = SqliteLedger(Path(cfg.ledger_db_path))
        ratchet = IslandRatchet(tmp_workspace, resolved_root)
        harness_registry = HarnessRegistry(tmp_workspace, resolved_root)
        patch_engine = PatchEngine()
        sandbox = SandboxRunner(cfg)
        judge = JudgeAdapter(cfg, repo_root=resolved_root)
        router = ApiRouter(
            cfg,
            pricing_cfg,
            ledger,
            env_vars=env_vars,
            cli_agent=eff_agent,
        )
        cloud_planner = CloudPlanner(router, model=target_model)
        planner = (
            _VerticalSliceMockPlanner(cloud_planner, delta=0.07) if mock else cloud_planner
        )

        ratchet.init_or_open(TrackId.TRACK_B, [bench_id])
        active_harness = harness_registry.init_or_open(TrackId.TRACK_B)
        ledger.upsert_fsm_state(
            ledger.get_fsm_state(TrackId.TRACK_B, default_harness_commit=active_harness)
        )

        baseline_run_dir = tmp_workspace / "baseline_run"
        base_tel, base_preds = sandbox.run_two_phase(
            runner_module=track_spec.baseline_runner_module,
            workspace_worktree=resolved_root,
            run_dir=baseline_run_dir,
            inputs_path=resolved_root / bench.inputs_path,
            mock=mock,
        )
        config_sha = EffectiveRunConfig(
            system=cfg,
            active_track=TrackId.TRACK_B,
            track_schedule=schedule_b,
            extrapolation_bench=benches,
        ).compute_config_sha256()
        base_repro = ReproQuadruple(
            code_commit_hash=ratchet.get_frontier_commit(TrackId.TRACK_B, bench_id),
            harness_commit_hash=active_harness,
            eval_manifest_sha256=manifest_sha,
            config_sha256=config_sha,
        )
        base_report = judge.evaluate(
            benchmark=bench,
            predictions_path=base_preds,
            telemetry=base_tel,
            repro=base_repro,
            island_id="baseline",
            judge_module=track_spec.judge_module,
        )
        ledger.record_baseline(
            track_id=TrackId.TRACK_B,
            benchmark_id=bench_id,
            baseline_name="vision_baseline_runner",
            report=base_report,
        )

        anchor_run_dir = tmp_workspace / "anchor_run"
        anchor_tel, anchor_preds = sandbox.run_two_phase(
            runner_module=track_spec.runner_module,
            workspace_worktree=resolved_root,
            run_dir=anchor_run_dir,
            inputs_path=resolved_root / bench.inputs_path,
            mock=mock,
        )
        anchor_report = judge.evaluate(
            benchmark=bench,
            predictions_path=anchor_preds,
            telemetry=anchor_tel,
            repro=base_repro,
            island_id="anchor",
            judge_module=track_spec.judge_module,
        )

        scheduler = OrchestratorScheduler(
            config=cfg,
            schedule=schedule_b,
            benchmarks=benches,
            repo_root=resolved_root,
            ledger=ledger,
            ratchet=ratchet,
            patch_engine=patch_engine,
            sandbox_runner=sandbox,
            judge_adapter=judge,
            planner=planner,
            harness_registry=harness_registry,
            retriever=retriever,
            mock=mock,
        )
        scheduler.reconcile_on_startup(TrackId.TRACK_B, bench_id)

        round_reports: list[dict[str, object]] = []
        valid_rounds = 0
        for round_idx in range(1, 4):
            report = scheduler.run_cycle(TrackId.TRACK_B, bench_id, island_id="island-0")
            if report.valid:
                valid_rounds += 1
            round_reports.append(
                {
                    "round": round_idx,
                    "experiment_id": report.experiment_id,
                    "primary_score": report.primary_score,
                    "effective_fps": report.effective_fps,
                    "peak_vram_mb": report.peak_vram_mb,
                    "vram_scope": report.vram_scope,
                    "valid": report.valid,
                    "veto_reasons": list(report.veto_reasons),
                    "code_commit_hash": report.repro.code_commit_hash,
                }
            )

        required_valid_rounds = 3 if mock else 1
        two_phase_ok = (
            (baseline_run_dir / "phase1_out" / "artifact" / "manifest.json").is_file()
            and (anchor_run_dir / "phase1_out" / "artifact" / "manifest.json").is_file()
            and base_preds.is_file()
            and anchor_preds.is_file()
            and valid_rounds >= required_valid_rounds
        )
        compile_rate = float(valid_rounds) / 3.0
        scores = {
            float(r["primary_score"])
            for r in round_reports
            if isinstance(r["primary_score"], float)
        }
        score_sensitivity_ok = any(abs(s - anchor_report.primary_score) > 1e-9 for s in scores)

        meta_evolver = MetaEvolver(cfg, ledger, harness_registry, ratchet)
        rollback_ok = _verify_rollback_paths(
            patch_engine=patch_engine,
            ratchet=ratchet,
            meta_evolver=meta_evolver,
            ledger=ledger,
            sandbox=sandbox,
            judge=judge,
            bench_spec_id=bench_id,
            benchmarks_cfg=benches.benchmarks,
            eval_manifest_sha=manifest_sha,
            config_sha=config_sha,
            runner_module=track_spec.runner_module,
            judge_module=track_spec.judge_module,
            tmp_workspace=tmp_workspace,
            repo_root=resolved_root,
            mock=mock,
        )
        run_spent_usd = router.get_run_spent_usd()
        cli_calls_used = router.get_run_cli_calls()

    min_compile = 1.0 if mock else 0.70
    cost_ok = True if cfg.run_budget_usd is None else run_spent_usd <= cfg.run_budget_usd
    go = (
        compile_rate >= min_compile
        and rollback_ok
        and two_phase_ok
        and s2_injection_ok
        and score_sensitivity_ok
        and cost_ok
        and len(round_reports) >= 3
    )
    return {
        "track_id": "track_b",
        "benchmark_id": bench_id,
        "mock": mock,
        "provider": eff_provider,
        "cli_agent": eff_agent,
        "model": target_model,
        "sandbox_mode": cfg.sandbox_mode,
        "rounds_completed": len(round_reports),
        "round_reports": round_reports,
        "baseline_score": base_report.primary_score,
        "anchor_score": anchor_report.primary_score,
        "compile_rate": compile_rate,
        "rollback_ok": rollback_ok,
        "two_phase_ok": two_phase_ok,
        "s2_injection_ok": s2_injection_ok,
        "score_sensitivity_ok": score_sensitivity_ok,
        "unoverridden_model_edit_ok": not mock,
        "cli_calls_used": cli_calls_used,
        "run_spent_usd": round(run_spent_usd, 8),
        "vram_scopes": sorted({str(r["vram_scope"]) for r in round_reports}),
        "go_nogo": "GO" if go else "NO-GO",
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for Track B vertical-slice PoC."""
    parser = argparse.ArgumentParser(description="Track B 3-round vertical-slice PoC")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--mock", action="store_true")
    mode_group.add_argument("--live", action="store_true")
    parser.add_argument(
        "--provider",
        choices=["mock", "local_cli", "openai", "anthropic"],
        default=None,
    )
    parser.add_argument("--cli-agent", type=str, default=None)
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=None)
    parser.add_argument("--max-cli-calls", type=int, default=None)
    parser.add_argument(
        "--sandbox-mode",
        choices=["subprocess_pgroup", "docker"],
        default=None,
    )
    parser.add_argument("--repo-root", type=Path, default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)

    is_mock = not bool(args.live)
    try:
        report = run_poc_vertical_slice(
            mock=is_mock,
            provider=args.provider,
            cli_agent=args.cli_agent,
            model=args.model,
            max_cost_usd=args.max_cost_usd,
            max_cli_calls=args.max_cli_calls,
            sandbox_mode=args.sandbox_mode,
            repo_root=args.repo_root,
        )
    except Exception as exc:
        sys.stderr.write(f"PoC execution failed: {redact_exception_message(exc)}\n")
        return 1

    sys.stdout.write(json.dumps(report, sort_keys=True) + "\n")
    return 0 if report["go_nogo"] == "GO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
