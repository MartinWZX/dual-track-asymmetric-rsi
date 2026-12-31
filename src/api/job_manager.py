"""M20 bounded background job executor, cancellation, and isolated subprocess runner."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import threading
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.api.job_store import ApiJobStore
from src.api.security import (
    EXTERNAL_REPO_REGISTRY_LOCK,
    atomic_write_json,
    resolve_safe_subpath,
    sanitize_text_for_api,
)
from src.contracts.exceptions import RsiBaseError
from src.contracts.process_utils import terminate_process_tree
from src.contracts.schemas.api import (
    ApiErrorDetail,
    ExternalRepoRunRequest,
    ExternalRepoRunResult,
    JobRecord,
    KnowledgeIngestRequest,
    KnowledgeIngestResult,
    TrackBaselineRequest,
    TrackBaselineResult,
    TrackRunRequest,
    TrackRunResult,
    TrackRunRoundSummary,
)
from src.contracts.schemas.common import ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    EffectiveRunConfig,
    SystemConfig,
    apply_runtime_overrides,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
    resolve_runtime_env,
)
from src.contracts.schemas.evolution_diff import EvolutionDiffTriplet, PaperGenealogyNode
from src.contracts.schemas.external_repo import (
    ExternalRepoMountSpec,
    GenerationComparisonResult,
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
from src.runtime.external_repo_adapter import ExternalRepoAdapter, ExternalTrainingFailure
from src.runtime.hardware_monitor import HardwareMonitor, build_sanitized_env
from src.runtime.judge_adapter import JudgeAdapter
from src.runtime.ledger import SqliteLedger
from src.runtime.sandbox_runner import SandboxRunner, verify_eval_manifest

_LIVE_GPU_LOCK_KEY: str = "gpu:exclusive"
_CLOUD_ENV_KEYS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "RSI_API_BASE_URL",
)
_LIVE_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "RSI_PROVIDER",
    "RSI_LOCAL_CLI_AGENT",
    "RSI_LOCAL_CLI_BIN",
    "RSI_SANDBOX_MODE",
    "RSI_RUNTIME_PROFILE",
    *_CLOUD_ENV_KEYS,
)


class _JobCancelledError(Exception):
    """Internal signal raised when cooperative cancellation is detected."""


def _resolve_repo_subpath(repo_root: Path, configured: str | Path) -> Path:
    candidate = Path(configured)
    return candidate if candidate.is_absolute() else (repo_root / candidate)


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


def _mutate_config_evolve_body(text: str, step: int) -> str:
    try:
        body, _, _ = _extract_py_evolve_body(text)
    except ValueError:
        body = text
    match = re.search(r"(:\s*)([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)", body)
    if match is None:
        return body
    raw_num = match.group(2)
    val = float(raw_num)
    if "." in raw_num or "e" in raw_num.lower():
        if 0.0 < val < 1.0:
            shifted = val + 0.07 * float(step)
            if shifted >= 0.95:
                shifted = max(0.001, val * 0.5)
            new_str = f"{round(shifted, 6)}"
        else:
            new_str = f"{round(val + 0.1 * float(step), 6)}"
    else:
        new_str = str(max(1, int(val) + step))
    return body[: match.start(2)] + new_str + body[match.end(2) :]


class _MockPlannerAdapter:
    """Mock-only planner exercising CloudPlanner egress checks with deterministic mutations."""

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


class _JobHardwareMonitor(HardwareMonitor):
    """HardwareMonitor binding spawned child processes to ApiJobManager cancel/shutdown."""

    def __init__(
        self,
        manager: ApiJobManager,
        job_id: str,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__(
            cancel_event=cancel_event,
            on_process_start=lambda proc: manager.register_process(job_id, proc),
            on_process_end=lambda: manager.unregister_process(job_id),
        )


class ApiJobManager:
    """Bounded executor managing async RSI jobs, cooperative cancel, and tree kill."""

    def __init__(
        self,
        *,
        repo_root: Path,
        job_store: ApiJobStore,
        max_workers: int = 2,
        workspace_root: Path | None = None,
    ) -> None:
        self._repo_root = repo_root.resolve()
        self._workspace_root = workspace_root.resolve() if workspace_root is not None else None
        self._store = job_store
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="rsi-api")
        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_procs: dict[str, subprocess.Popen[bytes] | subprocess.Popen[str]] = {}
        self._shutting_down = False

    def _resolve_workspace_and_ledger(
        self,
        system_cfg: SystemConfig | None,
    ) -> tuple[Path, Path]:
        if self._workspace_root is not None:
            return self._workspace_root, self._workspace_root / "ledger.sqlite"
        if system_cfg is not None:
            return (
                _resolve_repo_subpath(self._repo_root, system_cfg.workspace_root),
                _resolve_repo_subpath(self._repo_root, system_cfg.ledger_db_path),
            )
        default_ws = self._repo_root / "workspace"
        return default_ws, default_ws / "ledger.sqlite"

    def _get_or_create_cancel_event(self, job_id: str) -> threading.Event:
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev is None:
                ev = threading.Event()
                self._cancel_events[job_id] = ev
            return ev

    def _cleanup_job_tracking(self, job_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(job_id, None)
            self._active_procs.pop(job_id, None)

    def register_process(
        self,
        job_id: str,
        proc: subprocess.Popen[bytes] | subprocess.Popen[str],
    ) -> None:
        """Register an active child subprocess for process-tree termination on cancel."""
        kill_now = False
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev is not None and ev.is_set():
                kill_now = True
            else:
                self._active_procs[job_id] = proc
        if kill_now:
            terminate_process_tree(proc)

    def unregister_process(self, job_id: str) -> None:
        """Unregister a finished child subprocess."""
        with self._lock:
            self._active_procs.pop(job_id, None)

    def cancel_job(self, job_id: str) -> JobRecord:
        """Cooperatively cancel a queued or running job and kill any active process tree."""
        record = self._store.request_cancel(job_id)
        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev is not None:
                ev.set()
            proc = self._active_procs.get(job_id)
        if proc is not None:
            terminate_process_tree(proc)
        return record

    def _check_cancelled(self, job_id: str, cancel_event: threading.Event) -> None:
        if cancel_event.is_set():
            raise _JobCancelledError()
        current = self._store.get_job(job_id)
        if current is not None and (current.cancel_requested or current.status == "cancelled"):
            cancel_event.set()
            raise _JobCancelledError()

    def apply_mock_delay(
        self,
        req: (
            KnowledgeIngestRequest
            | TrackBaselineRequest
            | TrackRunRequest
            | ExternalRepoRunRequest
        ),
        *,
        cancel_event: threading.Event | None = None,
    ) -> None:
        """Sleep mock_delay_ms in cancellable slices ONLY when mock execution is active."""
        is_mock = getattr(req, "mock", True)
        if not is_mock or req.mock_delay_ms <= 0:
            return
        remaining = float(req.mock_delay_ms) / 1000.0
        while remaining > 0.0:
            if cancel_event is not None and cancel_event.is_set():
                raise _JobCancelledError()
            slice_sec = min(0.02, remaining)
            if cancel_event is not None:
                if cancel_event.wait(slice_sec):
                    raise _JobCancelledError()
            else:
                threading.Event().wait(slice_sec)
            remaining -= slice_sec

    def build_isolated_script_env(
        self,
        run_tmp_dir: Path,
        *,
        strip_cloud_keys: bool,
    ) -> dict[str, str]:
        """Build M16-sanitized env stripping RSI_API_TOKEN (and cloud keys in mock/dry-run)."""
        extra: dict[str, str] = {}
        if not strip_cloud_keys:
            for key in _LIVE_PASSTHROUGH_KEYS:
                val = os.environ.get(key)
                if val is not None:
                    extra[key] = val
        env = build_sanitized_env(self._repo_root, run_tmp_dir, extra_env=extra)
        env.pop("RSI_API_TOKEN", None)
        if strip_cloud_keys:
            for key in _CLOUD_ENV_KEYS:
                env.pop(key, None)
        return env

    def _ensure_accepting_jobs(self) -> None:
        with self._lock:
            if self._shutting_down:
                raise RuntimeError("Job manager is shutting down and not accepting new jobs")

    def _submit_guarded(
        self,
        job: JobRecord,
        fn: object,
        *args: object,
    ) -> JobRecord:
        assert callable(fn)
        try:
            self._executor.submit(fn, *args)
        except RuntimeError:
            self._store.mark_cancelled(job.job_id, "Job manager shutting down")
            self._cleanup_job_tracking(job.job_id)
            raise
        return job

    def submit_knowledge_ingest(self, req: KnowledgeIngestRequest) -> JobRecord:
        """Enqueue an async knowledge_ingest job."""
        self._ensure_accepting_jobs()
        job = self._store.create_job(
            kind="knowledge_ingest",
            track_id=None,
            benchmark_id=None,
            lock_key="knowledge:ingest",
            request_payload=req.model_dump(mode="json"),
        )
        cancel_ev = self._get_or_create_cancel_event(job.job_id)
        return self._submit_guarded(job, self._run_knowledge_ingest, job.job_id, req, cancel_ev)

    def submit_track_baseline(self, track_id: TrackId, req: TrackBaselineRequest) -> JobRecord:
        """Enqueue an async track_baseline job guarded by single-writer lock_key."""
        self._ensure_accepting_jobs()
        lock_key = (
            f"track:{track_id.value}:{req.benchmark_id}" if req.mock else _LIVE_GPU_LOCK_KEY
        )
        job = self._store.create_job(
            kind="track_baseline",
            track_id=track_id,
            benchmark_id=req.benchmark_id,
            lock_key=lock_key,
            request_payload=req.model_dump(mode="json"),
        )
        cancel_ev = self._get_or_create_cancel_event(job.job_id)
        return self._submit_guarded(
            job, self._run_track_baseline, job.job_id, track_id, req, cancel_ev
        )

    def submit_track_run(self, track_id: TrackId, req: TrackRunRequest) -> JobRecord:
        """Enqueue an async track_run job guarded by single-writer lock_key."""
        self._ensure_accepting_jobs()
        lock_key = (
            f"track:{track_id.value}:{req.benchmark_id}" if req.mock else _LIVE_GPU_LOCK_KEY
        )
        job = self._store.create_job(
            kind="track_run",
            track_id=track_id,
            benchmark_id=req.benchmark_id,
            lock_key=lock_key,
            request_payload=req.model_dump(mode="json"),
        )
        cancel_ev = self._get_or_create_cancel_event(job.job_id)
        return self._submit_guarded(
            job, self._run_track_evolution, job.job_id, track_id, req, cancel_ev
        )

    def submit_external_repo_run(
        self,
        spec: ExternalRepoMountSpec,
        req: ExternalRepoRunRequest,
    ) -> JobRecord:
        """Enqueue an async external_repo_run job guarded by per-repo single-writer lock."""
        self._ensure_accepting_jobs()
        lock_key = f"external:{spec.repo_id}" if req.mock else _LIVE_GPU_LOCK_KEY
        job = self._store.create_job(
            kind="external_repo_run",
            track_id=spec.track_id,
            benchmark_id=spec.repo_id,
            lock_key=lock_key,
            request_payload=req.model_dump(mode="json"),
        )
        cancel_ev = self._get_or_create_cancel_event(job.job_id)
        return self._submit_guarded(
            job, self._run_external_repo_evolution, job.job_id, spec, req, cancel_ev
        )

    def _run_knowledge_ingest(
        self,
        job_id: str,
        req: KnowledgeIngestRequest,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            running = self._store.mark_running(job_id, "Starting knowledge ingestion")
            if running.status == "cancelled":
                return
            self._check_cancelled(job_id, cancel_ev)
            self.apply_mock_delay(req, cancel_event=cancel_ev)

            cfg_path = self._repo_root / "configs" / "system.yaml"
            system_cfg = load_system_config(cfg_path) if cfg_path.is_file() else None
            effective_cutoff = (
                req.cutoff_date
                if req.cutoff_date is not None
                else (system_cfg.knowledge_cutoff_date if system_cfg is not None else "2026-01-01")
            )
            ws_root, _ = self._resolve_workspace_and_ledger(system_cfg)
            target_db = ws_root / "knowledge.sqlite"
            knowledge_root = self._repo_root / "knowledge"

            seed_paths: list[Path] = [
                resolve_safe_subpath(knowledge_root, raw_p, must_exist=True)
                for raw_p in req.seed_files
            ]
            if req.seed_dir is not None:
                safe_dir = resolve_safe_subpath(knowledge_root, req.seed_dir, must_exist=True)
                if not safe_dir.is_dir():
                    raise ValueError("seed_dir must be a directory")
                seed_paths.extend(sorted(safe_dir.glob("*.json")))
            elif not seed_paths:
                default_dir = resolve_safe_subpath(
                    knowledge_root, "seed_lineages", must_exist=True
                )
                seed_paths.extend(sorted(default_dir.glob("*.json")))

            if not seed_paths:
                raise ValueError("No seed lineage JSON files found")

            self._store.append_progress(job_id, 0.35, "Parsing seed lineages")
            self._check_cancelled(job_id, cancel_ev)

            parser = GenealogyParser()
            all_nodes: list[PaperGenealogyNode] = []
            all_triplets: list[EvolutionDiffTriplet] = []
            for path in seed_paths:
                nodes, triplets = parser.parse_file(path)
                all_nodes.extend(nodes)
                all_triplets.extend(triplets)

            self._store.append_progress(job_id, 0.70, "Sanitizing and FTS5-indexing lineages")
            self._check_cancelled(job_id, cancel_ev)

            sanitizer = DiffSanitizer()
            batch = sanitizer.ingest_batch(
                all_nodes,
                all_triplets,
                effective_cutoff,
                drop_post_cutoff=req.drop_post_cutoff,
            )
            retriever = KnowledgeRetriever(target_db)
            retriever.index_batch(batch)

            result = KnowledgeIngestResult(
                ingested_nodes=len(batch.nodes),
                ingested_triplets=len(batch.triplets),
                quarantined_post_cutoff_count=batch.quarantined_post_cutoff_count,
                cutoff_date=effective_cutoff,
            )
            self._store.complete_job(
                job_id,
                result.model_dump(mode="json"),
                "Knowledge ingestion completed",
            )
        except _JobCancelledError:
            self._store.mark_cancelled(job_id, "Knowledge ingestion cancelled")
        except (RsiBaseError, OSError, ValueError) as exc:
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="INGEST_FAILED",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        except Exception as exc:
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="INTERNAL_ERROR",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        finally:
            self._cleanup_job_tracking(job_id)

    def _run_track_baseline(
        self,
        job_id: str,
        track_id: TrackId,
        req: TrackBaselineRequest,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            running = self._store.mark_running(job_id, "Starting baseline evaluation")
            if running.status == "cancelled":
                return
            self._check_cancelled(job_id, cancel_ev)
            self.apply_mock_delay(req, cancel_event=cancel_ev)

            env_vars = resolve_runtime_env(env_file=self._repo_root / ".env")
            raw_cfg = load_system_config(self._repo_root / "configs" / "system.yaml")
            benches = load_extrapolation_bench_config(
                self._repo_root / "configs" / "extrapolation_bench.yaml"
            )
            system_cfg = apply_runtime_overrides(
                raw_cfg,
                env_vars=env_vars,
                run_budget_usd=(req.run_budget_usd if not req.mock else None),
            )
            bench = benches.benchmarks[req.benchmark_id]
            track_spec = system_cfg.tracks[track_id]
            schedule = load_track_schedule_config(
                _resolve_repo_subpath(self._repo_root, track_spec.schedule_path)
            )

            self._store.append_progress(job_id, 0.25, "Verifying eval_readonly manifest")
            self._check_cancelled(job_id, cancel_ev)

            manifest_path = _resolve_repo_subpath(self._repo_root, system_cfg.eval_manifest_path)
            manifest_sha = verify_eval_manifest(
                self._repo_root,
                manifest_path,
                system_cfg.eval_manifest_anchor_sha256,
            )

            workspace_root, ledger_path = self._resolve_workspace_and_ledger(system_cfg)
            workspace_root.mkdir(parents=True, exist_ok=True)
            resolved_cfg = system_cfg.model_copy(
                update={
                    "workspace_root": str(workspace_root),
                    "ledger_db_path": str(ledger_path),
                    "eval_manifest_path": str(manifest_path),
                }
            )

            ledger = SqliteLedger(ledger_path)
            ratchet = IslandRatchet(workspace_root, self._repo_root)
            harness_dirs = {tid: spec.harness_dir for tid, spec in resolved_cfg.tracks.items()}
            harness_registry = HarnessRegistry(
                workspace_root, self._repo_root, harness_dirs=harness_dirs
            )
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

            self._store.append_progress(job_id, 0.55, "Running two-phase sandbox baseline")
            self._check_cancelled(job_id, cancel_ev)

            job_monitor = _JobHardwareMonitor(self, job_id, cancel_ev)
            sandbox = SandboxRunner(resolved_cfg, hardware_monitor=job_monitor)
            judge = JudgeAdapter(resolved_cfg, repo_root=self._repo_root)
            baseline_run_dir = (
                workspace_root / track_id.value / "runs" / f"baseline_{req.benchmark_id}"
            )
            telemetry, preds_path = sandbox.run_two_phase(
                runner_module=track_spec.baseline_runner_module,
                workspace_worktree=self._repo_root,
                run_dir=baseline_run_dir,
                inputs_path=_resolve_repo_subpath(self._repo_root, bench.inputs_path),
                mock=req.mock,
            )
            self._check_cancelled(job_id, cancel_ev)

            self._store.append_progress(job_id, 0.85, "Evaluating predictions with pure judge")
            self._check_cancelled(job_id, cancel_ev)

            config_sha = EffectiveRunConfig(
                system=resolved_cfg,
                active_track=track_id,
                track_schedule=schedule,
                extrapolation_bench=benches,
            ).compute_config_sha256()
            repro = ReproQuadruple(
                code_commit_hash=ratchet.get_frontier_commit(track_id, req.benchmark_id),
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
                benchmark_id=req.benchmark_id,
                baseline_name=baseline_name,
                report=report,
            )
            result = TrackBaselineResult(
                baseline_id=baseline_id,
                track_id=track_id,
                benchmark_id=req.benchmark_id,
                baseline_name=baseline_name,
                report=report,
            )
            self._store.complete_job(
                job_id,
                result.model_dump(mode="json"),
                "Baseline evaluation completed",
            )
        except _JobCancelledError:
            self._store.mark_cancelled(job_id, "Baseline evaluation cancelled")
        except (RsiBaseError, OSError, ValueError) as exc:
            if cancel_ev.is_set():
                self._store.mark_cancelled(job_id, "Baseline evaluation cancelled")
                return
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="BASELINE_FAILED",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        except Exception as exc:
            if cancel_ev.is_set():
                self._store.mark_cancelled(job_id, "Baseline evaluation cancelled")
                return
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="INTERNAL_ERROR",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        finally:
            self._cleanup_job_tracking(job_id)

    def _run_track_evolution(
        self,
        job_id: str,
        track_id: TrackId,
        req: TrackRunRequest,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            running = self._store.mark_running(job_id, "Starting RSI evolution run")
            if running.status == "cancelled":
                return
            self._check_cancelled(job_id, cancel_ev)

            env_vars = resolve_runtime_env(
                env_file=self._repo_root / ".env",
                cli_overrides={
                    "RSI_PROVIDER": "mock" if req.mock else req.provider,
                    "RSI_LOCAL_CLI_AGENT": req.cli_agent,
                },
            )
            raw_cfg = load_system_config(self._repo_root / "configs" / "system.yaml")
            benches = load_extrapolation_bench_config(
                self._repo_root / "configs" / "extrapolation_bench.yaml"
            )
            pricing_cfg = load_pricing_config(self._repo_root / "configs" / "pricing.yaml")
            system_cfg = apply_runtime_overrides(
                raw_cfg,
                env_vars=env_vars,
                run_budget_usd=(req.run_budget_usd if not req.mock else None),
            )
            track_spec = system_cfg.tracks[track_id]
            schedule = load_track_schedule_config(
                _resolve_repo_subpath(self._repo_root, track_spec.schedule_path)
            )

            manifest_path = _resolve_repo_subpath(self._repo_root, system_cfg.eval_manifest_path)
            verify_eval_manifest(
                self._repo_root,
                manifest_path,
                system_cfg.eval_manifest_anchor_sha256,
            )

            workspace_root, ledger_path = self._resolve_workspace_and_ledger(system_cfg)
            workspace_root.mkdir(parents=True, exist_ok=True)
            resolved_cfg = system_cfg.model_copy(
                update={
                    "workspace_root": str(workspace_root),
                    "ledger_db_path": str(ledger_path),
                    "eval_manifest_path": str(manifest_path),
                }
            )

            ledger = SqliteLedger(ledger_path)
            ratchet = IslandRatchet(workspace_root, self._repo_root)
            harness_dirs = {tid: spec.harness_dir for tid, spec in resolved_cfg.tracks.items()}
            harness_registry = HarnessRegistry(
                workspace_root, self._repo_root, harness_dirs=harness_dirs
            )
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

            kdb_path = workspace_root / "knowledge.sqlite"
            retriever = KnowledgeRetriever(kdb_path) if kdb_path.is_file() else None
            eff_provider = (
                "mock"
                if req.mock
                else (req.provider or env_vars.get("RSI_PROVIDER") or "openai").strip().lower()
            )
            eff_agent = (
                (req.cli_agent or env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy")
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
            if req.model is not None:
                active_model = req.model
            elif eff_provider == "mock":
                active_model = "mock-coding"
            elif eff_provider == "local_cli":
                cand_model = f"local-cli/{eff_agent}"
                active_model = (
                    cand_model if cand_model in pricing_cfg.models else "local-cli/custom"
                )
            elif eff_provider == "anthropic":
                active_model = "claude-3-5-haiku-20241022"
            else:
                active_model = "gpt-4o-mini"

            cloud_planner = CloudPlanner(
                router,
                model=active_model,
                max_schema_retries=resolved_cfg.max_schema_retries,
            )
            planner = _MockPlannerAdapter(cloud_planner) if req.mock else cloud_planner

            scheduler = OrchestratorScheduler(
                config=resolved_cfg,
                schedule=schedule,
                benchmarks=benches,
                repo_root=self._repo_root,
                ledger=ledger,
                ratchet=ratchet,
                patch_engine=PatchEngine(),
                sandbox_runner=SandboxRunner(
                    resolved_cfg,
                    hardware_monitor=_JobHardwareMonitor(self, job_id, cancel_ev),
                ),
                judge_adapter=JudgeAdapter(resolved_cfg, repo_root=self._repo_root),
                planner=planner,
                harness_registry=harness_registry,
                retriever=retriever,
                mock=req.mock,
            )
            scheduler.reconcile_on_startup(track_id, req.benchmark_id)

            round_summaries: list[TrackRunRoundSummary] = []
            for idx in range(1, req.rounds + 1):
                self._check_cancelled(job_id, cancel_ev)
                self.apply_mock_delay(req, cancel_event=cancel_ev)
                rep = scheduler.run_cycle(
                    track_id,
                    req.benchmark_id,
                    island_id=req.island_id,
                    user_prompt=req.user_prompt,
                )
                self._check_cancelled(job_id, cancel_ev)
                assert rep.experiment_id is not None
                axis_id, base_score, delta, promoted, rolled_back = (
                    scheduler.get_last_round_comparison(track_id, req.benchmark_id)
                )
                summary = TrackRunRoundSummary(
                    round=idx,
                    experiment_id=rep.experiment_id,
                    valid=rep.valid,
                    primary_score=rep.primary_score,
                    effective_fps=rep.effective_fps,
                    peak_vram_mb=rep.peak_vram_mb,
                    code_commit_hash=rep.repro.code_commit_hash,
                    axis_id=axis_id,
                    baseline_score=base_score,
                    score_delta=round(delta, 6),
                    promoted=promoted,
                    rolled_back=rolled_back,
                )
                round_summaries.append(summary)
                self._store.append_progress(
                    job_id,
                    float(idx) / float(req.rounds),
                    f"Completed round {idx}/{req.rounds}",
                    payload={
                        "round": idx,
                        "experiment_id": rep.experiment_id,
                        "axis_id": axis_id,
                        "promoted": promoted,
                        "rolled_back": rolled_back,
                    },
                )

            result = TrackRunResult(
                track_id=track_id,
                benchmark_id=req.benchmark_id,
                island_id=req.island_id,
                rounds=tuple(round_summaries),
            )
            self._store.complete_job(
                job_id,
                result.model_dump(mode="json"),
                f"Completed {req.rounds} RSI evolution round(s)",
            )
        except _JobCancelledError:
            self._store.mark_cancelled(job_id, "RSI evolution run cancelled")
        except (RsiBaseError, OSError, ValueError) as exc:
            if cancel_ev.is_set():
                self._store.mark_cancelled(job_id, "RSI evolution run cancelled")
                return
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="TRACK_RUN_FAILED",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        except Exception as exc:
            if cancel_ev.is_set():
                self._store.mark_cancelled(job_id, "RSI evolution run cancelled")
                return
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="INTERNAL_ERROR",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        finally:
            self._cleanup_job_tracking(job_id)

    def _run_external_repo_evolution(
        self,
        job_id: str,
        spec: ExternalRepoMountSpec,
        req: ExternalRepoRunRequest,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            running = self._store.mark_running(
                job_id, f"Starting external repo loop for {spec.repo_id}"
            )
            if running.status == "cancelled":
                return
            self._check_cancelled(job_id, cancel_ev)

            env_vars = resolve_runtime_env(
                env_file=self._repo_root / ".env",
                cli_overrides={
                    "RSI_PROVIDER": "mock" if req.mock else req.provider,
                    "RSI_LOCAL_CLI_AGENT": req.cli_agent,
                },
            )
            raw_cfg = load_system_config(self._repo_root / "configs" / "system.yaml")
            pricing_cfg = load_pricing_config(self._repo_root / "configs" / "pricing.yaml")
            system_cfg = apply_runtime_overrides(
                raw_cfg,
                env_vars=env_vars,
                run_budget_usd=(req.run_budget_usd if not req.mock else None),
            )
            workspace_root, ledger_path = self._resolve_workspace_and_ledger(system_cfg)
            workspace_root.mkdir(parents=True, exist_ok=True)
            resolved_cfg = system_cfg.model_copy(
                update={
                    "workspace_root": str(workspace_root),
                    "ledger_db_path": str(ledger_path),
                }
            )

            adapter = ExternalRepoAdapter(
                hardware_monitor=_JobHardwareMonitor(self, job_id, cancel_ev),
                train_timeout_sec=resolved_cfg.sandbox_train_timeout_sec,
                poll_interval_sec=resolved_cfg.hardware_poll_interval_sec,
            )
            confirm_seeds = spec.resource_constraints.confirm_seeds
            primary_seed = confirm_seeds[0] if confirm_seeds else None
            baseline_commit = adapter.init_or_mirror_repo(
                spec, workspace_root, self._repo_root, allow_mock_seed=req.mock
            )
            base_wt = adapter.prepare_generation_worktree(spec, workspace_root, 0, baseline_commit)
            base_run_dir = workspace_root / "external_repos" / spec.repo_id / "runs" / "gen-0"
            _base_tel, baseline_metrics = adapter.run_training_entrypoint(
                spec,
                base_wt,
                base_run_dir,
                mock=req.mock,
                workspace_root=workspace_root,
                repo_root=self._repo_root,
                seed=primary_seed,
            )
            self._check_cancelled(job_id, cancel_ev)

            ledger = SqliteLedger(ledger_path)
            kdb_path = workspace_root / "knowledge.sqlite"
            retriever = KnowledgeRetriever(kdb_path) if kdb_path.is_file() else None
            harness_dirs = {tid: tspec.harness_dir for tid, tspec in resolved_cfg.tracks.items()}
            harness_registry = HarnessRegistry(
                workspace_root, self._repo_root, harness_dirs=harness_dirs
            )
            active_harness = harness_registry.init_or_open(spec.track_id)
            harness_files = harness_registry.load_harness(spec.track_id, active_harness)

            eff_provider = (
                "mock"
                if req.mock
                else (req.provider or env_vars.get("RSI_PROVIDER") or "local_cli").strip().lower()
            )
            eff_agent = (
                (req.cli_agent or env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy")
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
            if req.model is not None:
                active_model = req.model
            elif eff_provider == "mock":
                active_model = "mock-coding"
            elif eff_provider == "local_cli":
                cand_model = f"local-cli/{eff_agent}"
                active_model = (
                    cand_model if cand_model in pricing_cfg.models else "local-cli/custom"
                )
            elif eff_provider == "anthropic":
                active_model = "claude-3-5-haiku-20241022"
            else:
                active_model = "gpt-4o-mini"
            planner = CloudPlanner(
                router,
                model=active_model,
                max_schema_retries=resolved_cfg.max_schema_retries,
            )

            generations: list[GenerationComparisonResult] = []
            generation_history: list[str] = []
            last_failure_context = ""
            pending_recovery = False
            any_target_reached = False
            for gen_idx in range(1, req.rounds + 1):
                self._check_cancelled(job_id, cancel_ev)
                self.apply_mock_delay(req, cancel_event=cancel_ev)

                axis = spec.mutable_axes[(gen_idx - 1) % len(spec.mutable_axes)]
                cand_wt = adapter.prepare_generation_worktree(
                    spec, workspace_root, gen_idx, baseline_commit
                )
                file_contents = {
                    rel: (cand_wt / rel).read_text(encoding="utf-8")
                    for rel in axis.mutable_files
                    if (cand_wt / rel).is_file()
                }
                if req.mock:
                    target_file = axis.mutable_files[0]
                    raw_src = file_contents.get(target_file, "")
                    if target_file.endswith(".md"):
                        mutated = _mutate_md_evolve_body(raw_src, gen_idx)
                    elif target_file.endswith((".yaml", ".yml", ".toml", ".json")):
                        mutated = _mutate_config_evolve_body(raw_src, gen_idx)
                    else:
                        mutated = _mutate_py_evolve_body(raw_src, gen_idx)
                    edit = FileEditProposal(
                        target_file=target_file,
                        evolve_block_content=mutated,
                        rationale=f"Mock external repo gen {gen_idx} on {axis.axis_id}",
                    )
                else:
                    notes_parts = [
                        f"external_repo={spec.repo_id};generation={gen_idx};axis={axis.axis_id}"
                    ]
                    if baseline_metrics.train_loss is not None:
                        notes_parts.append(f"train_loss={baseline_metrics.train_loss:.6f}")
                    if baseline_metrics.val_loss is not None:
                        notes_parts.append(f"val_loss={baseline_metrics.val_loss:.6f}")
                    if baseline_metrics.peak_vram_mb > 0.0:
                        notes_parts.append(f"peak_vram_mb={baseline_metrics.peak_vram_mb:.1f}")
                    if baseline_metrics.elapsed_sec > 0.0:
                        notes_parts.append(f"elapsed_sec={baseline_metrics.elapsed_sec:.2f}")
                    for metric_label, metric_val in (
                        ("format_compliance", baseline_metrics.format_compliance_rate),
                        ("hallucination_rate", baseline_metrics.hallucination_rate),
                        ("general_retention", baseline_metrics.general_retention_score),
                        ("visual_grounding_acc", baseline_metrics.visual_grounding_acc),
                        ("concept_presence_acc", baseline_metrics.concept_presence_acc),
                        ("retrieval_recall_at_k", baseline_metrics.retrieval_recall_at_k),
                        ("map_50", baseline_metrics.map_50),
                        ("map_50_95", baseline_metrics.map_50_95),
                        ("miou", baseline_metrics.miou),
                        ("dice", baseline_metrics.dice),
                        ("top1_acc", baseline_metrics.top1_accuracy),
                        ("top5_acc", baseline_metrics.top5_accuracy),
                    ):
                        if metric_val is not None:
                            notes_parts.append(f"{metric_label}={metric_val:.4f}")
                    rc = spec.resource_constraints
                    rc_parts: list[str] = []
                    if rc.max_vram_mb is not None:
                        rc_parts.append(f"max_vram_mb={rc.max_vram_mb:.1f}")
                    if rc.max_train_time_sec is not None:
                        rc_parts.append(f"max_train_time_sec={rc.max_train_time_sec:.1f}")
                    if rc.min_effective_fps is not None:
                        rc_parts.append(f"min_fps={rc.min_effective_fps:.1f}")
                    if rc.max_hallucination_rate is not None:
                        rc_parts.append(f"max_hallucination={rc.max_hallucination_rate:.3f}")
                    if rc.min_format_compliance_rate is not None:
                        rc_parts.append(f"min_format={rc.min_format_compliance_rate:.3f}")
                    if rc.min_general_retention_score is not None:
                        rc_parts.append(f"min_retention={rc.min_general_retention_score:.3f}")
                    if rc.target_primary_score is not None:
                        rc_parts.append(f"target={rc.target_primary_score:.4f}")
                    if rc.min_promotion_delta > 0.0:
                        rc_parts.append(f"min_delta={rc.min_promotion_delta:.4f}")
                    if rc.max_oom_retries > 0:
                        rc_parts.append(f"max_oom_retries={rc.max_oom_retries}")
                    if rc_parts:
                        notes_parts.append(f"resource_limits={{{','.join(rc_parts)}}}")
                    if baseline_metrics.aux_metrics:
                        aux_str = ",".join(
                            f"{k}={v:.4f}"
                            for k, v in sorted(baseline_metrics.aux_metrics.items())
                        )
                        notes_parts.append(f"aux={{{aux_str}}}")
                    if spec.constraints_hint:
                        notes_parts.append(f"constraints={spec.constraints_hint}")
                    if last_failure_context:
                        notes_parts.append(f"last_failure={last_failure_context}")
                    if generation_history:
                        notes_parts.append(f"history=[{'; '.join(generation_history[-3:])}]")

                    retrieved_triplets: tuple[EvolutionDiffTriplet, ...] = ()
                    if retriever is not None:
                        top_buckets = sorted(
                            baseline_metrics.error_buckets.items(),
                            key=lambda kv: kv[1],
                            reverse=True,
                        )
                        if top_buckets:
                            query_terms = " ".join(k for k, v in top_buckets[:3] if v > 0)
                            if query_terms:
                                retrieved_triplets = tuple(
                                    retriever.retrieve_for_slice(
                                        query_terms, track_id=spec.track_id, limit=3
                                    )
                                )

                    slice_summary = FailureSliceSummary(
                        track_id=spec.track_id,
                        benchmark_id=spec.repo_id,
                        total_samples=sum(baseline_metrics.error_buckets.values()),
                        error_buckets=dict(baseline_metrics.error_buckets),
                        avg_primary_score=baseline_metrics.primary_score,
                        notes=";".join(notes_parts),
                        user_prompt=req.user_prompt,
                    )
                    hyp = planner.propose_edit(
                        track_id=spec.track_id,
                        benchmark_id=spec.repo_id,
                        axis_id=axis.axis_id,
                        parent_commit=baseline_commit,
                        allowed_files=axis.mutable_files,
                        file_contents=file_contents,
                        slice_summary=slice_summary,
                        retrieved_triplets=retrieved_triplets,
                        harness_files=harness_files,
                    )
                    edit = hyp.edit

                cand_commit = adapter.apply_file_edit(cand_wt, edit, axis.mutable_files)
                run_dir = (
                    workspace_root / "external_repos" / spec.repo_id / "runs" / f"gen-{gen_idx}"
                )
                valid = True
                failure_summary = ""
                smoke_passed: bool | None = None
                oom_backoff_attempts = 0
                seed_scores: tuple[float, ...] = ()
                try:
                    _tel, cand_metrics, smoke_passed, oom_backoff_attempts = (
                        adapter.run_training_with_oom_backoff(
                            spec,
                            cand_wt,
                            run_dir,
                            active_mutable_files=axis.mutable_files,
                            mock=req.mock,
                            workspace_root=workspace_root,
                            repo_root=self._repo_root,
                            seed=primary_seed,
                        )
                    )
                    if oom_backoff_attempts > 0 and (cand_wt / ".git").exists():
                        rev_proc = subprocess.run(
                            ["git", "rev-parse", "HEAD"],
                            cwd=cand_wt,
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        if rev_proc.returncode == 0 and rev_proc.stdout.strip():
                            cand_commit = rev_proc.stdout.strip()
                    if primary_seed is not None:
                        seed_scores = (cand_metrics.primary_score,)
                except ExternalTrainingFailure as exc:
                    self._check_cancelled(job_id, cancel_ev)
                    valid = False
                    if exc.category == "smoke_failed":
                        smoke_passed = False
                    failure_summary = (
                        f"category={exc.category};hint={exc.recovery_hint}"
                        + (f";tail={exc.redacted_log_tail[:240]}" if exc.redacted_log_tail else "")
                    )
                    fallback_score = (
                        0.0
                        if spec.metrics_mapping.higher_is_better
                        else round(
                            max(
                                baseline_metrics.primary_score * 2.0,
                                baseline_metrics.primary_score + 1.0,
                            ),
                            6,
                        )
                    )
                    cand_metrics = baseline_metrics.model_copy(
                        update={
                            "primary_score": fallback_score,
                            "peak_vram_mb": exc.peak_vram_mb,
                            "elapsed_sec": exc.elapsed_sec,
                            "error_buckets": {f"train_{exc.category}": 1},
                        }
                    )
                except (RuntimeError, ValueError, OSError) as exc:
                    self._check_cancelled(job_id, cancel_ev)
                    valid = False
                    safe_msg = sanitize_text_for_api(str(exc), repo_root=self._repo_root)[:240]
                    failure_summary = f"category=runtime_error;detail={safe_msg}"
                    fallback_score = (
                        0.0
                        if spec.metrics_mapping.higher_is_better
                        else round(
                            max(
                                baseline_metrics.primary_score * 2.0,
                                baseline_metrics.primary_score + 1.0,
                            ),
                            6,
                        )
                    )
                    cand_metrics = baseline_metrics.model_copy(
                        update={
                            "primary_score": fallback_score,
                            "error_buckets": {"train_runtime_error": 1},
                        }
                    )

                self._check_cancelled(job_id, cancel_ev)

                if valid and not req.mock and len(confirm_seeds) >= 2:
                    raw_d = cand_metrics.primary_score - baseline_metrics.primary_score
                    eff_d = raw_d if spec.metrics_mapping.higher_is_better else -raw_d
                    seed0_vetoes = adapter.evaluate_resource_vetoes(spec, cand_metrics)
                    if (
                        not seed0_vetoes
                        and eff_d > spec.resource_constraints.min_promotion_delta
                    ):
                        collected: list[float] = [cand_metrics.primary_score]
                        seed_metrics_list = [cand_metrics]
                        for extra_seed in confirm_seeds[1:]:
                            self._check_cancelled(job_id, cancel_ev)
                            try:
                                _s_tel, s_metrics, _s_smoke, _s_oom = (
                                    adapter.run_training_with_oom_backoff(
                                        spec,
                                        cand_wt,
                                        run_dir / f"seed_{extra_seed}",
                                        active_mutable_files=axis.mutable_files,
                                        mock=False,
                                        workspace_root=workspace_root,
                                        repo_root=self._repo_root,
                                        seed=extra_seed,
                                        run_smoke=False,
                                    )
                                )
                                if _s_oom > 0:
                                    oom_backoff_attempts += _s_oom
                                    if (cand_wt / ".git").exists():
                                        rev_proc = subprocess.run(
                                            ["git", "rev-parse", "HEAD"],
                                            cwd=cand_wt,
                                            capture_output=True,
                                            text=True,
                                            check=False,
                                        )
                                        if rev_proc.returncode == 0 and rev_proc.stdout.strip():
                                            cand_commit = rev_proc.stdout.strip()
                                collected.append(s_metrics.primary_score)
                                seed_metrics_list.append(s_metrics)
                            except ExternalTrainingFailure as exc:
                                self._check_cancelled(job_id, cancel_ev)
                                valid = False
                                failure_summary = (
                                    f"category=confirm_seed_{extra_seed}_{exc.category}"
                                    + (
                                        f";tail={exc.redacted_log_tail[:180]}"
                                        if exc.redacted_log_tail
                                        else ""
                                    )
                                )
                                break
                            except (RuntimeError, ValueError, OSError) as exc:
                                self._check_cancelled(job_id, cancel_ev)
                                valid = False
                                safe_msg = sanitize_text_for_api(
                                    str(exc), repo_root=self._repo_root
                                )[:180]
                                failure_summary = (
                                    f"category=confirm_seed_{extra_seed}_runtime_error;"
                                    f"detail={safe_msg}"
                                )
                                break
                        seed_scores = tuple(collected)
                        if valid and len(collected) == len(confirm_seeds):
                            mean_score = sum(collected) / float(len(collected))
                            agg_buckets: dict[str, int] = {}
                            for sm in seed_metrics_list:
                                for bk, bv in sm.error_buckets.items():
                                    agg_buckets[bk] = max(agg_buckets.get(bk, 0), bv)
                            hall_vals = [
                                m.hallucination_rate
                                for m in seed_metrics_list
                                if m.hallucination_rate is not None
                            ]
                            fmt_vals = [
                                m.format_compliance_rate
                                for m in seed_metrics_list
                                if m.format_compliance_rate is not None
                            ]
                            ret_vals = [
                                m.general_retention_score
                                for m in seed_metrics_list
                                if m.general_retention_score is not None
                            ]
                            rc_agg = spec.resource_constraints
                            agg_hall = (
                                None
                                if (
                                    rc_agg.max_hallucination_rate is not None
                                    and len(hall_vals) < len(seed_metrics_list)
                                )
                                else (max(hall_vals) if hall_vals else None)
                            )
                            agg_fmt = (
                                None
                                if (
                                    rc_agg.min_format_compliance_rate is not None
                                    and len(fmt_vals) < len(seed_metrics_list)
                                )
                                else (min(fmt_vals) if fmt_vals else None)
                            )
                            agg_ret = (
                                None
                                if (
                                    rc_agg.min_general_retention_score is not None
                                    and len(ret_vals) < len(seed_metrics_list)
                                )
                                else (min(ret_vals) if ret_vals else None)
                            )
                            cand_metrics = cand_metrics.model_copy(
                                update={
                                    "primary_score": round(mean_score, 6),
                                    "peak_vram_mb": max(m.peak_vram_mb for m in seed_metrics_list),
                                    "elapsed_sec": max(m.elapsed_sec for m in seed_metrics_list),
                                    "effective_fps": min(
                                        m.effective_fps for m in seed_metrics_list
                                    ),
                                    "hallucination_rate": agg_hall,
                                    "format_compliance_rate": agg_fmt,
                                    "general_retention_score": agg_ret,
                                    "error_buckets": agg_buckets,
                                }
                            )

                cmp_res = adapter.compare_and_ratchet(
                    spec,
                    workspace_root,
                    generation=gen_idx,
                    axis_id=axis.axis_id,
                    candidate_commit=cand_commit,
                    candidate_metrics=cand_metrics,
                    baseline_metrics=baseline_metrics,
                    valid=valid,
                    failure_summary=failure_summary,
                    recovered_from_error=(valid and pending_recovery),
                    smoke_passed=smoke_passed,
                    oom_backoff_attempts=oom_backoff_attempts,
                    seed_scores=seed_scores,
                )
                if not valid:
                    last_failure_context = failure_summary
                    pending_recovery = True
                elif cmp_res.veto_reasons:
                    last_failure_context = f"veto={','.join(cmp_res.veto_reasons)}"
                    pending_recovery = True
                else:
                    last_failure_context = ""
                    pending_recovery = False

                if cmp_res.promoted:
                    baseline_metrics = cand_metrics
                    baseline_commit = cand_commit
                if cmp_res.target_reached:
                    any_target_reached = True
                outcome_tag = "promoted" if cmp_res.promoted else "rolled_back"
                generation_history.append(
                    f"gen{gen_idx}:{axis.axis_id}:{outcome_tag}({cmp_res.score_delta:+.6f})"
                )
                generations.append(cmp_res)
                self._store.append_progress(
                    job_id,
                    float(gen_idx) / float(req.rounds),
                    cmp_res.reason,
                    payload={
                        "generation": gen_idx,
                        "axis_id": axis.axis_id,
                        "promoted": cmp_res.promoted,
                        "rolled_back": cmp_res.rolled_back,
                        "veto_reasons": list(cmp_res.veto_reasons),
                        "target_reached": cmp_res.target_reached,
                        "recovered_from_error": cmp_res.recovered_from_error,
                        "smoke_passed": cmp_res.smoke_passed,
                        "oom_backoff_attempts": cmp_res.oom_backoff_attempts,
                        "seed_scores": list(cmp_res.seed_scores),
                    },
                )
                if req.stop_on_target and cmp_res.target_reached:
                    self._store.append_progress(
                        job_id,
                        1.0,
                        f"Target metric reached at generation {gen_idx}; stopping early for export",
                        payload={"generation": gen_idx, "target_reached": True},
                    )
                    break

            hard_case_feedback = adapter.build_hard_case_feedback(
                spec,
                workspace_root,
                generations,
                baseline_metrics,
            )
            result = ExternalRepoRunResult(
                repo_id=spec.repo_id,
                track_id=spec.track_id,
                generations=tuple(generations),
                final_baseline_score=baseline_metrics.primary_score,
                final_baseline_commit=baseline_commit,
                target_reached=any_target_reached,
                higher_is_better=spec.metrics_mapping.higher_is_better,
                hard_case_feedback=hard_case_feedback,
            )
            self._check_cancelled(job_id, cancel_ev)
            # Auto-codify & lock once a live external repo pipeline completes successfully.
            if not req.mock and spec.pipeline_status != "codified_locked":
                reg_path = workspace_root / "external_repos_registry.json"
                with EXTERNAL_REPO_REGISTRY_LOCK:
                    if reg_path.is_file():
                        raw_reg = json.loads(reg_path.read_text(encoding="utf-8"))
                        if isinstance(raw_reg, dict) and spec.repo_id in raw_reg:
                            latest_spec = ExternalRepoMountSpec.model_validate(
                                raw_reg[spec.repo_id]
                            )
                            if latest_spec.pipeline_status != "codified_locked":
                                locked = latest_spec.model_copy(
                                    update={
                                        "pipeline_status": "codified_locked",
                                        "codified_profile_sha256": (
                                            latest_spec.compute_profile_sha256()
                                        ),
                                    }
                                )
                                raw_reg[spec.repo_id] = locked.model_dump(mode="json")
                                atomic_write_json(reg_path, raw_reg)
            completed_gens = len(generations)
            self._store.complete_job(
                job_id,
                result.model_dump(mode="json"),
                f"Completed {completed_gens} external generation(s) for {spec.repo_id}",
            )
        except _JobCancelledError:
            self._store.mark_cancelled(job_id, "External repo run cancelled")
        except (RsiBaseError, OSError, ValueError) as exc:
            if cancel_ev.is_set():
                self._store.mark_cancelled(job_id, "External repo run cancelled")
                return
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="EXTERNAL_REPO_RUN_FAILED",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        except Exception as exc:
            if cancel_ev.is_set():
                self._store.mark_cancelled(job_id, "External repo run cancelled")
                return
            self._store.fail_job(
                job_id,
                ApiErrorDetail(
                    code="INTERNAL_ERROR",
                    message=sanitize_text_for_api(str(exc), repo_root=self._repo_root),
                ),
            )
        finally:
            self._cleanup_job_tracking(job_id)

    def shutdown(self) -> None:
        """Signal cooperative cancel on all active jobs and terminate active subprocess trees."""
        with self._lock:
            self._shutting_down = True
            events = list(self._cancel_events.values())
            procs = list(self._active_procs.values())
        for ev in events:
            ev.set()
        for proc in procs:
            terminate_process_tree(proc)
        self._executor.shutdown(wait=True, cancel_futures=True)
        self._store.cancel_queued_on_shutdown()


__all__ = ["ApiJobManager"]
