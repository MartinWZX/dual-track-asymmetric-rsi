"""M3 paired A/B zero-intercept OLS meta-evolver with strict FSM and crash-safe exit."""

from __future__ import annotations

import threading
from collections.abc import Sequence

from src.contracts.exceptions import (
    MetaCooldownActiveError,
    MetaStateTransitionError,
    ReadOnlyViolationError,
)
from src.contracts.interfaces.s1_outer import HarnessRegistryProtocol
from src.contracts.interfaces.s3_orchestrator import IslandRatchetProtocol
from src.contracts.interfaces.s6_runtime import LedgerProtocol, LedgerQueryProtocol
from src.contracts.schemas.common import ReproQuadruple, RunStatus, TrackId
from src.contracts.schemas.config import SystemConfig
from src.contracts.schemas.eval_report import (
    EvalReport,
    ExperimentRecord,
    is_better_frontier_candidate,
)
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    HarnessRevisionProposal,
    MetaDecisionKind,
    MetaRevisionDecision,
)


def _compute_ols_slope(records: Sequence[ExperimentRecord], anchor_s0: float) -> float:
    """Compute zero-intercept OLS slope through (0, s_0) over running valid frontier."""
    n = len(records)
    running_frontier = anchor_s0
    weighted_sum = 0.0
    for step_idx, rec in enumerate(records, start=1):
        if rec.valid and rec.primary_score > running_frontier:
            running_frontier = rec.primary_score
        weighted_sum += step_idx * (running_frontier - anchor_s0)
    denom = n * (n + 1) * (2 * n + 1)
    return (6.0 * weighted_sum) / float(denom)


def _experiment_to_eval_report(rec: ExperimentRecord) -> EvalReport:
    return EvalReport(
        experiment_id=rec.experiment_id,
        track_id=rec.track_id,
        benchmark_id=rec.benchmark_id,
        island_id=rec.island_id,
        primary_score=rec.primary_score,
        effective_fps=rec.effective_fps,
        peak_vram_mb=rec.peak_vram_mb,
        vram_scope=rec.vram_scope,
        valid=rec.valid,
        applied_constraints_sha256="0" * 64,
        repro=ReproQuadruple(
            code_commit_hash=rec.code_commit_hash,
            harness_commit_hash=rec.harness_commit_hash,
            eval_manifest_sha256=rec.eval_manifest_sha256,
            config_sha256=rec.config_sha256,
        ),
        ab_arm=rec.ab_arm,
        meta_revision_id=rec.meta_revision_id,
    )


