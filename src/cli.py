"""L4 Typer composition root wiring S1-S3 and S6 subsystems (M1-M18 CLI)."""

from __future__ import annotations

import ast
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from src.api.app import create_app
from src.api.config import ApiConfig
from src.api.openapi_export import check_openapi_file, write_openapi_file
from src.contracts.exceptions import RsiBaseError
from src.contracts.redactor import redact_exception_message
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    EffectiveRunConfig,
    ExtrapolationBenchConfig,
    SystemConfig,
    TrackScheduleConfig,
    apply_runtime_overrides,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
    resolve_runtime_env,
)
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    PaperGenealogyNode,
)
from src.contracts.schemas.hypothesis import (
    EvolutionHypothesis,
    FailureSliceSummary,
    FileEditProposal,
)
from src.knowledge_engine.diff_sanitizer import DiffSanitizer
from src.knowledge_engine.genealogy_parser import GenealogyParser
from src.knowledge_engine.retriever import KnowledgeRetriever
from src.orchestrator.island_ratchet import IslandRatchet
from src.orchestrator.patch_engine import (
    MD_END_MARKER,
    MD_START_MARKER,
    PY_END_MARKER,
    PY_START_MARKER,
    PatchEngine,
)
from src.orchestrator.scheduler import OrchestratorScheduler
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.planner import CloudPlanner
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger, format_pareto_dashboard
from src.runtime.sandbox_runner import SandboxRunner, verify_eval_manifest

app = typer.Typer(
    name="rsi",
    help="Dual-Track Asymmetric L4 Recursive Self-Improvement CLI.",
    no_args_is_help=True,
)

_TRACK_ALIASES: dict[str, TrackId] = {
    "a": TrackId.TRACK_A,
    "track_a": TrackId.TRACK_A,
    "b": TrackId.TRACK_B,
    "track_b": TrackId.TRACK_B,
}


def _normalize_track(raw_track: str) -> TrackId:
    normalized = raw_track.strip().lower()
    if normalized not in _TRACK_ALIASES:
        raise ValueError(
            f"Unknown track {raw_track!r}; expected one of: a, track_a, b, track_b"
        )
    return _TRACK_ALIASES[normalized]


def _resolve_repo_root(repo_root: Path | None) -> Path:
    return (repo_root if repo_root is not None else Path.cwd()).resolve()


def _resolve_path(repo_root: Path, configured: str | Path) -> Path:
    candidate = Path(configured)
    return candidate if candidate.is_absolute() else repo_root / candidate


def _load_track_bundle(
    repo_root: Path,
    track_id: TrackId,
    config_path: Path | None = None,
) -> tuple[SystemConfig, ExtrapolationBenchConfig, TrackScheduleConfig]:
    sys_cfg_path = (
        _resolve_path(repo_root, config_path)
        if config_path is not None
        else repo_root / "configs" / "system.yaml"
    )
    system_cfg = load_system_config(sys_cfg_path)
    benches = load_extrapolation_bench_config(repo_root / "configs" / "extrapolation_bench.yaml")
    track_spec = system_cfg.tracks[track_id]
    schedule = load_track_schedule_config(_resolve_path(repo_root, track_spec.schedule_path))
    return system_cfg, benches, schedule


def _extract_py_evolve_body(source: str) -> tuple[str, int, int]:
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
        raise ValueError("Python source missing valid EVOLVE-BLOCK markers")
    return "".join(lines[start_idx : end_idx - 1]), start_idx, end_idx


def _extract_md_evolve_body(text: str) -> str:
    lines = text.splitlines(keepends=True)
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == MD_START_MARKER:
            start_idx = idx
        elif stripped == MD_END_MARKER:
            end_idx = idx
    if start_idx is None or end_idx is None or start_idx >= end_idx:
        raise ValueError("Markdown source missing valid EVOLVE-BLOCK markers")
    return "".join(lines[start_idx : end_idx - 1])


