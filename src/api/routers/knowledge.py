"""M21-M22 Knowledge domain router: FTS5 stats, safe search, and async ingest dispatch."""

from __future__ import annotations

import contextlib
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.api.security import resolve_safe_subpath
from src.contracts.schemas.api import (
    ApiResponse,
    JobCreateResponse,
    KnowledgeIngestRequest,
    KnowledgeSearchResponse,
    KnowledgeStatsResponse,
)
from src.contracts.schemas.common import TrackId
from src.knowledge_engine.retriever import KnowledgeRetriever

router = APIRouter(
    prefix="/api/v1/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(require_bearer_auth)],
)


@router.get("/stats", response_model=ApiResponse[KnowledgeStatsResponse])
def get_knowledge_stats(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[KnowledgeStatsResponse]:
    """Return read-only summary counts of indexed SQLite FTS5 knowledge triplets."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    kdb_path = services.get_knowledge_db_path(sys_cfg)
    if not kdb_path.is_file():
        return make_api_response(
            request,
            KnowledgeStatsResponse(
                db_exists=False,
                total_triplets=0,
                triplets_by_track={},
                latest_published_date=None,
            ),
        )

    with contextlib.closing(sqlite3.connect(kdb_path, timeout=30.0)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        table_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='evolution_triplets';"
        ).fetchone()
        if table_row is None:
            return make_api_response(
                request,
                KnowledgeStatsResponse(
                    db_exists=True,
                    total_triplets=0,
                    triplets_by_track={},
                    latest_published_date=None,
                ),
            )
        agg_row = conn.execute(
            "SELECT COUNT(*) AS total, MAX(published_date) AS latest_date FROM evolution_triplets;"
        ).fetchone()
        track_rows = conn.execute(
            "SELECT track_id, COUNT(*) AS cnt FROM evolution_triplets "
            "GROUP BY track_id ORDER BY track_id ASC;"
        ).fetchall()

    total = int(agg_row["total"]) if agg_row is not None else 0
    latest_date = (
        str(agg_row["latest_date"])
        if agg_row is not None and agg_row["latest_date"] is not None
        else None
    )
    by_track = {str(r["track_id"]): int(r["cnt"]) for r in track_rows}
    return make_api_response(
        request,
        KnowledgeStatsResponse(
            db_exists=True,
            total_triplets=total,
            triplets_by_track=by_track,
            latest_published_date=latest_date,
        ),
    )


@router.get("/search", response_model=ApiResponse[KnowledgeSearchResponse])
def search_knowledge(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    q: Annotated[str, Query()] = "",
    track_id: Annotated[TrackId | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[KnowledgeSearchResponse]:
    """Search indexed evolution-diff triplets via M7 safe token-quoted FTS5 retriever."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    kdb_path = services.get_knowledge_db_path(sys_cfg)
    if not kdb_path.is_file() or not q.strip():
        return make_api_response(
            request,
            KnowledgeSearchResponse(
                query=q,
                track_id=track_id,
                triplets=(),
                total=0,
                limit=limit,
                offset=offset,
            ),
        )

    retriever = KnowledgeRetriever(kdb_path)
    page_items, total = retriever.query_for_slice(
        q,
        track_id=track_id,
        limit=limit,
        offset=offset,
    )
    return make_api_response(
        request,
        KnowledgeSearchResponse(
            query=q,
            track_id=track_id,
            triplets=tuple(page_items),
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


@router.post("/ingest", status_code=202, response_model=ApiResponse[JobCreateResponse])
def ingest_knowledge(
    request: Request,
    body: KnowledgeIngestRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[JobCreateResponse]:
    """Validate knowledge/ path containment synchronously and enqueue async ingest job."""
    knowledge_root = services.config.repo_root / "knowledge"
    for seed_file in body.seed_files:
        resolve_safe_subpath(knowledge_root, seed_file, must_exist=True)
    if body.seed_dir is not None:
        resolve_safe_subpath(knowledge_root, body.seed_dir, must_exist=True)

    job = services.job_manager.submit_knowledge_ingest(body)
    payload = JobCreateResponse(
        job_id=job.job_id,
        kind=job.kind,
        status=job.status,
        track_id=job.track_id,
        benchmark_id=job.benchmark_id,
        created_utc=job.created_utc,
    )
    return make_api_response(request, payload)


__all__ = ["router"]