class MetaEvolver:
    """Paired A/B zero-intercept OLS meta-evolver managing outer harness revisions (R-M3-OLS)."""

    def __init__(
        self,
        config: SystemConfig,
        ledger: LedgerProtocol,
        harness_registry: HarnessRegistryProtocol,
        ratchet: IslandRatchetProtocol,
    ) -> None:
        self._config = config
        self._ledger = ledger
        self._harness_registry = harness_registry
        self._ratchet = ratchet
        self._rev_lock = threading.Lock()
        self._global_rev_counter: int = 0

    def _allocate_revision_id(self, track_id: TrackId, state: FsmStateRecord) -> int:
        with self._rev_lock:
            pending_floor = state.pending_revision_id or 0
            db_floor = 0
            if isinstance(self._ledger, LedgerQueryProtocol):
                existing, _ = self._ledger.query_meta_revisions(limit=1, offset=0)
                if existing:
                    db_floor = max(db_floor, existing[0].revision_id)
                for fsm in self._ledger.list_fsm_states().values():
                    if fsm.pending_revision_id is not None:
                        db_floor = max(db_floor, fsm.pending_revision_id)
            next_id = max(self._global_rev_counter, pending_floor, db_floor) + 1
            self._global_rev_counter = next_id
            return next_id

    def propose_revision(
        self,
        track_id: TrackId,
        benchmark_id: str,
        proposal: HarnessRevisionProposal,
    ) -> int:
        """Propose a candidate harness revision and enter PENDING_AB_EVAL if IDLE."""
        if self._config.outer_coordinator_frozen:
            raise ReadOnlyViolationError(
                "Part 1 (Outer Coordinator & Track-specific Systematic Prompts) "
                "is frozen and immutable by design"
            )
        if proposal.track_id != track_id or proposal.benchmark_id != benchmark_id:
            raise MetaStateTransitionError(
                f"Proposal ({proposal.track_id.value}, {proposal.benchmark_id}) does not match "
                f"({track_id.value}, {benchmark_id})"
            )

        default_active = self._harness_registry.init_or_open(track_id)
        state = self._ledger.get_fsm_state(track_id, default_harness_commit=default_active)

        if state.status == "PENDING_AB_EVAL":
            raise MetaStateTransitionError(
                f"Cannot propose revision for {track_id.value}: already in PENDING_AB_EVAL"
            )
        if state.status == "COOLDOWN":
            new_cooldown = max(0, state.cooldown_remaining - 1)
            if new_cooldown == 0:
                updated_state = state.model_copy(
                    update={
                        "status": "IDLE",
                        "cooldown_remaining": 0,
                        "consecutive_rollbacks": 0,
                    }
                )
            else:
                updated_state = state.model_copy(
                    update={
                        "status": "COOLDOWN",
                        "cooldown_remaining": new_cooldown,
                    }
                )
            self._ledger.upsert_fsm_state(updated_state)
            raise MetaCooldownActiveError(
                f"Cooldown active for {track_id.value}: remaining={new_cooldown}"
            )
        if state.status != "IDLE":
            raise MetaStateTransitionError(
                f"Unexpected FSM status {state.status!r} for {track_id.value}"
            )

        rev_id = self._allocate_revision_id(track_id, state)
        anchor_code_commit = self._ratchet.get_frontier_commit(track_id, benchmark_id)
        anchor_frontier = self._ledger.get_anchor_frontier_score(track_id, benchmark_id)
        base_harness_commit = state.active_harness_commit
        if base_harness_commit != default_active:
            self._harness_registry.reconcile_active_ref(track_id, base_harness_commit)
        cand_harness_commit = self._harness_registry.commit_candidate_revision(
            track_id, rev_id, proposal
        )
        self._ratchet.prepare_ab_worktrees(track_id, rev_id, anchor_code_commit)

        pending_state = state.model_copy(
            update={
                "status": "PENDING_AB_EVAL",
                "pending_revision_id": rev_id,
                "ab_benchmark_id": benchmark_id,
                "base_harness_commit": base_harness_commit,
                "cand_harness_commit": cand_harness_commit,
                "anchor_code_commit": anchor_code_commit,
                "anchor_frontier": anchor_frontier,
            }
        )
        self._ledger.upsert_fsm_state(pending_state)
        return rev_id

    def evaluate_pending_revision(
        self,
        track_id: TrackId,
        benchmark_id: str,
    ) -> MetaRevisionDecision:
        """Adjudicate an in-flight paired A/B harness revision via zero-intercept OLS."""
        if self._config.outer_coordinator_frozen:
            raise ReadOnlyViolationError(
                "Part 1 (Outer Coordinator & Track-specific Systematic Prompts) "
                "is frozen and immutable by design"
            )
        default_active = self._harness_registry.init_or_open(track_id)
        state = self._ledger.get_fsm_state(track_id, default_harness_commit=default_active)

        if state.status != "PENDING_AB_EVAL":
            raise MetaStateTransitionError(
                f"Cannot evaluate revision for {track_id.value}: status is {state.status!r}"
            )
        if state.ab_benchmark_id != benchmark_id:
            raise MetaStateTransitionError(
                f"Benchmark mismatch: pending={state.ab_benchmark_id!r}, got={benchmark_id!r}"
            )
        if (
            state.pending_revision_id is None
            or state.base_harness_commit is None
            or state.cand_harness_commit is None
        ):
            raise MetaStateTransitionError(
                f"Corrupt PENDING_AB_EVAL state for {track_id.value}: missing pending fields"
            )

        rev_id = state.pending_revision_id
        base_raw, cand_raw = self._ledger.get_ab_arm_experiments(track_id, benchmark_id, rev_id)
        base_records = sorted(base_raw, key=lambda r: r.experiment_id)
        cand_records = sorted(cand_raw, key=lambda r: r.experiment_id)

        common_n = min(len(base_records), len(cand_records))
        min_trials = self._config.min_trials
        if len(base_records) < min_trials or len(cand_records) < min_trials:
            r_valid_partial = (
                sum(1 for rec in cand_records[:common_n] if rec.valid) / float(common_n)
                if common_n > 0
                else 0.0
            )
            return MetaRevisionDecision(
                revision_id=rev_id,
                track_id=track_id,
                benchmark_id=benchmark_id,
                decision="INSUFFICIENT_TRIALS",
                k_base=0.0,
                k_cand=0.0,
                delta_k=0.0,
                r_valid=r_valid_partial,
                common_prefix_n=common_n,
                new_status="PENDING_AB_EVAL",
                new_active_harness_commit=state.active_harness_commit,
                best_frontier_commit=None,
                consecutive_rollbacks=state.consecutive_rollbacks,
                cooldown_remaining=state.cooldown_remaining,
            )

        w_base = base_records[:common_n]
        w_cand = cand_records[:common_n]
        s_0 = state.anchor_frontier

        k_base = _compute_ols_slope(w_base, s_0)
        k_cand = _compute_ols_slope(w_cand, s_0)
        delta_k = k_cand - k_base
        r_valid = sum(1 for rec in w_cand if rec.valid) / float(common_n)

        eps = self._config.slope_epsilon
        floor = self._config.min_valid_rate_floor

        decision_kind: MetaDecisionKind
        new_status: RunStatus
        if delta_k > eps and r_valid >= floor:
            decision_kind = "ACCEPT_MERGE"
            new_active_harness = state.cand_harness_commit
            new_rollbacks = 0
            new_cooldown = 0
            new_status = "IDLE"
        elif abs(delta_k) <= eps and r_valid >= floor:
            decision_kind = "REJECT_FLAT"
            new_active_harness = state.base_harness_commit
            new_rollbacks = state.consecutive_rollbacks
            new_cooldown = 0
            new_status = "IDLE"
        else:
            decision_kind = "ROLLBACK_REGRESSION"
            new_active_harness = state.base_harness_commit
            new_rollbacks = state.consecutive_rollbacks + 1
            if new_rollbacks >= self._config.max_consecutive_rollbacks:
                new_status = "COOLDOWN"
                new_cooldown = self._config.cooldown_cycles
            else:
                new_status = "IDLE"
                new_cooldown = 0

        best_frontier_commit: str | None = None
        best_cand = self._ledger.get_best_valid_ab_candidate(track_id, benchmark_id, rev_id)
        if best_cand is not None and best_cand.valid:
            if s_0 <= 0.0:
                best_frontier_commit = best_cand.code_commit_hash
            else:
                cand_report = _experiment_to_eval_report(best_cand)
                anchor_report = EvalReport(
                    experiment_id=0,
                    track_id=track_id,
                    benchmark_id=benchmark_id,
                    island_id="anchor",
                    primary_score=s_0,
                    effective_fps=best_cand.effective_fps,
                    peak_vram_mb=best_cand.peak_vram_mb,
                    vram_scope=best_cand.vram_scope,
                    valid=True,
                    applied_constraints_sha256="0" * 64,
                    repro=ReproQuadruple(
                        code_commit_hash=state.anchor_code_commit or best_cand.code_commit_hash,
                        harness_commit_hash=state.base_harness_commit,
                        eval_manifest_sha256=best_cand.eval_manifest_sha256,
                        config_sha256=best_cand.config_sha256,
                    ),
                )
                if is_better_frontier_candidate(
                    cand_report, best_cand.experiment_id, anchor_report, 0
                ):
                    best_frontier_commit = best_cand.code_commit_hash

        decision = MetaRevisionDecision(
            revision_id=rev_id,
            track_id=track_id,
            benchmark_id=benchmark_id,
            decision=decision_kind,
            k_base=k_base,
            k_cand=k_cand,
            delta_k=delta_k,
            r_valid=r_valid,
            common_prefix_n=common_n,
            new_status=new_status,
            new_active_harness_commit=new_active_harness,
            best_frontier_commit=best_frontier_commit,
            consecutive_rollbacks=new_rollbacks,
            cooldown_remaining=new_cooldown,
        )

        new_state = FsmStateRecord(
            track_id=track_id,
            status=new_status,
            active_harness_commit=new_active_harness,
            pending_revision_id=None,
            ab_benchmark_id=None,
            base_harness_commit=None,
            cand_harness_commit=None,
            anchor_code_commit=None,
            anchor_frontier=0.0,
            consecutive_rollbacks=new_rollbacks,
            cooldown_remaining=new_cooldown,
            benchmark_axis_cursors=dict(state.benchmark_axis_cursors),
        )

        # Crash-safe 3-step exit write order:
        # (1) advance_frontier -> (2) commit_meta_decision
        # -> (3) sync_active_and_cleanup & cleanup_ab_worktrees
        if best_frontier_commit is not None:
            self._ratchet.advance_frontier(track_id, benchmark_id, best_frontier_commit)
        self._ledger.commit_meta_decision(decision, new_state)
        self._harness_registry.sync_active_and_cleanup(track_id, new_active_harness, rev_id)
        self._ratchet.cleanup_ab_worktrees(track_id, rev_id)

        return decision


__all__ = ["MetaEvolver"]
