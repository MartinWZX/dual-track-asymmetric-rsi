"""M7 pure-Python SQLite WAL + FTS5 strategy retriever (R-M7-FTS)."""

from __future__ import annotations

import contextlib
import re
import sqlite3
import threading
from pathlib import Path

from src.contracts.schemas.common import TrackId
from src.contracts.schemas.evolution_diff import (
    EvolutionDiffTriplet,
    SanitizedKnowledgeBatch,
)

_TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)
_MAX_FTS_TOKENS = 64
_INIT_LOCK = threading.Lock()
_INITIALIZED_DBS: set[tuple[Path, int]] = set()

_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA user_version=1;

CREATE TABLE IF NOT EXISTS evolution_triplets (
    triplet_id TEXT PRIMARY KEY,
    parent_node_id TEXT NOT NULL,
    child_node_id TEXT NOT NULL,
    track_id TEXT NOT NULL,
    axis_hint TEXT NOT NULL,
    problem_slice TEXT NOT NULL,
    mechanism_delta TEXT NOT NULL,
    expected_tradeoff TEXT NOT NULL,
    published_date TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_evolution_triplets_track_date
    ON evolution_triplets(track_id, published_date DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS evolution_triplets_fts USING fts5(
    triplet_id UNINDEXED,
    track_id UNINDEXED,
    axis_hint,
    problem_slice,
    mechanism_delta,
    expected_tradeoff
);
"""


def _build_safe_fts_query(query_text: str) -> str | None:
    """Tokenize query_text into Unicode word tokens, double-quote each, and join with OR."""
    tokens = _TOKEN_RE.findall(query_text)
    if not tokens:
        return None
    unique_tokens: list[str] = []
    seen_lower: set[str] = set()
    for token in tokens:
        key = token.casefold()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        unique_tokens.append(token)
        if len(unique_tokens) >= _MAX_FTS_TOKENS:
            break
    return " OR ".join(f'"{token}"' for token in unique_tokens)


class KnowledgeRetriever:
    """SQLite WAL + FTS5 retriever indexing sanitized evolution-diff triplets."""

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=30.0)
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        resolved = self._db_path.resolve()
        if resolved.is_file():
            try:
                st = resolved.stat()
                if st.st_size > 0 and (resolved, st.st_ino) in _INITIALIZED_DBS:
                    return
            except OSError:
                st = None
        with _INIT_LOCK:
            if resolved.is_file():
                with contextlib.suppress(OSError):
                    st_locked = resolved.stat()
                    if st_locked.st_size > 0 and (resolved, st_locked.st_ino) in _INITIALIZED_DBS:
                        return
            with contextlib.closing(self._connect()) as conn, conn:
                conn.executescript(_SCHEMA_SQL)
            with contextlib.suppress(OSError):
                st_after = resolved.stat()
                if st_after.st_size > 0:
                    _INITIALIZED_DBS.add((resolved, st_after.st_ino))

    def index_batch(self, batch: SanitizedKnowledgeBatch) -> int:
        """Idempotently upsert sanitized triplets into SQLite and FTS5."""
        if not batch.triplets:
            return 0

        upsert_sql = """
            INSERT INTO evolution_triplets (
                triplet_id,
                parent_node_id,
                child_node_id,
                track_id,
                axis_hint,
                problem_slice,
                mechanism_delta,
                expected_tradeoff,
                published_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(triplet_id) DO UPDATE SET
                parent_node_id = excluded.parent_node_id,
                child_node_id = excluded.child_node_id,
                track_id = excluded.track_id,
                axis_hint = excluded.axis_hint,
                problem_slice = excluded.problem_slice,
                mechanism_delta = excluded.mechanism_delta,
                expected_tradeoff = excluded.expected_tradeoff,
                published_date = excluded.published_date;
        """
        select_rowid_sql = "SELECT rowid FROM evolution_triplets WHERE triplet_id = ?;"
        delete_fts_by_rowid_sql = "DELETE FROM evolution_triplets_fts WHERE rowid = ?;"
        delete_fts_by_id_sql = "DELETE FROM evolution_triplets_fts WHERE triplet_id = ?;"
        insert_fts_sql = """
            INSERT INTO evolution_triplets_fts (
                rowid,
                triplet_id,
                track_id,
                axis_hint,
                problem_slice,
                mechanism_delta,
                expected_tradeoff
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
        """

        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            for triplet in batch.triplets:
                existing_row = conn.execute(select_rowid_sql, (triplet.triplet_id,)).fetchone()
                old_rowid = int(existing_row[0]) if existing_row is not None else None
                conn.execute(
                    upsert_sql,
                    (
                        triplet.triplet_id,
                        triplet.parent_node_id,
                        triplet.child_node_id,
                        triplet.track_id.value,
                        triplet.axis_hint,
                        triplet.problem_slice,
                        triplet.mechanism_delta,
                        triplet.expected_tradeoff,
                        triplet.published_date,
                    ),
                )
                current_row = conn.execute(select_rowid_sql, (triplet.triplet_id,)).fetchone()
                assert current_row is not None
                target_rowid = int(current_row[0])
                if old_rowid is not None:
                    deleted = conn.execute(delete_fts_by_rowid_sql, (old_rowid,))
                    if deleted.rowcount == 0:
                        conn.execute(delete_fts_by_id_sql, (triplet.triplet_id,))
                else:
                    conn.execute(delete_fts_by_rowid_sql, (target_rowid,))
                conn.execute(
                    insert_fts_sql,
                    (
                        target_rowid,
                        triplet.triplet_id,
                        triplet.track_id.value,
                        triplet.axis_hint,
                        triplet.problem_slice,
                        triplet.mechanism_delta,
                        triplet.expected_tradeoff,
                    ),
                )
            conn.execute("COMMIT;")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
        return len(batch.triplets)

    def query_for_slice(
        self,
        query_text: str,
        *,
        track_id: TrackId | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[EvolutionDiffTriplet], int]:
        """Paginated SQLite FTS5 search returning (items, total_count)."""
        if limit <= 0:
            return [], 0
        safe_offset = max(0, offset)
        fts_query = _build_safe_fts_query(query_text)
        if fts_query is None:
            return [], 0

        where_sql = "WHERE evolution_triplets_fts MATCH ?"
        params: list[str | int] = [fts_query]
        if track_id is not None:
            where_sql += " AND t.track_id = ?"
            params.append(track_id.value)

        count_sql = (
            "SELECT COUNT(*) "
            "FROM evolution_triplets_fts AS f "
            "JOIN evolution_triplets AS t ON t.triplet_id = f.triplet_id "
            f"{where_sql};"
        )
        page_sql = (
            "SELECT "
            "t.triplet_id, t.parent_node_id, t.child_node_id, t.track_id, "
            "t.axis_hint, t.problem_slice, t.mechanism_delta, t.expected_tradeoff, "
            "t.published_date "
            "FROM evolution_triplets_fts AS f "
            "JOIN evolution_triplets AS t ON t.triplet_id = f.triplet_id "
            f"{where_sql} "
            "ORDER BY bm25(evolution_triplets_fts) ASC, t.published_date DESC, "
            "t.triplet_id ASC LIMIT ? OFFSET ?;"
        )
        with contextlib.closing(self._connect()) as conn:
            conn.isolation_level = None
            conn.execute("BEGIN;")
            try:
                total_row = conn.execute(count_sql, tuple(params)).fetchone()
                total = int(total_row[0]) if total_row is not None else 0
                rows = conn.execute(page_sql, (*params, limit, safe_offset)).fetchall()
            finally:
                if conn.in_transaction:
                    conn.execute("COMMIT;")

        items = [
            EvolutionDiffTriplet(
                triplet_id=str(row[0]),
                parent_node_id=str(row[1]),
                child_node_id=str(row[2]),
                track_id=TrackId(str(row[3])),
                axis_hint=str(row[4]),
                problem_slice=str(row[5]),
                mechanism_delta=str(row[6]),
                expected_tradeoff=str(row[7]),
                published_date=str(row[8]),
            )
            for row in rows
        ]
        return items, total

    def retrieve_for_slice(
        self,
        query_text: str,
        *,
        track_id: TrackId | None = None,
        limit: int = 5,
    ) -> list[EvolutionDiffTriplet]:
        """Search indexed triplets via FTS5 with safe token quoting and optional track filter."""
        if limit <= 0:
            return []

        fts_query = _build_safe_fts_query(query_text)
        if fts_query is None:
            return []

        base_sql = """
            SELECT
                t.triplet_id,
                t.parent_node_id,
                t.child_node_id,
                t.track_id,
                t.axis_hint,
                t.problem_slice,
                t.mechanism_delta,
                t.expected_tradeoff,
                t.published_date
            FROM evolution_triplets_fts AS f
            JOIN evolution_triplets AS t ON t.triplet_id = f.triplet_id
            WHERE evolution_triplets_fts MATCH ?
        """
        params: list[str | int] = [fts_query]
        if track_id is not None:
            base_sql += " AND t.track_id = ?"
            params.append(track_id.value)

        base_sql += " ORDER BY bm25(evolution_triplets_fts) ASC, t.published_date DESC"
        base_sql += ", t.triplet_id ASC LIMIT ?;"
        params.append(limit)

        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(base_sql, tuple(params)).fetchall()

        return [
            EvolutionDiffTriplet(
                triplet_id=str(row[0]),
                parent_node_id=str(row[1]),
                child_node_id=str(row[2]),
                track_id=TrackId(str(row[3])),
                axis_hint=str(row[4]),
                problem_slice=str(row[5]),
                mechanism_delta=str(row[6]),
                expected_tradeoff=str(row[7]),
                published_date=str(row[8]),
            )
            for row in rows
        ]


__all__ = ["KnowledgeRetriever"]
