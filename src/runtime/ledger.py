"""M18 5-table SQLite WAL SSOT ledger, atomic CostStore, Pareto formatter, and pruning."""

from __future__ import annotations

import datetime
import json
import shutil
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.schemas.api import (
    ApiCostLedgerEntry,
    BaselineRecord,
    ExperimentDetailRecord,
    MetaRevisionRecord,
    ParetoFrontierGroup,
)
from src.contracts.schemas.common import AbArm, ApiCostRecord, RunStatus, TrackId, VramScope
from src.contracts.schemas.eval_report import EvalReport, ExperimentRecord
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    MetaDecisionKind,
    MetaRevisionDecision,
)

_SCHEMA_SQL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS experiments (
        experiment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        track_id TEXT NOT NULL,
        benchmark_id TEXT NOT NULL,
        island_id TEXT NOT NULL,
        axis_id TEXT NOT NULL,
        code_commit_hash TEXT NOT NULL,
        harness_commit_hash TEXT NOT NULL,
        eval_manifest_sha256 TEXT NOT NULL,
        config_sha256 TEXT NOT NULL,
        primary_score REAL NOT NULL,
        effective_fps REAL NOT NULL,
        peak_vram_mb REAL NOT NULL,
        vram_scope TEXT NOT NULL,
        valid INTEGER NOT NULL,
        veto_reasons_json TEXT NOT NULL,
        error_buckets_json TEXT NOT NULL,
        applied_constraints_sha256 TEXT NOT NULL,
        ab_arm TEXT NOT NULL DEFAULT 'none',
        meta_revision_id INTEGER,
        created_utc TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS baselines (
        baseline_id INTEGER PRIMARY KEY AUTOINCREMENT,
        track_id TEXT NOT NULL,
        benchmark_id TEXT NOT NULL,
        baseline_name TEXT NOT NULL,
        code_commit_hash TEXT NOT NULL,
        harness_commit_hash TEXT NOT NULL,
        eval_manifest_sha256 TEXT NOT NULL,
        config_sha256 TEXT NOT NULL,
        primary_score REAL NOT NULL,
        effective_fps REAL NOT NULL,
        peak_vram_mb REAL NOT NULL,
        vram_scope TEXT NOT NULL,
        valid INTEGER NOT NULL,
        veto_reasons_json TEXT NOT NULL,
        error_buckets_json TEXT NOT NULL,
        applied_constraints_sha256 TEXT NOT NULL,
        created_utc TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS meta_revisions (
        revision_id INTEGER PRIMARY KEY,
        track_id TEXT NOT NULL,
        benchmark_id TEXT NOT NULL,
        decision TEXT NOT NULL,
        k_base REAL NOT NULL,
        k_cand REAL NOT NULL,
        delta_k REAL NOT NULL,
        r_valid REAL NOT NULL,
        common_prefix_n INTEGER NOT NULL,
        new_status TEXT NOT NULL,
        new_active_harness_commit TEXT NOT NULL,
        best_frontier_commit TEXT,
        consecutive_rollbacks INTEGER NOT NULL,
        cooldown_remaining INTEGER NOT NULL,
        created_utc TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS fsm_state (
        track_id TEXT PRIMARY KEY,
        status TEXT NOT NULL,
        active_harness_commit TEXT NOT NULL,
        pending_revision_id INTEGER,
        ab_benchmark_id TEXT,
        base_harness_commit TEXT,
        cand_harness_commit TEXT,
        anchor_code_commit TEXT,
        anchor_frontier REAL NOT NULL,
        consecutive_rollbacks INTEGER NOT NULL,
        cooldown_remaining INTEGER NOT NULL,
        benchmark_axis_cursors_json TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS api_cost_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        model TEXT NOT NULL,
        provider TEXT NOT NULL,
        utc_date TEXT NOT NULL,
        uncached_input_tokens INTEGER NOT NULL,
        cache_read_tokens INTEGER NOT NULL,
        cache_write_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        cost_usd REAL NOT NULL,
        usage_estimated INTEGER NOT NULL,
        call_kind TEXT NOT NULL,
        created_utc TEXT NOT NULL
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_experiments_track_bench_valid
        ON experiments(track_id, benchmark_id, valid);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_experiments_ab_arm
        ON experiments(track_id, benchmark_id, meta_revision_id, ab_arm);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_experiments_island
        ON experiments(track_id, benchmark_id, island_id, experiment_id DESC);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_baselines_track_bench
        ON baselines(track_id, benchmark_id, valid);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_meta_revisions_track_bench
        ON meta_revisions(track_id, benchmark_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_api_cost_utc_date
        ON api_cost_ledger(utc_date);
    """,
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat()


def _row_to_fsm_state(row: sqlite3.Row) -> FsmStateRecord:
    raw_cursors = json.loads(str(row["benchmark_axis_cursors_json"]))
    cursors = {str(k): int(v) for k, v in raw_cursors.items()}
    return FsmStateRecord(
        track_id=TrackId(str(row["track_id"])),
        status=cast(RunStatus, str(row["status"])),
        active_harness_commit=str(row["active_harness_commit"]),
        pending_revision_id=(
            int(row["pending_revision_id"])
            if row["pending_revision_id"] is not None
            else None
        ),
        ab_benchmark_id=(
            str(row["ab_benchmark_id"]) if row["ab_benchmark_id"] is not None else None
        ),
        base_harness_commit=(
            str(row["base_harness_commit"])
            if row["base_harness_commit"] is not None
            else None
        ),
        cand_harness_commit=(
            str(row["cand_harness_commit"])
            if row["cand_harness_commit"] is not None
            else None
        ),
        anchor_code_commit=(
            str(row["anchor_code_commit"])
            if row["anchor_code_commit"] is not None
            else None
        ),
        anchor_frontier=float(row["anchor_frontier"]),
        consecutive_rollbacks=int(row["consecutive_rollbacks"]),
        cooldown_remaining=int(row["cooldown_remaining"]),
        benchmark_axis_cursors=cursors,
    )


def _row_to_experiment(row: sqlite3.Row) -> ExperimentRecord:
    return ExperimentRecord(
        experiment_id=int(row["experiment_id"]),
        track_id=TrackId(str(row["track_id"])),
        benchmark_id=str(row["benchmark_id"]),
        island_id=str(row["island_id"]),
        axis_id=str(row["axis_id"]),
        code_commit_hash=str(row["code_commit_hash"]),
        harness_commit_hash=str(row["harness_commit_hash"]),
        eval_manifest_sha256=str(row["eval_manifest_sha256"]),
        config_sha256=str(row["config_sha256"]),
        primary_score=float(row["primary_score"]),
        effective_fps=float(row["effective_fps"]),
        peak_vram_mb=float(row["peak_vram_mb"]),
        vram_scope=cast(VramScope, str(row["vram_scope"])),
        valid=bool(int(row["valid"])),
        ab_arm=cast(AbArm, str(row["ab_arm"])),
        meta_revision_id=(
            int(row["meta_revision_id"]) if row["meta_revision_id"] is not None else None
        ),
        created_utc=str(row["created_utc"]),
    )


def _is_pareto_dominated(cand: ExperimentRecord, other: ExperimentRecord) -> bool:
    ge_all = (
        other.primary_score >= cand.primary_score
        and other.effective_fps >= cand.effective_fps
        and other.peak_vram_mb <= cand.peak_vram_mb
    )
    gt_one = (
        other.primary_score > cand.primary_score
        or other.effective_fps > cand.effective_fps
        or other.peak_vram_mb < cand.peak_vram_mb
    )
    return ge_all and gt_one


def _pareto_non_dominated(records: Sequence[ExperimentRecord]) -> list[ExperimentRecord]:
    valid_records = [r for r in records if r.valid]
    if len(valid_records) <= 1:
        return list(valid_records)
    ordered = sorted(
        valid_records,
        key=lambda r: (-r.primary_score, -r.effective_fps, r.peak_vram_mb, r.experiment_id),
    )
    frontier: list[ExperimentRecord] = []
    for cand in ordered:
        if not any(_is_pareto_dominated(cand, existing) for existing in frontier):
            frontier.append(cand)
    frontier_ids = {rec.experiment_id for rec in frontier}
    return [rec for rec in valid_records if rec.experiment_id in frontier_ids]


class SqliteLedger:
    """5-table SQLite WAL SSOT ledger implementing LedgerProtocol and CostStoreProtocol."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @contextmanager
    def _write_session(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            conn.execute("COMMIT;")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    @contextmanager
    def _read_snapshot(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN;")
            try:
                yield conn
            finally:
                if conn.in_transaction:
                    conn.execute("COMMIT;")
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._session() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            for ddl in _SCHEMA_SQL:
                conn.execute(ddl)
            conn.execute("PRAGMA user_version = 1;")
            conn.commit()

    def get_daily_cost(self, utc_date: str) -> float:
        """Return total recorded USD spend for utc_date (YYYY-MM-DD)."""
        with self._session() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(cost_usd), 0.0) AS total "
                "FROM api_cost_ledger WHERE utc_date = ?;",
                (utc_date,),
            ).fetchone()
            return float(row["total"]) if row is not None else 0.0

    def record_api_cost(self, record: ApiCostRecord) -> None:
        """Atomically persist an API billing record inside BEGIN IMMEDIATE."""
        with self._write_session() as conn:
            conn.execute(
                """
                INSERT INTO api_cost_ledger (
                    model, provider, utc_date,
                    uncached_input_tokens, cache_read_tokens, cache_write_tokens, output_tokens,
                    cost_usd, usage_estimated, call_kind, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    record.model,
                    record.provider,
                    record.utc_date,
                    record.usage.uncached_input_tokens,
                    record.usage.cache_read_tokens,
                    record.usage.cache_write_tokens,
                    record.usage.output_tokens,
                    record.cost_usd,
                    1 if record.usage_estimated else 0,
                    record.call_kind,
                    _utc_now_iso(),
                ),
            )

    def record_experiment(
        self,
        report: EvalReport,
        *,
        axis_id: str,
        created_utc: str | None = None,
    ) -> int:
        """Persist an EvalReport row into experiments and return experiment_id."""
        ts = created_utc if created_utc is not None else _utc_now_iso()
        with self._write_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO experiments (
                    track_id, benchmark_id, island_id, axis_id,
                    code_commit_hash, harness_commit_hash, eval_manifest_sha256, config_sha256,
                    primary_score, effective_fps, peak_vram_mb, vram_scope,
                    valid, veto_reasons_json, error_buckets_json, applied_constraints_sha256,
                    ab_arm, meta_revision_id, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    report.track_id.value,
                    report.benchmark_id,
                    report.island_id,
                    axis_id,
                    report.repro.code_commit_hash,
                    report.repro.harness_commit_hash,
                    report.repro.eval_manifest_sha256,
                    report.repro.config_sha256,
                    report.primary_score,
                    report.effective_fps,
                    report.peak_vram_mb,
                    report.vram_scope,
                    1 if report.valid else 0,
                    json.dumps(list(report.veto_reasons), ensure_ascii=True),
                    json.dumps(report.error_buckets, sort_keys=True, ensure_ascii=True),
                    report.applied_constraints_sha256,
                    report.ab_arm,
                    report.meta_revision_id,
                    ts,
                ),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def record_baseline(
        self,
        *,
        track_id: TrackId,
        benchmark_id: str,
        baseline_name: str,
        report: EvalReport,
    ) -> int:
        """Persist a baseline evaluation report into baselines and return baseline_id."""
        with self._write_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO baselines (
                    track_id, benchmark_id, baseline_name,
                    code_commit_hash, harness_commit_hash, eval_manifest_sha256, config_sha256,
                    primary_score, effective_fps, peak_vram_mb, vram_scope,
                    valid, veto_reasons_json, error_buckets_json, applied_constraints_sha256,
                    created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    track_id.value,
                    benchmark_id,
                    baseline_name,
                    report.repro.code_commit_hash,
                    report.repro.harness_commit_hash,
                    report.repro.eval_manifest_sha256,
                    report.repro.config_sha256,
                    report.primary_score,
                    report.effective_fps,
                    report.peak_vram_mb,
                    report.vram_scope,
                    1 if report.valid else 0,
                    json.dumps(list(report.veto_reasons), ensure_ascii=True),
                    json.dumps(report.error_buckets, sort_keys=True, ensure_ascii=True),
                    report.applied_constraints_sha256,
                    _utc_now_iso(),
                ),
            )
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def get_fsm_state(
        self,
        track_id: TrackId,
        *,
        default_harness_commit: str = "",
    ) -> FsmStateRecord:
        """Load FSM state for track_id or return initial IDLE state."""
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM fsm_state WHERE track_id = ?;",
                (track_id.value,),
            ).fetchone()

        if row is None:
            commit_val = default_harness_commit if default_harness_commit else "bootstrap"
            return FsmStateRecord(
                track_id=track_id,
                status="IDLE",
                active_harness_commit=commit_val,
            )

        return _row_to_fsm_state(row)

    def _upsert_fsm_state_with_conn(self, conn: sqlite3.Connection, state: FsmStateRecord) -> None:
        conn.execute(
            """
            INSERT INTO fsm_state (
                track_id, status, active_harness_commit, pending_revision_id,
                ab_benchmark_id, base_harness_commit, cand_harness_commit,
                anchor_code_commit, anchor_frontier, consecutive_rollbacks,
                cooldown_remaining, benchmark_axis_cursors_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                status = excluded.status,
                active_harness_commit = excluded.active_harness_commit,
                pending_revision_id = excluded.pending_revision_id,
                ab_benchmark_id = excluded.ab_benchmark_id,
                base_harness_commit = excluded.base_harness_commit,
                cand_harness_commit = excluded.cand_harness_commit,
                anchor_code_commit = excluded.anchor_code_commit,
                anchor_frontier = excluded.anchor_frontier,
                consecutive_rollbacks = excluded.consecutive_rollbacks,
                cooldown_remaining = excluded.cooldown_remaining,
                benchmark_axis_cursors_json = excluded.benchmark_axis_cursors_json;
            """,
            (
                state.track_id.value,
                state.status,
                state.active_harness_commit,
                state.pending_revision_id,
                state.ab_benchmark_id,
                state.base_harness_commit,
                state.cand_harness_commit,
                state.anchor_code_commit,
                state.anchor_frontier,
                state.consecutive_rollbacks,
                state.cooldown_remaining,
                json.dumps(state.benchmark_axis_cursors, sort_keys=True, ensure_ascii=True),
            ),
        )

    def upsert_fsm_state(self, state: FsmStateRecord) -> None:
        """Insert or update the FSM state row for state.track_id."""
        with self._write_session() as conn:
            self._upsert_fsm_state_with_conn(conn, state)

    def get_ab_arm_experiments(
        self,
        track_id: TrackId,
        benchmark_id: str,
        meta_revision_id: int,
    ) -> tuple[list[ExperimentRecord], list[ExperimentRecord]]:
        """Return (base_arm_records, cand_arm_records) ordered by experiment_id ASC."""
        with self._session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM experiments
                WHERE track_id = ? AND benchmark_id = ? AND meta_revision_id = ?
                  AND ab_arm IN ('base', 'cand')
                ORDER BY experiment_id ASC;
                """,
                (track_id.value, benchmark_id, meta_revision_id),
            ).fetchall()

        base_rows: list[ExperimentRecord] = []
        cand_rows: list[ExperimentRecord] = []
        for row in rows:
            rec = _row_to_experiment(row)
            if rec.ab_arm == "base":
                base_rows.append(rec)
            elif rec.ab_arm == "cand":
                cand_rows.append(rec)
        return base_rows, cand_rows

    def get_latest_island_commit(
        self,
        track_id: TrackId,
        benchmark_id: str,
        island_id: str,
    ) -> str | None:
        """Return the most recent code_commit_hash recorded for an island."""
        with self._session() as conn:
            row = conn.execute(
                """
                SELECT code_commit_hash FROM experiments
                WHERE track_id = ? AND benchmark_id = ? AND island_id = ?
                ORDER BY experiment_id DESC LIMIT 1;
                """,
                (track_id.value, benchmark_id, island_id),
            ).fetchone()
        return str(row["code_commit_hash"]) if row is not None else None

    def get_anchor_frontier_score(self, track_id: TrackId, benchmark_id: str) -> float:
        """Return anchor frontier score: max valid experiment -> latest valid baseline -> 0.0."""
        with self._session() as conn:
            exp_row = conn.execute(
                """
                SELECT MAX(e.primary_score) AS max_score
                FROM experiments e
                LEFT JOIN meta_revisions mr
                  ON e.meta_revision_id = mr.revision_id
                 AND e.track_id = mr.track_id
                 AND e.benchmark_id = mr.benchmark_id
                WHERE e.track_id = ?
                  AND e.benchmark_id = ?
                  AND e.valid = 1
                  AND (
                      e.ab_arm = 'none'
                      OR (e.ab_arm = 'cand' AND mr.decision = 'ACCEPT_MERGE')
                  );
                """,
                (track_id.value, benchmark_id),
            ).fetchone()
            if exp_row is not None and exp_row["max_score"] is not None:
                return float(exp_row["max_score"])

            base_row = conn.execute(
                """
                SELECT primary_score FROM baselines
                WHERE track_id = ? AND benchmark_id = ? AND valid = 1
                ORDER BY baseline_id DESC LIMIT 1;
                """,
                (track_id.value, benchmark_id),
            ).fetchone()
            if base_row is not None:
                return float(base_row["primary_score"])
        return 0.0

    def get_best_valid_ab_candidate(
        self,
        track_id: TrackId,
        benchmark_id: str,
        meta_revision_id: int,
    ) -> ExperimentRecord | None:
        """Return highest-ranked valid cand-arm experiment under frontier_rank_key."""
        with self._session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM experiments
                WHERE track_id = ? AND benchmark_id = ? AND meta_revision_id = ?
                  AND ab_arm = 'cand' AND valid = 1
                ORDER BY experiment_id ASC;
                """,
                (track_id.value, benchmark_id, meta_revision_id),
            ).fetchall()

        records = [_row_to_experiment(r) for r in rows]
        if not records:
            return None
        return max(
            records,
            key=lambda r: (r.primary_score, r.effective_fps, -r.peak_vram_mb, -r.experiment_id),
        )

    def commit_meta_decision(
        self,
        decision: MetaRevisionDecision,
        new_state: FsmStateRecord,
    ) -> None:
        """Atomically record MetaRevisionDecision and update FSM state."""
        with self._write_session() as conn:
            conn.execute(
                """
                INSERT INTO meta_revisions (
                    revision_id, track_id, benchmark_id, decision,
                    k_base, k_cand, delta_k, r_valid, common_prefix_n,
                    new_status, new_active_harness_commit, best_frontier_commit,
                    consecutive_rollbacks, cooldown_remaining, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(revision_id) DO UPDATE SET
                    track_id = excluded.track_id,
                    benchmark_id = excluded.benchmark_id,
                    decision = excluded.decision,
                    k_base = excluded.k_base,
                    k_cand = excluded.k_cand,
                    delta_k = excluded.delta_k,
                    r_valid = excluded.r_valid,
                    common_prefix_n = excluded.common_prefix_n,
                    new_status = excluded.new_status,
                    new_active_harness_commit = excluded.new_active_harness_commit,
                    best_frontier_commit = excluded.best_frontier_commit,
                    consecutive_rollbacks = excluded.consecutive_rollbacks,
                    cooldown_remaining = excluded.cooldown_remaining,
                    created_utc = excluded.created_utc;
                """,
                (
                    decision.revision_id,
                    decision.track_id.value,
                    decision.benchmark_id,
                    decision.decision,
                    decision.k_base,
                    decision.k_cand,
                    decision.delta_k,
                    decision.r_valid,
                    decision.common_prefix_n,
                    decision.new_status,
                    decision.new_active_harness_commit,
                    decision.best_frontier_commit,
                    decision.consecutive_rollbacks,
                    decision.cooldown_remaining,
                    _utc_now_iso(),
                ),
            )
            self._upsert_fsm_state_with_conn(conn, new_state)

    def list_experiments(self) -> list[ExperimentRecord]:
        """Return all persisted experiment rows ordered by experiment_id ASC."""
        with self._session() as conn:
            rows = conn.execute("SELECT * FROM experiments ORDER BY experiment_id ASC;").fetchall()
        return [_row_to_experiment(r) for r in rows]

    def _collect_protected_commits(self) -> set[str]:
        protected: set[str] = set()
        with self._read_snapshot() as conn:
            exp_rows = conn.execute(
                "SELECT * FROM experiments ORDER BY experiment_id ASC;"
            ).fetchall()
            all_exps = [_row_to_experiment(r) for r in exp_rows]

            by_bench: dict[tuple[TrackId, str], list[ExperimentRecord]] = {}
            latest_by_island: dict[tuple[TrackId, str, str], ExperimentRecord] = {}
            for exp in all_exps:
                by_bench.setdefault((exp.track_id, exp.benchmark_id), []).append(exp)
                latest_by_island[(exp.track_id, exp.benchmark_id, exp.island_id)] = exp

            for recs in by_bench.values():
                for frontier_exp in _pareto_non_dominated(recs):
                    protected.add(frontier_exp.code_commit_hash)
                    protected.add(f"exp_{frontier_exp.experiment_id}")

            for latest_exp in latest_by_island.values():
                protected.add(latest_exp.code_commit_hash)
                protected.add(f"exp_{latest_exp.experiment_id}")

            fsm_rows = conn.execute("SELECT * FROM fsm_state;").fetchall()
            for frow in fsm_rows:
                if frow["anchor_code_commit"] is not None:
                    protected.add(str(frow["anchor_code_commit"]))
                if frow["pending_revision_id"] is not None:
                    rev_id = int(frow["pending_revision_id"])
                    ab_rows = conn.execute(
                        "SELECT experiment_id, code_commit_hash FROM experiments "
                        "WHERE meta_revision_id = ?;",
                        (rev_id,),
                    ).fetchall()
                    for ab_row in ab_rows:
                        protected.add(str(ab_row["code_commit_hash"]))
                        protected.add(f"exp_{int(ab_row['experiment_id'])}")

        return protected

    def prune_non_frontier_artifacts(
        self,
        workspace_root: Path,
        protected_paths: Sequence[Path],
    ) -> list[Path]:
        """Delete Pareto-dominated run artifacts under workspace_root/runs with traversal guard."""
        ws_resolved = workspace_root.resolve()
        runs_dir = workspace_root / "runs"
        if not runs_dir.exists():
            return []
        if runs_dir.is_symlink() or not runs_dir.resolve().is_relative_to(ws_resolved):
            raise ReadOnlyViolationError(
                f"runs directory escapes workspace_root: {runs_dir}"
            )

        entries = sorted(runs_dir.iterdir())
        for entry in entries:
            if entry.is_symlink():
                raise ReadOnlyViolationError(
                    f"Symlink artifact cannot be pruned safely: {entry}"
                )
            resolved_entry = entry.resolve()
            if not resolved_entry.is_relative_to(ws_resolved) or resolved_entry == ws_resolved:
                raise ReadOnlyViolationError(
                    f"Path escapes workspace_root boundary: {entry}"
                )

        protected_resolved: set[Path] = set()
        for p in protected_paths:
            if p.is_symlink():
                resolved_p = p.resolve()
                if not resolved_p.is_relative_to(ws_resolved):
                    raise ReadOnlyViolationError(f"Protected path escapes workspace_root: {p}")
            protected_resolved.add(p.resolve())

        protected_names = self._collect_protected_commits()
        pruned: list[Path] = []
        for entry in entries:
            resolved_entry = entry.resolve()
            if entry.name in protected_names or resolved_entry in protected_resolved:
                continue
            if any(
                prot == resolved_entry
                or resolved_entry in prot.parents
                or prot in resolved_entry.parents
                for prot in protected_resolved
            ):
                continue
            if not resolved_entry.is_relative_to(ws_resolved) or resolved_entry == ws_resolved:
                raise ReadOnlyViolationError(
                    f"Refusing to delete outside workspace_root: {entry}"
                )
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
            pruned.append(entry)
        return pruned

    @staticmethod
    def _validate_pagination(limit: int, offset: int) -> None:
        if limit < 1 or limit > 200:
            raise ValueError(f"Pagination limit must be in [1, 200], got {limit}")
        if offset < 0:
            raise ValueError(f"Pagination offset must be >= 0, got {offset}")

    def query_experiments(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
        valid_only: bool = False,
        ab_arm: AbArm | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ExperimentRecord], int]:
        """Pure read-only paginated query over experiments ordered by experiment_id DESC."""
        self._validate_pagination(limit, offset)
        clauses: list[str] = []
        params: list[str | int] = []
        if track_id is not None:
            clauses.append("track_id = ?")
            params.append(track_id.value)
        if benchmark_id is not None:
            clauses.append("benchmark_id = ?")
            params.append(benchmark_id)
        if valid_only:
            clauses.append("valid = 1")
        if ab_arm is not None:
            clauses.append("ab_arm = ?")
            params.append(ab_arm)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._read_snapshot() as conn:
            count_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM experiments {where_sql};",
                tuple(params),
            ).fetchone()
            total = int(count_row["cnt"]) if count_row is not None else 0
            rows = conn.execute(
                f"SELECT * FROM experiments {where_sql} "
                "ORDER BY experiment_id DESC LIMIT ? OFFSET ?;",
                (*params, limit, offset),
            ).fetchall()
        return [_row_to_experiment(r) for r in rows], total

    def get_experiment(self, experiment_id: int) -> ExperimentDetailRecord | None:
        """Return full experiment detail with veto_reasons, error_buckets, and frontier flag."""
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM experiments WHERE experiment_id = ?;",
                (experiment_id,),
            ).fetchone()
            if row is None:
                return None
            group_rows = conn.execute(
                "SELECT * FROM experiments WHERE track_id = ? AND benchmark_id = ? "
                "ORDER BY experiment_id ASC;",
                (str(row["track_id"]), str(row["benchmark_id"])),
            ).fetchall()

        group_records = [_row_to_experiment(r) for r in group_rows]
        frontier_ids = {rec.experiment_id for rec in _pareto_non_dominated(group_records)}
        raw_veto = json.loads(str(row["veto_reasons_json"]))
        raw_buckets = json.loads(str(row["error_buckets_json"]))
        return ExperimentDetailRecord(
            experiment_id=int(row["experiment_id"]),
            track_id=TrackId(str(row["track_id"])),
            benchmark_id=str(row["benchmark_id"]),
            island_id=str(row["island_id"]),
            axis_id=str(row["axis_id"]),
            code_commit_hash=str(row["code_commit_hash"]),
            harness_commit_hash=str(row["harness_commit_hash"]),
            eval_manifest_sha256=str(row["eval_manifest_sha256"]),
            config_sha256=str(row["config_sha256"]),
            primary_score=float(row["primary_score"]),
            effective_fps=float(row["effective_fps"]),
            peak_vram_mb=float(row["peak_vram_mb"]),
            vram_scope=cast(VramScope, str(row["vram_scope"])),
            valid=bool(int(row["valid"])),
            veto_reasons=tuple(str(item) for item in raw_veto),
            error_buckets={str(k): int(v) for k, v in raw_buckets.items()},
            applied_constraints_sha256=str(row["applied_constraints_sha256"]),
            ab_arm=cast(AbArm, str(row["ab_arm"])),
            meta_revision_id=(
                int(row["meta_revision_id"]) if row["meta_revision_id"] is not None else None
            ),
            created_utc=str(row["created_utc"]),
            is_frontier=(int(row["experiment_id"]) in frontier_ids),
        )

    def query_baselines(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[BaselineRecord], int]:
        """Pure read-only paginated query over baselines ordered by baseline_id DESC."""
        self._validate_pagination(limit, offset)
        clauses: list[str] = []
        params: list[str | int] = []
        if track_id is not None:
            clauses.append("track_id = ?")
            params.append(track_id.value)
        if benchmark_id is not None:
            clauses.append("benchmark_id = ?")
            params.append(benchmark_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._read_snapshot() as conn:
            count_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM baselines {where_sql};",
                tuple(params),
            ).fetchone()
            total = int(count_row["cnt"]) if count_row is not None else 0
            rows = conn.execute(
                f"SELECT * FROM baselines {where_sql} "
                "ORDER BY baseline_id DESC LIMIT ? OFFSET ?;",
                (*params, limit, offset),
            ).fetchall()

        records: list[BaselineRecord] = []
        for row in rows:
            raw_veto = json.loads(str(row["veto_reasons_json"]))
            raw_buckets = json.loads(str(row["error_buckets_json"]))
            records.append(
                BaselineRecord(
                    baseline_id=int(row["baseline_id"]),
                    track_id=TrackId(str(row["track_id"])),
                    benchmark_id=str(row["benchmark_id"]),
                    baseline_name=str(row["baseline_name"]),
                    code_commit_hash=str(row["code_commit_hash"]),
                    harness_commit_hash=str(row["harness_commit_hash"]),
                    eval_manifest_sha256=str(row["eval_manifest_sha256"]),
                    config_sha256=str(row["config_sha256"]),
                    primary_score=float(row["primary_score"]),
                    effective_fps=float(row["effective_fps"]),
                    peak_vram_mb=float(row["peak_vram_mb"]),
                    vram_scope=cast(VramScope, str(row["vram_scope"])),
                    valid=bool(int(row["valid"])),
                    veto_reasons=tuple(str(item) for item in raw_veto),
                    error_buckets={str(k): int(v) for k, v in raw_buckets.items()},
                    applied_constraints_sha256=str(row["applied_constraints_sha256"]),
                    created_utc=str(row["created_utc"]),
                )
            )
        return records, total

    def query_meta_revisions(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MetaRevisionRecord], int]:
        """Pure read-only paginated query over meta_revisions ordered by revision_id DESC."""
        self._validate_pagination(limit, offset)
        clauses: list[str] = []
        params: list[str | int] = []
        if track_id is not None:
            clauses.append("track_id = ?")
            params.append(track_id.value)
        if benchmark_id is not None:
            clauses.append("benchmark_id = ?")
            params.append(benchmark_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._read_snapshot() as conn:
            count_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM meta_revisions {where_sql};",
                tuple(params),
            ).fetchone()
            total = int(count_row["cnt"]) if count_row is not None else 0
            rows = conn.execute(
                f"SELECT * FROM meta_revisions {where_sql} "
                "ORDER BY revision_id DESC LIMIT ? OFFSET ?;",
                (*params, limit, offset),
            ).fetchall()

        records = [
            MetaRevisionRecord(
                revision_id=int(row["revision_id"]),
                track_id=TrackId(str(row["track_id"])),
                benchmark_id=str(row["benchmark_id"]),
                decision=cast(MetaDecisionKind, str(row["decision"])),
                k_base=float(row["k_base"]),
                k_cand=float(row["k_cand"]),
                delta_k=float(row["delta_k"]),
                r_valid=float(row["r_valid"]),
                common_prefix_n=int(row["common_prefix_n"]),
                new_status=cast(RunStatus, str(row["new_status"])),
                new_active_harness_commit=str(row["new_active_harness_commit"]),
                best_frontier_commit=(
                    str(row["best_frontier_commit"])
                    if row["best_frontier_commit"] is not None
                    else None
                ),
                consecutive_rollbacks=int(row["consecutive_rollbacks"]),
                cooldown_remaining=int(row["cooldown_remaining"]),
                created_utc=str(row["created_utc"]),
            )
            for row in rows
        ]
        return records, total

    def query_costs(
        self,
        *,
        utc_date: str | None = None,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ApiCostLedgerEntry], int, float]:
        """Pure read-only paginated query over api_cost_ledger with aggregate USD total."""
        self._validate_pagination(limit, offset)
        clauses: list[str] = []
        params: list[str | int] = []
        if utc_date is not None:
            clauses.append("utc_date = ?")
            params.append(utc_date)
        if provider is not None:
            clauses.append("provider = ?")
            params.append(provider)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._read_snapshot() as conn:
            agg_row = conn.execute(
                f"SELECT COUNT(*) AS cnt, COALESCE(SUM(cost_usd), 0.0) AS total_cost "
                f"FROM api_cost_ledger {where_sql};",
                tuple(params),
            ).fetchone()
            total = int(agg_row["cnt"]) if agg_row is not None else 0
            total_cost = float(agg_row["total_cost"]) if agg_row is not None else 0.0
            rows = conn.execute(
                f"SELECT * FROM api_cost_ledger {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?;",
                (*params, limit, offset),
            ).fetchall()

        entries = [
            ApiCostLedgerEntry(
                id=int(row["id"]),
                model=str(row["model"]),
                provider=str(row["provider"]),
                utc_date=str(row["utc_date"]),
                uncached_input_tokens=int(row["uncached_input_tokens"]),
                cache_read_tokens=int(row["cache_read_tokens"]),
                cache_write_tokens=int(row["cache_write_tokens"]),
                output_tokens=int(row["output_tokens"]),
                cost_usd=float(row["cost_usd"]),
                usage_estimated=bool(int(row["usage_estimated"])),
                call_kind=str(row["call_kind"]),
                created_utc=str(row["created_utc"]),
            )
            for row in rows
        ]
        return entries, total, total_cost

    def get_pareto_frontier(
        self,
        *,
        track_id: TrackId | None = None,
        benchmark_id: str | None = None,
    ) -> list[ParetoFrontierGroup]:
        """Return Pareto non-dominated frontier groups filtered by track_id/benchmark_id."""
        clauses: list[str] = []
        params: list[str] = []
        if track_id is not None:
            clauses.append("track_id = ?")
            params.append(track_id.value)
        if benchmark_id is not None:
            clauses.append("benchmark_id = ?")
            params.append(benchmark_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._session() as conn:
            rows = conn.execute(
                f"SELECT * FROM experiments {where_sql} ORDER BY experiment_id ASC;",
                tuple(params),
            ).fetchall()

        by_group: dict[tuple[TrackId, str], list[ExperimentRecord]] = {}
        for row in rows:
            rec = _row_to_experiment(row)
            by_group.setdefault((rec.track_id, rec.benchmark_id), []).append(rec)

        groups: list[ParetoFrontierGroup] = []
        for (tid, bid), recs in sorted(by_group.items(), key=lambda x: (x[0][0].value, x[0][1])):
            frontier = sorted(
                _pareto_non_dominated(recs),
                key=lambda r: (-r.primary_score, -r.effective_fps, r.peak_vram_mb, r.experiment_id),
            )
            groups.append(
                ParetoFrontierGroup(
                    track_id=tid,
                    benchmark_id=bid,
                    frontier_experiments=tuple(frontier),
                    total_experiments=len(recs),
                    valid_experiments=sum(1 for r in recs if r.valid),
                )
            )
        return groups

    def list_fsm_states(self) -> dict[TrackId, FsmStateRecord]:
        """Return all persisted track FSM states keyed by TrackId."""
        with self._session() as conn:
            rows = conn.execute("SELECT * FROM fsm_state ORDER BY track_id ASC;").fetchall()
        states: dict[TrackId, FsmStateRecord] = {}
        for row in rows:
            state = _row_to_fsm_state(row)
            states[state.track_id] = state
        return states


def format_pareto_dashboard(
    ledger: SqliteLedger,
    *,
    track_id: TrackId | None = None,
    benchmark_id: str | None = None,
) -> str:
    """Format a Markdown/text summary of experiments and Pareto frontiers (M18 SSOT)."""
    is_filtered = track_id is not None or benchmark_id is not None
    if is_filtered:
        clauses: list[str] = []
        params: list[str] = []
        if track_id is not None:
            clauses.append("track_id = ?")
            params.append(track_id.value)
        if benchmark_id is not None:
            clauses.append("benchmark_id = ?")
            params.append(benchmark_id)
        where_sql = f"WHERE {' AND '.join(clauses)}"
        with ledger._session() as conn:
            rows = conn.execute(
                f"SELECT * FROM experiments {where_sql} ORDER BY experiment_id ASC;",
                tuple(params),
            ).fetchall()
        experiments = [_row_to_experiment(r) for r in rows]
        if not experiments:
            return "# Pareto Frontier Dashboard\n\nNo matching experiments recorded.\n"
    else:
        experiments = ledger.list_experiments()
        if not experiments:
            return "# Pareto Frontier Dashboard\n\nNo experiments recorded.\n"

    by_group: dict[tuple[TrackId, str], list[ExperimentRecord]] = {}
    for exp in experiments:
        by_group.setdefault((exp.track_id, exp.benchmark_id), []).append(exp)

    lines: list[str] = ["# Pareto Frontier Dashboard", ""]
    sorted_groups = sorted(by_group.items(), key=lambda x: (x[0][0].value, x[0][1]))
    for (track_id, benchmark_id), group in sorted_groups:
        frontier_ids = {rec.experiment_id for rec in _pareto_non_dominated(group)}
        lines.append(f"## {track_id.value} / {benchmark_id}")
        lines.append(
            "| id | frontier | valid | primary_score | effective_fps | peak_vram_mb | commit |"
        )
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        ordered = sorted(
            group,
            key=lambda r: (
                0 if r.valid else 1,
                -r.primary_score,
                -r.effective_fps,
                r.peak_vram_mb,
                r.experiment_id,
            ),
        )
        for rec in ordered:
            mark = "FRONTIER" if rec.experiment_id in frontier_ids else "-"
            lines.append(
                f"| {rec.experiment_id} | {mark} | {rec.valid} | "
                f"{rec.primary_score:.4f} | {rec.effective_fps:.2f} | "
                f"{rec.peak_vram_mb:.1f} | {rec.code_commit_hash[:12]} |"
            )
        lines.append("")
    return "\n".join(lines)


__all__ = ["SqliteLedger", "format_pareto_dashboard"]