def _mutate_py_evolve_body(source: str, step: int) -> str:
    _, start_line, end_line = _extract_py_evolve_body(source)
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    delta = 0.07 * float(step)
    for prefer_float in (True, False):
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or isinstance(node.value, bool):
                continue
            lineno = getattr(node, "lineno", None)
            end_lineno = getattr(node, "end_lineno", None)
            col = getattr(node, "col_offset", None)
            end_col = getattr(node, "end_col_offset", None)
            if lineno is None or end_lineno is None or col is None or end_col is None:
                continue
            if lineno != end_lineno or not (start_line < lineno < end_line):
                continue

            if prefer_float and isinstance(node.value, float) and 0.0 < node.value < 1.0:
                val = node.value
                shifted = val + delta
                if shifted >= 0.95:
                    shifted = max(0.05, val - delta)
                new_val: float | int = round(shifted, 4)
                if abs(new_val - val) < 1e-9:
                    new_val = round(0.73 if val < 0.70 else 0.41, 4)
            elif not prefer_float and isinstance(node.value, int) and node.value > 0:
                new_val = node.value + step
            else:
                continue

            line_bytes = lines[lineno - 1].encode("utf-8")
            mutated = line_bytes[:col] + repr(new_val).encode("utf-8") + line_bytes[end_col:]
            lines[lineno - 1] = mutated.decode("utf-8")
            body, _, _ = _extract_py_evolve_body("".join(lines))
            return body
    raise ValueError("No mutable numeric literal found inside EVOLVE-BLOCK")


def _mutate_md_evolve_body(text: str, step: int) -> str:
    body = _extract_md_evolve_body(text).rstrip()
    cue = f"- Verify exact count, color, negation, and spatial state (cycle {step})."
    return f"{body}\n{cue}\n"


class _MockPlannerAdapter:
    """Adapter invoking CloudPlanner checks while producing valid mock EVOLVE-BLOCK edits."""

    def __init__(self, cloud_planner: CloudPlanner) -> None:
        self._cloud_planner = cloud_planner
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
        if target_file.endswith(".md"):
            mutated_body = _mutate_md_evolve_body(raw_source, self._step)
        else:
            mutated_body = _mutate_py_evolve_body(raw_source, self._step)
        return base_hyp.model_copy(
            update={
                "edit": FileEditProposal(
                    target_file=target_file,
                    evolve_block_content=mutated_body,
                    rationale=f"Mock cycle {self._step} mutation on {axis_id}",
                )
            }
        )


@app.command()
def verify(
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
    config: Annotated[Path | None, typer.Option("--config")] = None,
) -> None:
    """Verify eval_readonly/integrity_manifest.sha256 against the configured SHA256 anchor."""
    root = _resolve_repo_root(repo_root)
    cfg_path = (
        _resolve_path(root, config)
        if config is not None
        else root / "configs" / "system.yaml"
    )
    try:
        system_cfg = load_system_config(cfg_path)
        manifest_path = _resolve_path(root, system_cfg.eval_manifest_path)
        anchor = verify_eval_manifest(root, manifest_path, system_cfg.eval_manifest_anchor_sha256)
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"Integrity verification failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Verified {manifest_path.name}: {anchor}")


