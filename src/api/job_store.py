"""M20 SQLite WAL persistent job & event store (api_jobs + api_job_events)."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import cast

from src.contracts.schemas.api import (
    ApiErrorDetail,
    JobEventRecord,
    JobEventType,
    JobKind,
    JobRecord,
    JobStatus,
)
from src.contracts.schemas.common import TrackId

_SCHEMA_SQL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS api_jobs (
        job_id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        track_id TEXT,
        benchmark_id TEXT,
        lock_key TEXT,
        request_payload_json TEXT NOT NULL,
        result_payload_json TEXT,
        error_json TEXT,
        progress REAL NOT NULL DEFAULT 0.0,
        progress_message TEXT NOT NULL DEFAULT '',
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        created_utc TEXT NOT NULL,
        started_utc TEXT,
        finished_utc TEXT
    );
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_api_jobs_active_lock
        ON api_jobs(lock_key)
        WHERE lock_key IS NOT NULL AND status IN ('queued', 'running');
    """,
    """
    CREATE TABLE IF NOT EXISTS api_job_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        created_utc TEXT NOT NULL,
        FOREIGN KEY (job_id) REFERENCES api_jobs(job_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_api_job_events_job_seq
        ON api_job_events(job_id, event_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_api_jobs_status_kind_created
        ON api_jobs(status, kind, created_utc DESC);
    """,
)

_TERMINAL_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})


class JobConflictError(Exception):
    """Raised when an active queued/running job holds the requested lock_key."""

    def __init__(self, *, active_job_id: str, lock_key: str) -> None:
        super().__init__(f"Active job {active_job_id} already holds lock_key={lock_key!r}")
        self.active_job_id = active_job_id
        self.lock_key = lock_key


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat()


def _row_to_job(row: sqlite3.Row) -> JobRecord:
    raw_req = json.loads(str(row["request_payload_json"]))
    raw_res = (
        json.loads(str(row["result_payload_json"]))
        if row["result_payload_json"] is not None
        else None
    )
    raw_err = json.loads(str(row["error_json"])) if row["error_json"] is not None else None
    raw_track = row["track_id"]
    return JobRecord(
        job_id=str(row["job_id"]),
        kind=cast(JobKind, str(row["kind"])),
        status=cast(JobStatus, str(row["status"])),
        track_id=TrackId(str(raw_track)) if raw_track is not None else None,
        benchmark_id=str(row["benchmark_id"]) if row["benchmark_id"] is not None else None,
        request_payload={str(k): v for k, v in raw_req.items()},
        result_payload=(
            {str(k): v for k, v in raw_res.items()} if isinstance(raw_res, dict) else None
        ),
        error=ApiErrorDetail.model_validate(raw_err) if raw_err is not None else None,
        progress=float(row["progress"]),
        progress_message=str(row["progress_message"]),
        cancel_requested=bool(int(row["cancel_requested"])),
        created_utc=str(row["created_utc"]),
        started_utc=str(row["started_utc"]) if row["started_utc"] is not None else None,
        finished_utc=str(row["finished_utc"]) if row["finished_utc"] is not None else None,
    )


def _row_to_event(row: sqlite3.Row) -> JobEventRecord:
    raw_payload = json.loads(str(row["payload_json"]))
    payload = (
        {str(k): v for k, v in raw_payload.items()}
        if isinstance(raw_payload, dict)
        else {}
    )
    return JobEventRecord(
        event_id=int(row["event_id"]),
        job_id=str(row["job_id"]),
        event_type=cast(JobEventType, str(row["event_type"])),
        payload=payload,
        created_utc=str(row["created_utc"]),
    )


