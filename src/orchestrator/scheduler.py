"""M8 explicit FSM alternating-axis scheduler and crash self-healer (R-M8-HEAL)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from src.contracts.exceptions import PatchValidationError, ReadOnlyViolationError
from src.contracts.interfaces.s1_outer import HarnessRegistryProtocol, PlannerProtocol
from src.contracts.interfaces.s2_knowledge import KnowledgeRetrieverProtocol
from src.contracts.interfaces.s3_orchestrator import (
    IslandRatchetProtocol,
    PatchEngineProtocol,
)
from src.contracts.interfaces.s6_runtime import (
    JudgeAdapterProtocol,
    LedgerProtocol,
    LedgerQueryProtocol,
    SandboxRunnerProtocol,
)
from src.contracts.schemas.common import AbArm, ReproQuadruple, TrackId
from src.contracts.schemas.config import (
    BenchmarkSpec,
    EffectiveRunConfig,
    ExtrapolationBenchConfig,
    SystemConfig,
    TrackScheduleConfig,
)
from src.contracts.schemas.eval_report import EvalReport, is_better_frontier_candidate
from src.contracts.schemas.hypothesis import FailureSliceSummary


def _canonical_constraints_sha256(benchmark: BenchmarkSpec) -> str:
    payload = {
        "benchmark_id": benchmark.benchmark_id,
        "max_vram_mb": benchmark.max_vram_mb,
        "min_fps": benchmark.min_fps,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_SAFE_ISLAND_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_GIT_TIMEOUT_SEC: float = 30.0


def _git_head_sha(worktree_dir: Path) -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=worktree_dir,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_GIT_TIMEOUT_SEC,
    )
    return proc.stdout.strip()


def _reset_worktree_hard(worktree_dir: Path, commit_sha: str) -> None:
    subprocess.run(
        ["git", "reset", "--hard", commit_sha],
        cwd=worktree_dir,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_GIT_TIMEOUT_SEC,
    )
    subprocess.run(
        ["git", "clean", "-fd"],
        cwd=worktree_dir,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_GIT_TIMEOUT_SEC,
    )


def _read_safe_worktree_file(worktree_dir: Path, rel: str) -> str:
    wt_resolved = worktree_dir.resolve()
    target = worktree_dir / rel
    curr = target
    while curr != worktree_dir:
        if curr.is_symlink():
            raise ReadOnlyViolationError(f"Symlink forbidden in worktree file: {rel!r}")
        if curr.parent == curr:
            break
        curr = curr.parent
    resolved = target.resolve()
    if not resolved.is_relative_to(wt_resolved) or not resolved.is_file():
        raise ReadOnlyViolationError(f"Target file outside worktree: {rel!r}")
    return resolved.read_text(encoding="utf-8")


def _parse_ab_rev_id(dir_name: str) -> int | None:
    for prefix in ("ab-base-r", "ab-cand-r"):
        if dir_name.startswith(prefix):
            suffix = dir_name[len(prefix) :]
            if suffix.isdigit():
                return int(suffix)
    return None


class OrchestratorScheduler:
    """Explicit FSM alternating-axis scheduler, A/B driver, and startup crash healer."""

    def __init__(
        self,
        config: SystemConfig,
        schedule: TrackScheduleConfig,
        benchmarks: ExtrapolationBenchConfig,
        repo_root: Path,
        ledger: LedgerProtocol,
        ratchet: IslandRatchetProtocol,
        patch_engine: PatchEngineProtocol,
        sandbox_runner: SandboxRunnerProtocol,
        judge_adapter: JudgeAdapterProtocol,
        planner: PlannerProtocol,
        harness_registry: HarnessRegistryProtocol,
        retriever: KnowledgeRetrieverProtocol | None = None,
        mock: bool = False,
    ) -> None:
        self._config = config
        self._schedule = schedule
        self._benchmarks = benchmarks
        self._repo_root = repo_root
        self._ledger = ledger
        self._ratchet = ratchet
        self._patch_engine = patch_engine
        self._sandbox_runner = sandbox_runner
        self._judge_adapter = judge_adapter
        self._planner = planner
        self._harness_registry = harness_registry
        self._retriever = retriever
        self._mock = mock
        self._workspace_root = self._resolve_repo_path(config.workspace_root)
        self._last_reports: dict[tuple[TrackId, str, AbArm], EvalReport] = {}
        self._incumbents: dict[tuple[TrackId, str], tuple[EvalReport, int]] = {}
        self._last_comparisons: dict[
            tuple[TrackId, str, AbArm], tuple[str, float, float, bool, bool]
        ] = {}
        self._hydrated_pairs: set[tuple[TrackId, str]] = set()

    def _hydrate_incumbent_from_ledger(
        self,
        track_id: TrackId,
        benchmark_id: str,
        frontier_sha: str,
    ) -> None:
        key = (track_id, benchmark_id)
        if key in self._hydrated_pairs:
            return
        self._hydrated_pairs.add(key)
        if not isinstance(self._ledger, LedgerQueryProtocol):
            return

        valid_exps, _ = self._ledger.query_experiments(
            track_id=track_id,
            benchmark_id=benchmark_id,
            valid_only=True,
            limit=100,
            offset=0,
        )
        matched_frontier = [e for e in valid_exps if e.code_commit_hash == frontier_sha]
        inc_pool = (
            matched_frontier
            if matched_frontier
            else [e for e in valid_exps if e.ab_arm == "none"]
        )
        if inc_pool and key not in self._incumbents:
            best_rec = max(
                inc_pool,
                key=lambda r: (
                    r.primary_score,
                    r.effective_fps,
                    -r.peak_vram_mb,
                    -r.experiment_id,
                ),
            )
            best_detail = self._ledger.get_experiment(best_rec.experiment_id)
            if best_detail is not None:
                inc_report = EvalReport(
                    experiment_id=best_detail.experiment_id,
                    track_id=best_detail.track_id,
                    benchmark_id=best_detail.benchmark_id,
                    island_id=best_detail.island_id,
                    primary_score=best_detail.primary_score,
                    effective_fps=best_detail.effective_fps,
                    peak_vram_mb=best_detail.peak_vram_mb,
                    vram_scope=best_detail.vram_scope,
                    valid=best_detail.valid,
                    veto_reasons=best_detail.veto_reasons,
                    error_buckets=dict(best_detail.error_buckets),
                    applied_constraints_sha256=best_detail.applied_constraints_sha256,
                    repro=ReproQuadruple(
                        code_commit_hash=best_detail.code_commit_hash,
                        harness_commit_hash=best_detail.harness_commit_hash,
                        eval_manifest_sha256=best_detail.eval_manifest_sha256,
                        config_sha256=best_detail.config_sha256,
                    ),
                    ab_arm=best_detail.ab_arm,
                    meta_revision_id=best_detail.meta_revision_id,
                )
                self._incumbents[key] = (inc_report, best_detail.experiment_id)

        last_key: tuple[TrackId, str, AbArm] = (track_id, benchmark_id, "none")
        if last_key not in self._last_reports:
            recent_exps, _ = self._ledger.query_experiments(
                track_id=track_id,
                benchmark_id=benchmark_id,
                valid_only=False,
                ab_arm="none",
                limit=1,
                offset=0,
            )
            if recent_exps:
                detail = self._ledger.get_experiment(recent_exps[0].experiment_id)
                if detail is not None:
                    self._last_reports[last_key] = EvalReport(
                        experiment_id=detail.experiment_id,
                        track_id=detail.track_id,
                        benchmark_id=detail.benchmark_id,
                        island_id=detail.island_id,
                        primary_score=detail.primary_score,
                        effective_fps=detail.effective_fps,
                        peak_vram_mb=detail.peak_vram_mb,
                        vram_scope=detail.vram_scope,
                        valid=detail.valid,
                        veto_reasons=detail.veto_reasons,
                        error_buckets=dict(detail.error_buckets),
                        applied_constraints_sha256=detail.applied_constraints_sha256,
                        repro=ReproQuadruple(
                            code_commit_hash=detail.code_commit_hash,
                            harness_commit_hash=detail.harness_commit_hash,
                            eval_manifest_sha256=detail.eval_manifest_sha256,
                            config_sha256=detail.config_sha256,
                        ),
                        ab_arm=detail.ab_arm,
                        meta_revision_id=detail.meta_revision_id,
                    )
            else:
                baselines, _ = self._ledger.query_baselines(
                    track_id=track_id,
                    benchmark_id=benchmark_id,
                    limit=1,
                    offset=0,
                )
                if baselines:
                    b = baselines[0]
                    self._last_reports[last_key] = EvalReport(
                        track_id=b.track_id,
                        benchmark_id=b.benchmark_id,
                        island_id="baseline",
                        primary_score=b.primary_score,
                        effective_fps=b.effective_fps,
                        peak_vram_mb=b.peak_vram_mb,
                        vram_scope=b.vram_scope,
                        valid=b.valid,
                        veto_reasons=b.veto_reasons,
                        error_buckets=dict(b.error_buckets),
                        applied_constraints_sha256=b.applied_constraints_sha256,
                        repro=ReproQuadruple(
                            code_commit_hash=b.code_commit_hash,
                            harness_commit_hash=b.harness_commit_hash,
                            eval_manifest_sha256=b.eval_manifest_sha256,
                            config_sha256=b.config_sha256,
                        ),
                    )

    def get_last_round_comparison(
        self,
        track_id: TrackId,
        benchmark_id: str,
    ) -> tuple[str, float, float, bool, bool]:
        """Return (axis_id, baseline_score, score_delta, promoted, rolled_back) for last round."""
        return self._last_comparisons.get(
            (track_id, benchmark_id, "none"), ("", 0.0, 0.0, False, False)
        )

    def _resolve_repo_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        return path if path.is_absolute() else self._repo_root / path

    def reconcile_on_startup(self, track_id: TrackId, benchmark_id: str) -> None:
        """Heal track_repo islands, A/B worktrees, and harness_repo from SQLite SSOT."""
        track_benchmarks = [
            spec.benchmark_id
            for spec in self._benchmarks.benchmarks.values()
            if spec.track_id == track_id
        ]
        if benchmark_id not in track_benchmarks:
            track_benchmarks.append(benchmark_id)
        self._ratchet.init_or_open(track_id, track_benchmarks)

        default_active = self._harness_registry.init_or_open(track_id)
        fsm_state = self._ledger.get_fsm_state(track_id, default_harness_commit=default_active)
        self._harness_registry.reconcile_active_ref(track_id, fsm_state.active_harness_commit)

        islands_dir = self._workspace_root / track_id.value / "islands"
        island_targets: dict[str, str] = {}
        orphan_ab_revs: set[int] = set()
        regular_prefix = f"island-{benchmark_id}-"

        if islands_dir.is_dir():
            frontier_sha = self._ratchet.get_frontier_commit(track_id, benchmark_id)
            for entry in sorted(islands_dir.iterdir()):
                if not entry.is_dir():
                    continue
                if entry.name.startswith(regular_prefix):
                    island_id = entry.name[len(regular_prefix) :]
                    target = self._ledger.get_latest_island_commit(
                        track_id, benchmark_id, island_id
                    )
                    island_targets[island_id] = target if target is not None else frontier_sha
                    continue

                ab_rev = _parse_ab_rev_id(entry.name)
                if ab_rev is None:
                    continue
                is_active_ab = (
                    fsm_state.status == "PENDING_AB_EVAL"
                    and fsm_state.pending_revision_id == ab_rev
                )
                if not is_active_ab:
                    orphan_ab_revs.add(ab_rev)
                    continue
                if fsm_state.ab_benchmark_id == benchmark_id:
                    target = self._ledger.get_latest_island_commit(
                        track_id, benchmark_id, entry.name
                    )
                    fallback = fsm_state.anchor_code_commit or frontier_sha
                    island_targets[entry.name] = target if target is not None else fallback

        for rev_id in sorted(orphan_ab_revs):
            self._ratchet.cleanup_ab_worktrees(track_id, rev_id)

        self._ratchet.reconcile_islands(track_id, benchmark_id, island_targets)

    def _verify_manifest(self) -> str:
        manifest_path = self._resolve_repo_path(self._config.eval_manifest_path)
        return self._sandbox_runner.verify_eval_manifest(
            self._repo_root,
            manifest_path,
            self._config.eval_manifest_anchor_sha256,
        )

    def _compute_config_sha256(self, track_id: TrackId) -> str:
        effective = EffectiveRunConfig(
            system=self._config,
            active_track=track_id,
            track_schedule=self._schedule,
            extrapolation_bench=self._benchmarks,
        )
        return effective.compute_config_sha256()

    def _prepare_cycle_worktree(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        island_id: str,
        ab_arm: AbArm,
        rev_id: int | None,
        anchor_code_commit: str | None,
    ) -> tuple[Path, str]:
        if ab_arm == "none":
            frontier_sha = self._ratchet.get_frontier_commit(track_id, benchmark_id)
            worktree_dir = self._ratchet.prepare_island(
                track_id, benchmark_id, island_id, frontier_sha
            )
            return worktree_dir, frontier_sha

        if rev_id is None:
            raise ValueError("meta_revision_id is required when ab_arm != 'none'")
        anchor_sha = anchor_code_commit or self._ratchet.get_frontier_commit(
            track_id, benchmark_id
        )
        ab_dir = self._workspace_root / track_id.value / "islands" / f"ab-{ab_arm}-r{rev_id}"
        if not (ab_dir / ".git").exists():
            base_dir, cand_dir = self._ratchet.prepare_ab_worktrees(track_id, rev_id, anchor_sha)
            worktree_dir = base_dir if ab_arm == "base" else cand_dir
        else:
            worktree_dir = ab_dir
        return worktree_dir, _git_head_sha(worktree_dir)

    def _build_slice_summary(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        axis_id: str,
        parent_commit: str,
        anchor_score: float,
        ab_arm: AbArm = "none",
        user_prompt: str = "",
    ) -> FailureSliceSummary:
        prev = self._last_reports.get((track_id, benchmark_id, ab_arm))
        last_cmp = self._last_comparisons.get((track_id, benchmark_id, ab_arm))
        gen_suffix = ""
        if last_cmp is not None:
            _last_axis, base_score, delta, promoted, _rolled = last_cmp
            outcome = "promoted" if promoted else "rolled_back"
            gen_suffix = (
                f";incumbent_score={base_score:.4f};last_outcome={outcome};last_delta={delta:+.4f}"
            )
        cleaned_prompt = user_prompt.strip()
        if prev is not None:
            veto_suffix = (
                f";prev_vetoes={','.join(prev.veto_reasons)}" if prev.veto_reasons else ""
            )
            return FailureSliceSummary(
                track_id=track_id,
                benchmark_id=benchmark_id,
                total_samples=sum(prev.error_buckets.values()),
                error_buckets=dict(prev.error_buckets),
                avg_primary_score=prev.primary_score,
                notes=f"axis={axis_id};parent={parent_commit[:12]}{gen_suffix}{veto_suffix}",
                user_prompt=cleaned_prompt,
            )
        return FailureSliceSummary(
            track_id=track_id,
            benchmark_id=benchmark_id,
            total_samples=0,
            error_buckets={},
            avg_primary_score=anchor_score,
            notes=f"axis={axis_id};parent={parent_commit[:12]}{gen_suffix}",
            user_prompt=cleaned_prompt,
        )

    def _should_advance_frontier(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        cand_report: EvalReport,
        cand_exp_id: int,
        prior_anchor_score: float,
    ) -> bool:
        if not cand_report.valid:
            return False
        inc_entry = self._incumbents.get((track_id, benchmark_id))
        if inc_entry is not None:
            inc_report, inc_exp_id = inc_entry
            return is_better_frontier_candidate(cand_report, cand_exp_id, inc_report, inc_exp_id)
        if prior_anchor_score <= 0.0:
            return True
        return cand_report.primary_score > prior_anchor_score

    def _merge_and_upsert_cursor(
        self,
        track_id: TrackId,
        benchmark_id: str,
        next_cursor: int,
        default_harness_commit: str,
    ) -> None:
        latest_fsm = self._ledger.get_fsm_state(
            track_id, default_harness_commit=default_harness_commit
        )
        updated_cursors = dict(latest_fsm.benchmark_axis_cursors)
        updated_cursors[benchmark_id] = next_cursor
        self._ledger.upsert_fsm_state(
            latest_fsm.model_copy(update={"benchmark_axis_cursors": updated_cursors})
        )

    def run_cycle(
        self,
        track_id: TrackId,
        benchmark_id: str,
        *,
        island_id: str = "island-0",
        ab_arm: AbArm = "none",
        meta_revision_id: int | None = None,
        user_prompt: str = "",
    ) -> EvalReport:
        """Execute one manifest-verified, axis-frozen proposal, sandbox, and judge cycle."""
        benchmark = self._benchmarks.benchmarks[benchmark_id]
        if benchmark.track_id != track_id:
            raise ValueError(
                f"Benchmark {benchmark_id!r} belongs to {benchmark.track_id.value!r}, "
                f"not {track_id.value!r}"
            )
        if not _SAFE_ISLAND_RE.match(island_id) or ".." in island_id:
            raise ReadOnlyViolationError(f"Unsafe island_id: {island_id!r}")
        track_spec = self._config.tracks[track_id]

        # Pre-trial manifest check (fail-closed before planner/sandbox/ledger)
        eval_manifest_sha256 = self._verify_manifest()
        config_sha256 = self._compute_config_sha256(track_id)

        default_active = self._harness_registry.init_or_open(track_id)
        fsm_state = self._ledger.get_fsm_state(track_id, default_harness_commit=default_active)
        axes = self._schedule.axes
        cycles_per_axis = self._schedule.max_cycles_per_axis
        total_slots = len(axes) * cycles_per_axis
        raw_cursor = fsm_state.benchmark_axis_cursors.get(benchmark_id, 0)
        axis = axes[(raw_cursor // cycles_per_axis) % len(axes)]
        next_cursor = raw_cursor if ab_arm == "base" else (raw_cursor + 1) % total_slots

        effective_rev_id = (
            meta_revision_id if meta_revision_id is not None else fsm_state.pending_revision_id
        )
        if ab_arm == "none":
            effective_rev_id = meta_revision_id
            effective_island_id = island_id
            harness_commit_hash = fsm_state.active_harness_commit
        elif ab_arm == "base":
            effective_island_id = (
                f"ab-base-r{effective_rev_id}"
                if (effective_rev_id is not None and island_id == "island-0")
                else island_id
            )
            harness_commit_hash = fsm_state.base_harness_commit or fsm_state.active_harness_commit
        else:
            effective_island_id = (
                f"ab-cand-r{effective_rev_id}"
                if (effective_rev_id is not None and island_id == "island-0")
                else island_id
            )
            harness_commit_hash = fsm_state.cand_harness_commit or fsm_state.active_harness_commit

        worktree_dir, parent_commit = self._prepare_cycle_worktree(
            track_id=track_id,
            benchmark_id=benchmark_id,
            island_id=effective_island_id,
            ab_arm=ab_arm,
            rev_id=effective_rev_id,
            anchor_code_commit=fsm_state.anchor_code_commit,
        )
        if ab_arm == "none":
            self._hydrate_incumbent_from_ledger(track_id, benchmark_id, parent_commit)

        harness_files = self._harness_registry.load_harness(track_id, harness_commit_hash)
        file_contents = {
            rel: _read_safe_worktree_file(worktree_dir, rel) for rel in axis.mutable_files
        }
        prior_anchor_score = self._ledger.get_anchor_frontier_score(track_id, benchmark_id)
        slice_summary = self._build_slice_summary(
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis.axis_id,
            parent_commit=parent_commit,
            anchor_score=prior_anchor_score,
            ab_arm=ab_arm,
            user_prompt=user_prompt,
        )

        if self._retriever is not None:
            bucket_terms = " ".join(slice_summary.error_buckets.keys())
            query_text = f"{benchmark_id} {axis.axis_id} {bucket_terms}".strip()
            retrieved_triplets = self._retriever.retrieve_for_slice(
                query_text, track_id=track_id, limit=5
            )
        else:
            retrieved_triplets = []

        hypothesis = self._planner.propose_edit(
            track_id=track_id,
            benchmark_id=benchmark_id,
            axis_id=axis.axis_id,
            parent_commit=parent_commit,
            allowed_files=axis.mutable_files,
            file_contents=file_contents,
            slice_summary=slice_summary,
            retrieved_triplets=retrieved_triplets,
            harness_files=harness_files,
        )

        patch_error: str | None = None
        new_commit_hash = parent_commit
        try:
            patch_res = self._patch_engine.apply_patch(
                worktree_dir, hypothesis.edit, axis.mutable_files
            )
            if not patch_res.applied or patch_res.new_commit_hash is None:
                patch_error = patch_res.error_message or "patch_not_applied"
            else:
                new_commit_hash = patch_res.new_commit_hash
        except PatchValidationError as exc:
            patch_error = str(exc)

        if patch_error is not None:
            invalid_repro = ReproQuadruple(
                code_commit_hash=parent_commit,
                harness_commit_hash=harness_commit_hash,
                eval_manifest_sha256=eval_manifest_sha256,
                config_sha256=config_sha256,
            )
            invalid_report = EvalReport(
                track_id=track_id,
                benchmark_id=benchmark_id,
                island_id=effective_island_id,
                primary_score=0.0,
                effective_fps=0.0,
                peak_vram_mb=0.0,
                vram_scope="cpu_mock_zero" if self._mock else "device_fallback",
                valid=False,
                veto_reasons=(f"patch_validation_failed:{patch_error}",),
                error_buckets={"patch_validation_failed": 1},
                applied_constraints_sha256=_canonical_constraints_sha256(benchmark),
                repro=invalid_repro,
                ab_arm=ab_arm,
                meta_revision_id=effective_rev_id,
            )
            exp_id = self._ledger.record_experiment(invalid_report, axis_id=axis.axis_id)
            self._merge_and_upsert_cursor(track_id, benchmark_id, next_cursor, default_active)
            recorded = invalid_report.model_copy(update={"experiment_id": exp_id})
            self._last_reports[(track_id, benchmark_id, ab_arm)] = recorded
            self._last_comparisons[(track_id, benchmark_id, ab_arm)] = (
                axis.axis_id,
                prior_anchor_score,
                0.0,
                False,
                True,
            )
            return recorded

        run_dir = (
            self._workspace_root
            / track_id.value
            / "runs"
            / f"{benchmark_id}_{effective_island_id}_{axis.axis_id}_{new_commit_hash[:12]}"
        )
        inputs_path = self._resolve_repo_path(benchmark.inputs_path)
        try:
            telemetry, predictions_path = self._sandbox_runner.run_two_phase(
                runner_module=track_spec.runner_module,
                workspace_worktree=worktree_dir,
                run_dir=run_dir,
                inputs_path=inputs_path,
                mock=self._mock,
            )
            repro = ReproQuadruple(
                code_commit_hash=new_commit_hash,
                harness_commit_hash=harness_commit_hash,
                eval_manifest_sha256=eval_manifest_sha256,
                config_sha256=config_sha256,
            )
            evaluated = self._judge_adapter.evaluate(
                benchmark=benchmark,
                predictions_path=predictions_path,
                telemetry=telemetry,
                repro=repro,
                island_id=effective_island_id,
                judge_module=track_spec.judge_module,
            )
        except Exception:
            if ab_arm != "none" and new_commit_hash != parent_commit:
                _reset_worktree_hard(worktree_dir, parent_commit)
            raise

        report = evaluated.model_copy(
            update={"ab_arm": ab_arm, "meta_revision_id": effective_rev_id}
        )

        # Post-trial manifest verification (fail-closed before ledger/frontier mutation)
        self._verify_manifest()

        if ab_arm != "none" and not report.valid and new_commit_hash != parent_commit:
            _reset_worktree_hard(worktree_dir, parent_commit)

        exp_id = self._ledger.record_experiment(report, axis_id=axis.axis_id)
        report = report.model_copy(update={"experiment_id": exp_id})
        self._merge_and_upsert_cursor(track_id, benchmark_id, next_cursor, default_active)
        self._last_reports[(track_id, benchmark_id, ab_arm)] = report

        inc_entry = self._incumbents.get((track_id, benchmark_id))
        baseline_score = inc_entry[0].primary_score if inc_entry is not None else prior_anchor_score
        promoted = False
        if ab_arm == "none" and self._should_advance_frontier(
            track_id=track_id,
            benchmark_id=benchmark_id,
            cand_report=report,
            cand_exp_id=exp_id,
            prior_anchor_score=prior_anchor_score,
        ):
            self._ratchet.advance_frontier(track_id, benchmark_id, new_commit_hash)
            self._incumbents[(track_id, benchmark_id)] = (report, exp_id)
            promoted = True

        score_delta = report.primary_score - baseline_score
        rolled_back = (ab_arm == "none") and (not promoted)
        self._last_comparisons[(track_id, benchmark_id, ab_arm)] = (
            axis.axis_id,
            baseline_score,
            score_delta,
            promoted,
            rolled_back,
        )
        return report


__all__ = ["OrchestratorScheduler"]