@app.command()
def ingest(
    seed_file: Annotated[list[Path] | None, typer.Option("--seed-file")] = None,
    seed_dir: Annotated[Path | None, typer.Option("--seed-dir")] = None,
    db_path: Annotated[Path | None, typer.Option("--db-path")] = None,
    cutoff_date: Annotated[str | None, typer.Option("--cutoff-date")] = None,
    drop_post_cutoff: Annotated[bool, typer.Option("--drop-post-cutoff")] = False,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Ingest curated paper-genealogy lineages into SQLite FTS5 with R-M6-TIME cutoff."""
    root = _resolve_repo_root(repo_root)
    cfg_path = root / "configs" / "system.yaml"
    try:
        system_cfg = load_system_config(cfg_path) if cfg_path.is_file() else None
        effective_cutoff = (
            cutoff_date
            if cutoff_date is not None
            else (system_cfg.knowledge_cutoff_date if system_cfg is not None else "2026-01-01")
        )
        default_db = (
            _resolve_path(root, system_cfg.workspace_root) / "knowledge.sqlite"
            if system_cfg is not None
            else root / "workspace" / "knowledge.sqlite"
        )
        target_db = _resolve_path(root, db_path) if db_path is not None else default_db

        seed_paths: list[Path] = [_resolve_path(root, p) for p in (seed_file or [])]
        effective_seed_dir = (
            _resolve_path(root, seed_dir)
            if seed_dir is not None
            else (None if seed_paths else root / "knowledge" / "seed_lineages")
        )
        if effective_seed_dir is not None:
            if not effective_seed_dir.is_dir():
                raise ValueError(f"Seed directory not found: {effective_seed_dir}")
            seed_paths.extend(sorted(effective_seed_dir.glob("*.json")))
        if not seed_paths:
            raise ValueError("No seed files provided via --seed-file or --seed-dir")

        parser = GenealogyParser()
        all_nodes: list[PaperGenealogyNode] = []
        all_triplets: list[EvolutionDiffTriplet] = []
        for path in seed_paths:
            nodes, triplets = parser.parse_file(path)
            all_nodes.extend(nodes)
            all_triplets.extend(triplets)

        sanitizer = DiffSanitizer()
        batch = sanitizer.ingest_batch(
            all_nodes,
            all_triplets,
            effective_cutoff,
            drop_post_cutoff=drop_post_cutoff,
        )
        retriever = KnowledgeRetriever(target_db)
        retriever.index_batch(batch)
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"Lineage ingest failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"Ingested {len(batch.nodes)} nodes, {len(batch.triplets)} triplets "
        f"(quarantined_post_cutoff={batch.quarantined_post_cutoff_count})"
    )


@app.command()
def baseline(
    track: Annotated[str, typer.Option("--track")],
    benchmark: Annotated[str, typer.Option("--benchmark")],
    mock: Annotated[bool, typer.Option("--mock")] = False,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Evaluate and record the frozen baseline runner for a track and benchmark."""
    root = _resolve_repo_root(repo_root)
    try:
        track_id = _normalize_track(track)
        env_vars = resolve_runtime_env(env_file=root / ".env")
        raw_cfg, benches, schedule = _load_track_bundle(root, track_id)
        system_cfg = apply_runtime_overrides(raw_cfg, env_vars=env_vars)
        if benchmark not in benches.benchmarks:
            raise ValueError(f"Unknown benchmark {benchmark!r}")
        bench = benches.benchmarks[benchmark]
        if bench.track_id != track_id:
            raise ValueError(
                f"Benchmark {benchmark!r} belongs to {bench.track_id.value}, not {track_id.value}"
            )

        manifest_path = _resolve_path(root, system_cfg.eval_manifest_path)
        manifest_sha = verify_eval_manifest(
            root, manifest_path, system_cfg.eval_manifest_anchor_sha256
        )

        workspace_root = _resolve_path(root, system_cfg.workspace_root)
        ledger_path = _resolve_path(root, system_cfg.ledger_db_path)
        workspace_root.mkdir(parents=True, exist_ok=True)
        resolved_cfg = system_cfg.model_copy(
            update={
                "workspace_root": str(workspace_root),
                "ledger_db_path": str(ledger_path),
                "eval_manifest_path": str(manifest_path),
            }
        )

        ledger = SqliteLedger(ledger_path)
        ratchet = IslandRatchet(workspace_root, root)
        harness_registry = HarnessRegistry(workspace_root, root)
        track_benchmarks = [
            spec.benchmark_id
            for spec in benches.benchmarks.values()
            if spec.track_id == track_id
        ]
        ratchet.init_or_open(track_id, track_benchmarks)
        active_harness = harness_registry.init_or_open(track_id)
        ledger.upsert_fsm_state(
            ledger.get_fsm_state(track_id, default_harness_commit=active_harness)
        )

        track_spec = resolved_cfg.tracks[track_id]
        sandbox = SandboxRunner(resolved_cfg)
        judge = JudgeAdapter(resolved_cfg, repo_root=root)
        baseline_run_dir = workspace_root / track_id.value / "runs" / f"baseline_{benchmark}"
        telemetry, preds_path = sandbox.run_two_phase(
            runner_module=track_spec.baseline_runner_module,
            workspace_worktree=root,
            run_dir=baseline_run_dir,
            inputs_path=_resolve_path(root, bench.inputs_path),
            mock=mock,
        )
        config_sha = EffectiveRunConfig(
            system=resolved_cfg,
            active_track=track_id,
            track_schedule=schedule,
            extrapolation_bench=benches,
        ).compute_config_sha256()
        repro = ReproQuadruple(
            code_commit_hash=ratchet.get_frontier_commit(track_id, benchmark),
            harness_commit_hash=active_harness,
            eval_manifest_sha256=manifest_sha,
            config_sha256=config_sha,
        )
        report = judge.evaluate(
            benchmark=bench,
            predictions_path=preds_path,
            telemetry=telemetry,
            repro=repro,
            island_id="baseline",
            judge_module=track_spec.judge_module,
        )
        baseline_name = track_spec.baseline_runner_module.rsplit(".", 1)[-1]
        baseline_id = ledger.record_baseline(
            track_id=track_id,
            benchmark_id=benchmark,
            baseline_name=baseline_name,
            report=report,
        )
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"Baseline evaluation failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        json.dumps(
            {
                "baseline_id": baseline_id,
                "track_id": track_id.value,
                "benchmark_id": benchmark,
                "valid": report.valid,
                "primary_score": report.primary_score,
            },
            sort_keys=True,
        )
    )