class ApiJobStore:
    """SQLite WAL job and event store backing M20 async execution and resumable SSE."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            for ddl in _SCHEMA_SQL:
                conn.execute(ddl)
            conn.execute("PRAGMA user_version = 1;")

    def _insert_event_with_conn(
        self,
        conn: sqlite3.Connection,
        *,
        job_id: str,
        event_type: JobEventType,
        payload: Mapping[str, object],
        created_utc: str,
    ) -> JobEventRecord:
        payload_json = json.dumps(dict(payload), sort_keys=True, ensure_ascii=True)
        cur = conn.execute(
            """
            INSERT INTO api_job_events (job_id, event_type, payload_json, created_utc)
            VALUES (?, ?, ?, ?);
            """,
            (job_id, event_type, payload_json, created_utc),
        )
        assert cur.lastrowid is not None
        return JobEventRecord(
            event_id=int(cur.lastrowid),
            job_id=job_id,
            event_type=event_type,
            payload=dict(payload),
            created_utc=created_utc,
        )

    def create_job(
        self,
        *,
        kind: JobKind,
        track_id: TrackId | str | None,
        benchmark_id: str | None,
        lock_key: str | None,
        request_payload: Mapping[str, object],
        job_id: str | None = None,
    ) -> JobRecord:
        """Atomically enqueue a job, rejecting conflicting active lock_key with JobConflictError."""
        resolved_job_id = job_id if job_id is not None else f"job_{uuid.uuid4().hex[:16]}"
        track_val = track_id.value if isinstance(track_id, TrackId) else track_id
        now = _utc_now_iso()
        req_json = json.dumps(dict(request_payload), sort_keys=True, ensure_ascii=True)

        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            if lock_key is not None:
                conflict = conn.execute(
                    """
                    SELECT job_id, lock_key FROM api_jobs
                    WHERE lock_key = ? AND status IN ('queued', 'running')
                    LIMIT 1;
                    """,
                    (lock_key,),
                ).fetchone()
                if conflict is not None:
                    raise JobConflictError(
                        active_job_id=str(conflict["job_id"]),
                        lock_key=str(conflict["lock_key"]),
                    )
            if kind in {"track_baseline", "track_run"} and track_val is not None:
                track_conflict = conn.execute(
                    """
                    SELECT job_id, lock_key FROM api_jobs
                    WHERE track_id = ?
                      AND kind IN ('track_baseline', 'track_run')
                      AND status IN ('queued', 'running')
                    LIMIT 1;
                    """,
                    (track_val,),
                ).fetchone()
                if track_conflict is not None:
                    raise JobConflictError(
                        active_job_id=str(track_conflict["job_id"]),
                        lock_key=str(track_conflict["lock_key"] or lock_key or track_val),
                    )
            if kind == "external_repo_run" and benchmark_id is not None:
                ext_conflict = conn.execute(
                    """
                    SELECT job_id, lock_key FROM api_jobs
                    WHERE kind = 'external_repo_run'
                      AND benchmark_id = ?
                      AND status IN ('queued', 'running')
                    LIMIT 1;
                    """,
                    (benchmark_id,),
                ).fetchone()
                if ext_conflict is not None:
                    raise JobConflictError(
                        active_job_id=str(ext_conflict["job_id"]),
                        lock_key=str(ext_conflict["lock_key"] or lock_key or benchmark_id),
                    )
            if lock_key == "gpu:exclusive":
                gpu_conflict = conn.execute(
                    """
                    SELECT job_id, lock_key FROM api_jobs
                    WHERE kind IN ('track_baseline', 'track_run', 'external_repo_run')
                      AND status IN ('queued', 'running')
                    LIMIT 1;
                    """,
                ).fetchone()
                if gpu_conflict is not None:
                    raise JobConflictError(
                        active_job_id=str(gpu_conflict["job_id"]),
                        lock_key=lock_key,
                    )

            conn.execute(
                """
                INSERT INTO api_jobs (
                    job_id, kind, status, track_id, benchmark_id, lock_key,
                    request_payload_json, progress, progress_message,
                    cancel_requested, created_utc
                ) VALUES (?, ?, 'queued', ?, ?, ?, ?, 0.0, 'Queued', 0, ?);
                """,
                (
                    resolved_job_id,
                    kind,
                    track_val,
                    benchmark_id,
                    lock_key,
                    req_json,
                    now,
                ),
            )
            self._insert_event_with_conn(
                conn,
                job_id=resolved_job_id,
                event_type="queued",
                payload={"kind": kind, "status": "queued", "progress": 0.0, "message": "Queued"},
                created_utc=now,
            )
            row = conn.execute(
                "SELECT * FROM api_jobs WHERE job_id = ?;",
                (resolved_job_id,),
            ).fetchone()
            conn.execute("COMMIT;")
            assert row is not None
            return _row_to_job(row)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def mark_running(self, job_id: str, message: str = "Job started") -> JobRecord:
        """Transition a queued job to running (or cancelled if cancel was already requested)."""
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute("SELECT * FROM api_jobs WHERE job_id = ?;", (job_id,)).fetchone()
            if row is None:
                raise KeyError(f"Job {job_id!r} not found")
            current_status = str(row["status"])
            if current_status in _TERMINAL_STATUSES:
                conn.execute("COMMIT;")
                return _row_to_job(row)
            if bool(int(row["cancel_requested"])):
                conn.execute(
                    """
                    UPDATE api_jobs
                    SET status = 'cancelled', cancel_requested = 1,
                        progress_message = 'Cancelled before start',
                        finished_utc = COALESCE(finished_utc, ?)
                    WHERE job_id = ? AND status NOT IN ('succeeded', 'failed', 'cancelled');
                    """,
                    (now, job_id),
                )
                self._insert_event_with_conn(
                    conn,
                    job_id=job_id,
                    event_type="cancelled",
                    payload={"status": "cancelled", "message": "Cancelled before start"},
                    created_utc=now,
                )
            else:
                conn.execute(
                    """
                    UPDATE api_jobs
                    SET status = 'running', started_utc = COALESCE(started_utc, ?),
                        progress_message = ?
                    WHERE job_id = ? AND status = 'queued';
                    """,
                    (now, message, job_id),
                )
                self._insert_event_with_conn(
                    conn,
                    job_id=job_id,
                    event_type="started",
                    payload={"status": "running", "progress": 0.0, "message": message},
                    created_utc=now,
                )
            updated = conn.execute(
                "SELECT * FROM api_jobs WHERE job_id = ?;",
                (job_id,),
            ).fetchone()
            conn.execute("COMMIT;")
            assert updated is not None
            return _row_to_job(updated)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def append_progress(
        self,
        job_id: str,
        progress: float,
        message: str,
        payload: Mapping[str, object] | None = None,
    ) -> JobEventRecord:
        """Update job progress and append a persisted progress event."""
        clamped = max(0.0, min(1.0, float(progress)))
        now = _utc_now_iso()
        ev_payload: dict[str, object] = {"progress": clamped, "message": message}
        if payload is not None:
            ev_payload.update(payload)

        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                "UPDATE api_jobs SET progress = ?, progress_message = ? WHERE job_id = ?;",
                (clamped, message, job_id),
            )
            ev = self._insert_event_with_conn(
                conn,
                job_id=job_id,
                event_type="progress",
                payload=ev_payload,
                created_utc=now,
            )
            conn.execute("COMMIT;")
            return ev
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def append_log(
        self,
        job_id: str,
        message: str,
        payload: Mapping[str, object] | None = None,
    ) -> JobEventRecord:
        """Append a log event to api_job_events."""
        now = _utc_now_iso()
        ev_payload: dict[str, object] = {"message": message}
        if payload is not None:
            ev_payload.update(payload)

        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            ev = self._insert_event_with_conn(
                conn,
                job_id=job_id,
                event_type="log",
                payload=ev_payload,
                created_utc=now,
            )
            conn.execute("COMMIT;")
            return ev
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def complete_job(
        self,
        job_id: str,
        result_payload: Mapping[str, object],
        message: str = "Job succeeded",
    ) -> JobRecord:
        """Mark job succeeded with result_payload unless already in a terminal state."""
        now = _utc_now_iso()
        res_dict = dict(result_payload)
        res_json = json.dumps(res_dict, sort_keys=True, ensure_ascii=True)
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                """
                UPDATE api_jobs
                SET status = 'succeeded', progress = 1.0, progress_message = ?,
                    result_payload_json = ?, finished_utc = ?
                WHERE job_id = ? AND status NOT IN ('succeeded', 'failed', 'cancelled');
                """,
                (message, res_json, now, job_id),
            )
            if cur.rowcount > 0:
                self._insert_event_with_conn(
                    conn,
                    job_id=job_id,
                    event_type="succeeded",
                    payload={
                        "status": "succeeded",
                        "progress": 1.0,
                        "message": message,
                        "result": res_dict,
                    },
                    created_utc=now,
                )
            row = conn.execute("SELECT * FROM api_jobs WHERE job_id = ?;", (job_id,)).fetchone()
            conn.execute("COMMIT;")
            if row is None:
                raise KeyError(f"Job {job_id!r} not found")
            return _row_to_job(row)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def fail_job(
        self,
        job_id: str,
        error: ApiErrorDetail,
        message: str | None = None,
    ) -> JobRecord:
        """Mark job failed with sanitized ApiErrorDetail unless already terminal."""
        now = _utc_now_iso()
        msg = message if message is not None else error.message
        err_dict = error.model_dump(mode="json")
        err_json = json.dumps(err_dict, sort_keys=True, ensure_ascii=True)
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                """
                UPDATE api_jobs
                SET status = 'failed', progress_message = ?, error_json = ?, finished_utc = ?
                WHERE job_id = ? AND status NOT IN ('succeeded', 'failed', 'cancelled');
                """,
                (msg, err_json, now, job_id),
            )
            if cur.rowcount > 0:
                self._insert_event_with_conn(
                    conn,
                    job_id=job_id,
                    event_type="failed",
                    payload={"status": "failed", "message": msg, "error": err_dict},
                    created_utc=now,
                )
            row = conn.execute("SELECT * FROM api_jobs WHERE job_id = ?;", (job_id,)).fetchone()
            conn.execute("COMMIT;")
            if row is None:
                raise KeyError(f"Job {job_id!r} not found")
            return _row_to_job(row)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def request_cancel(self, job_id: str) -> JobRecord:
        """Request cooperative cancellation; queued jobs transition immediately to cancelled."""
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute("SELECT * FROM api_jobs WHERE job_id = ?;", (job_id,)).fetchone()
            if row is None:
                raise KeyError(f"Job {job_id!r} not found")
            status = str(row["status"])
            if status in {"succeeded", "failed", "cancelled"}:
                conn.execute("COMMIT;")
                return _row_to_job(row)
            if status == "queued":
                conn.execute(
                    """
                    UPDATE api_jobs
                    SET status = 'cancelled', cancel_requested = 1,
                        progress_message = 'Cancelled before start', finished_utc = ?
                    WHERE job_id = ?;
                    """,
                    (now, job_id),
                )
                self._insert_event_with_conn(
                    conn,
                    job_id=job_id,
                    event_type="cancelled",
                    payload={"status": "cancelled", "message": "Cancelled before start"},
                    created_utc=now,
                )
            else:
                conn.execute(
                    """
                    UPDATE api_jobs
                    SET cancel_requested = 1, progress_message = 'Cancellation requested'
                    WHERE job_id = ?;
                    """,
                    (job_id,),
                )
                self._insert_event_with_conn(
                    conn,
                    job_id=job_id,
                    event_type="log",
                    payload={"message": "Cancellation requested"},
                    created_utc=now,
                )
            updated = conn.execute(
                "SELECT * FROM api_jobs WHERE job_id = ?;",
                (job_id,),
            ).fetchone()
            conn.execute("COMMIT;")
            assert updated is not None
            return _row_to_job(updated)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def mark_cancelled(self, job_id: str, message: str = "Job cancelled") -> JobRecord:
        """Finalize a running or queued job as cancelled unless already terminal."""
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute("SELECT * FROM api_jobs WHERE job_id = ?;", (job_id,)).fetchone()
            if row is None:
                raise KeyError(f"Job {job_id!r} not found")
            if str(row["status"]) not in _TERMINAL_STATUSES:
                cur = conn.execute(
                    """
                    UPDATE api_jobs
                    SET status = 'cancelled', cancel_requested = 1,
                        progress_message = ?, finished_utc = COALESCE(finished_utc, ?)
                    WHERE job_id = ? AND status NOT IN ('succeeded', 'failed', 'cancelled');
                    """,
                    (message, now, job_id),
                )
                if cur.rowcount > 0:
                    self._insert_event_with_conn(
                        conn,
                        job_id=job_id,
                        event_type="cancelled",
                        payload={"status": "cancelled", "message": message},
                        created_utc=now,
                    )
            updated = conn.execute(
                "SELECT * FROM api_jobs WHERE job_id = ?;",
                (job_id,),
            ).fetchone()
            conn.execute("COMMIT;")
            assert updated is not None
            return _row_to_job(updated)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def cancel_queued_on_shutdown(self, message: str = "Cancelled on server shutdown") -> int:
        """Mark all queued jobs cancelled during graceful shutdown so none remain stranded."""
        now = _utc_now_iso()
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            queued_rows = conn.execute(
                "SELECT job_id FROM api_jobs WHERE status = 'queued';"
            ).fetchall()
            for qrow in queued_rows:
                jid = str(qrow["job_id"])
                cur = conn.execute(
                    """
                    UPDATE api_jobs
                    SET status = 'cancelled', cancel_requested = 1,
                        progress_message = ?, finished_utc = ?
                    WHERE job_id = ? AND status = 'queued';
                    """,
                    (message, now, jid),
                )
                if cur.rowcount > 0:
                    self._insert_event_with_conn(
                        conn,
                        job_id=jid,
                        event_type="cancelled",
                        payload={"status": "cancelled", "message": message},
                        created_utc=now,
                    )
            conn.execute("COMMIT;")
            return len(queued_rows)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def reconcile_interrupted_jobs(self) -> int:
        """Mark lingering queued/running jobs from crashed processes as failed on startup."""
        now = _utc_now_iso()
        err = ApiErrorDetail(
            code="INTERRUPTED_ON_RESTART",
            message="Job interrupted by API server restart",
        )
        err_dict = err.model_dump(mode="json")
        err_json = json.dumps(err_dict, sort_keys=True, ensure_ascii=True)
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            stale_rows = conn.execute(
                "SELECT job_id FROM api_jobs WHERE status IN ('queued', 'running');"
            ).fetchall()
            for srow in stale_rows:
                jid = str(srow["job_id"])
                conn.execute(
                    """
                    UPDATE api_jobs
                    SET status = 'failed', progress_message = 'Interrupted on restart',
                        error_json = ?, finished_utc = ?
                    WHERE job_id = ?;
                    """,
                    (err_json, now, jid),
                )
                self._insert_event_with_conn(
                    conn,
                    job_id=jid,
                    event_type="failed",
                    payload={
                        "status": "failed",
                        "message": "Interrupted on restart",
                        "error": err_dict,
                    },
                    created_utc=now,
                )
            conn.execute("COMMIT;")
            return len(stale_rows)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def get_job(self, job_id: str) -> JobRecord | None:
        """Return JobRecord by job_id or None if missing."""
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM api_jobs WHERE job_id = ?;", (job_id,)).fetchone()
        return _row_to_job(row) if row is not None else None

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        kind: JobKind | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[JobRecord], int]:
        """Return paginated JobRecord list ordered by created_utc DESC."""
        if limit < 1 or limit > 200:
            raise ValueError(f"Pagination limit must be in [1, 200], got {limit}")
        if offset < 0:
            raise ValueError(f"Pagination offset must be >= 0, got {offset}")

        clauses: list[str] = []
        params: list[str | int] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with closing(self._connect()) as conn:
            count_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM api_jobs {where_sql};",
                tuple(params),
            ).fetchone()
            total = int(count_row["cnt"]) if count_row is not None else 0
            rows = conn.execute(
                f"SELECT * FROM api_jobs {where_sql} "
                "ORDER BY created_utc DESC, rowid DESC LIMIT ? OFFSET ?;",
                (*params, limit, offset),
            ).fetchall()
        return [_row_to_job(r) for r in rows], total

    def get_job_and_events(
        self,
        job_id: str,
        *,
        after_seq: int = 0,
        limit: int = 500,
    ) -> tuple[JobRecord | None, list[JobEventRecord]]:
        """Read job status and pending events atomically over a single SQLite connection."""
        with closing(self._connect()) as conn:
            conn.isolation_level = None
            conn.execute("BEGIN;")
            try:
                job_row = conn.execute(
                    "SELECT * FROM api_jobs WHERE job_id = ?;",
                    (job_id,),
                ).fetchone()
                if job_row is None:
                    return None, []
                event_rows = conn.execute(
                    """
                    SELECT * FROM api_job_events
                    WHERE job_id = ? AND event_id > ?
                    ORDER BY event_id ASC
                    LIMIT ?;
                    """,
                    (job_id, max(0, after_seq), max(1, limit)),
                ).fetchall()
                return _row_to_job(job_row), [_row_to_event(r) for r in event_rows]
            finally:
                if conn.in_transaction:
                    conn.execute("COMMIT;")

    def list_events(
        self,
        job_id: str,
        *,
        after_seq: int = 0,
        limit: int = 500,
    ) -> list[JobEventRecord]:
        """Return persisted job events with event_id > after_seq ordered ascending."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT * FROM api_job_events
                WHERE job_id = ? AND event_id > ?
                ORDER BY event_id ASC
                LIMIT ?;
                """,
                (job_id, max(0, after_seq), max(1, limit)),
            ).fetchall()
        return [_row_to_event(r) for r in rows]


__all__ = ["ApiJobStore", "JobConflictError"]