@app.command()
def run(
    track: Annotated[str, typer.Option("--track")],
    benchmark: Annotated[str, typer.Option("--benchmark")],
    rounds: Annotated[int, typer.Option("--rounds", min=1)] = 1,
    island_id: Annotated[str, typer.Option("--island-id")] = "island-0",
    mock: Annotated[bool, typer.Option("--mock")] = False,
    provider: Annotated[str | None, typer.Option("--provider")] = None,
    cli_agent: Annotated[str | None, typer.Option("--cli-agent")] = None,
    model: Annotated[str | None, typer.Option("--model")] = None,
    knowledge_db: Annotated[Path | None, typer.Option("--knowledge-db")] = None,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Execute one or more RSI evolution rounds for a track and benchmark."""
    root = _resolve_repo_root(repo_root)
    try:
        track_id = _normalize_track(track)
        env_vars = resolve_runtime_env(
            env_file=root / ".env",
            cli_overrides={
                "RSI_PROVIDER": "mock" if mock else provider,
                "RSI_LOCAL_CLI_AGENT": cli_agent,
            },
        )
        raw_cfg, benches, schedule = _load_track_bundle(root, track_id)
        system_cfg = apply_runtime_overrides(raw_cfg, env_vars=env_vars)
        pricing_cfg = load_pricing_config(root / "configs" / "pricing.yaml")
        if benchmark not in benches.benchmarks:
            raise ValueError(f"Unknown benchmark {benchmark!r}")
        bench = benches.benchmarks[benchmark]
        if bench.track_id != track_id:
            raise ValueError(
                f"Benchmark {benchmark!r} belongs to {bench.track_id.value}, not {track_id.value}"
            )

        manifest_path = _resolve_path(root, system_cfg.eval_manifest_path)
        verify_eval_manifest(root, manifest_path, system_cfg.eval_manifest_anchor_sha256)

        workspace_root = _resolve_path(root, system_cfg.workspace_root)
        ledger_path = _resolve_path(root, system_cfg.ledger_db_path)
        workspace_root.mkdir(parents=True, exist_ok=True)
        resolved_cfg = system_cfg.model_copy(
            update={
                "workspace_root": str(workspace_root),
                "ledger_db_path": str(ledger_path),
                "eval_manifest_path": str(manifest_path),
            }
        )

        ledger = SqliteLedger(ledger_path)
        ratchet = IslandRatchet(workspace_root, root)
        harness_registry = HarnessRegistry(workspace_root, root)
        track_benchmarks = [
            spec.benchmark_id
            for spec in benches.benchmarks.values()
            if spec.track_id == track_id
        ]
        ratchet.init_or_open(track_id, track_benchmarks)
        active_harness = harness_registry.init_or_open(track_id)
        ledger.upsert_fsm_state(
            ledger.get_fsm_state(track_id, default_harness_commit=active_harness)
        )

        kdb_path = (
            _resolve_path(root, knowledge_db)
            if knowledge_db is not None
            else workspace_root / "knowledge.sqlite"
        )
        retriever = KnowledgeRetriever(kdb_path) if kdb_path.is_file() else None

        patch_engine = PatchEngine()
        sandbox = SandboxRunner(resolved_cfg)
        judge = JudgeAdapter(resolved_cfg, repo_root=root)
        eff_provider = (
            "mock"
            if mock
            else (provider or env_vars.get("RSI_PROVIDER") or "openai").strip().lower()
        )
        eff_agent = (
            (cli_agent or env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy")
            if eff_provider == "local_cli"
            else None
        )
        router = ApiRouter(
            resolved_cfg,
            pricing_cfg,
            ledger,
            env_vars=env_vars,
            cli_agent=eff_agent,
        )
        if model is not None:
            active_model = model
        elif eff_provider == "mock":
            active_model = "mock-coding"
        elif eff_provider == "local_cli":
            candidate_model = f"local-cli/{eff_agent}"
            active_model = (
                candidate_model
                if candidate_model in pricing_cfg.models
                else "local-cli/custom"
            )
        elif eff_provider == "anthropic":
            active_model = "claude-3-5-haiku-20241022"
        else:
            active_model = "gpt-4o-mini"
        cloud_planner = CloudPlanner(router, model=active_model)
        planner = _MockPlannerAdapter(cloud_planner) if mock else cloud_planner

        scheduler = OrchestratorScheduler(
            config=resolved_cfg,
            schedule=schedule,
            benchmarks=benches,
            repo_root=root,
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
        scheduler.reconcile_on_startup(track_id, benchmark)

        round_summaries: list[dict[str, object]] = []
        for idx in range(1, rounds + 1):
            rep = scheduler.run_cycle(track_id, benchmark, island_id=island_id)
            round_summaries.append(
                {
                    "round": idx,
                    "experiment_id": rep.experiment_id,
                    "valid": rep.valid,
                    "primary_score": rep.primary_score,
                    "code_commit_hash": rep.repro.code_commit_hash,
                }
            )
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"RSI run failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        json.dumps(
            {
                "track_id": track_id.value,
                "benchmark_id": benchmark,
                "rounds": round_summaries,
            },
            sort_keys=True,
        )
    )


def _filter_dashboard_sections(
    dashboard: str,
    *,
    track_id: TrackId | None,
    benchmark: str | None,
) -> str:
    if track_id is None and benchmark is None:
        return dashboard
    parts = dashboard.split("\n## ")
    header = parts[0]
    if len(parts) == 1:
        return dashboard
    kept: list[str] = []
    for section in parts[1:]:
        title_line = section.splitlines()[0] if section.splitlines() else ""
        sec_track, _, sec_bench = title_line.partition(" / ")
        if track_id is not None and sec_track.strip() != track_id.value:
            continue
        if benchmark is not None and sec_bench.strip() != benchmark:
            continue
        kept.append(f"## {section}")
    if not kept:
        return f"{header}\n\nNo matching experiments recorded.\n"
    return f"{header}\n\n" + "\n".join(kept)


@app.command()
def report(
    track: Annotated[str | None, typer.Option("--track")] = None,
    benchmark: Annotated[str | None, typer.Option("--benchmark")] = None,
    ledger_db: Annotated[Path | None, typer.Option("--ledger-db")] = None,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Print the Pareto frontier dashboard from SQLite SSOT using M18 formatter."""
    root = _resolve_repo_root(repo_root)
    try:
        track_id = _normalize_track(track) if track is not None else None
        if ledger_db is not None:
            resolved_db = _resolve_path(root, ledger_db)
        else:
            system_cfg = load_system_config(root / "configs" / "system.yaml")
            resolved_db = _resolve_path(root, system_cfg.ledger_db_path)

        ledger = SqliteLedger(resolved_db)
        dashboard = format_pareto_dashboard(ledger)
        output = _filter_dashboard_sections(dashboard, track_id=track_id, benchmark=benchmark)
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"Report generation failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(output.rstrip("\n"))


@app.command()
def serve(
    host: Annotated[str | None, typer.Option("--host")] = None,
    port: Annotated[int | None, typer.Option("--port", min=1, max=65535)] = None,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Start the FastAPI control plane (hard-locked to workers=1 for SQLite WAL safety)."""
    root = _resolve_repo_root(repo_root)
    try:
        api_cfg = ApiConfig.from_env(repo_root=root, host=host, port=port)
        api_app = create_app(api_cfg)
        uvicorn.run(api_app, host=api_cfg.host, port=api_cfg.port, workers=1)
    except (RsiBaseError, OSError, ValueError) as exc:
        typer.echo(f"API server failed: {redact_exception_message(exc)}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("export-openapi")
def export_openapi(
    output: Annotated[Path, typer.Option("--output")] = Path("docs/openapi.json"),
    check: Annotated[bool, typer.Option("--check")] = False,
    repo_root: Annotated[Path | None, typer.Option("--repo-root")] = None,
) -> None:
    """Export deterministic OpenAPI 3.1 schema or verify zero drift (--check)."""
    root = _resolve_repo_root(repo_root)
    out_path = _resolve_path(root, output)
    if check:
        if check_openapi_file(out_path, repo_root=root):
            typer.echo(f"OpenAPI schema matches {out_path.name}")
            return
        typer.echo(f"OpenAPI schema drift detected: {out_path.name}", err=True)
        raise typer.Exit(code=1)
    write_openapi_file(out_path, repo_root=root)
    typer.echo(f"Exported OpenAPI schema to {out_path}")


__all__ = ["app", "baseline", "export_openapi", "ingest", "report", "run", "serve", "verify"]
