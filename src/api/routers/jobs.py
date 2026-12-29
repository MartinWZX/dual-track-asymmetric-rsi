"""M20 Jobs domain router: job listing, detail, cooperative cancel, tickets, and SSE."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
    require_sse_auth,
)
from src.api.sse import parse_resume_seq, stream_job_events
from src.contracts.schemas.api import (
    ApiResponse,
    JobKind,
    JobRecord,
    JobStatus,
    PaginatedResponse,
)

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get(
    "",
    response_model=ApiResponse[PaginatedResponse[JobRecord]],
    dependencies=[Depends(require_bearer_auth)],
)
def list_jobs(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    status: Annotated[JobStatus | None, Query()] = None,
    kind: Annotated[JobKind | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[PaginatedResponse[JobRecord]]:
    """List background jobs ordered by created_utc DESC."""
    items, total = services.job_store.list_jobs(
        status=status,
        kind=kind,
        limit=limit,
        offset=offset,
    )
    return make_api_response(
        request,
        PaginatedResponse[JobRecord](
            items=tuple(items),
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


@router.get(
    "/{job_id}",
    response_model=ApiResponse[JobRecord],
    dependencies=[Depends(require_bearer_auth)],
)
def get_job(
    job_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[JobRecord]:
    """Return persisted status and result/error payload for a single job."""
    job = services.job_store.get_job(job_id)
    if job is None:
        raise KeyError(f"Job {job_id!r} not found")
    return make_api_response(request, job)


@router.post(
    "/{job_id}/cancel",
    response_model=ApiResponse[JobRecord],
    dependencies=[Depends(require_bearer_auth)],
)
def cancel_job(
    job_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[JobRecord]:
    """Cooperatively cancel a queued or running job and terminate active subprocess trees."""
    job = services.job_manager.cancel_job(job_id)
    return make_api_response(request, job)


@router.post(
    "/{job_id}/stream-ticket",
    response_model=ApiResponse[dict[str, object]],
    dependencies=[Depends(require_bearer_auth)],
)
def create_stream_ticket(
    job_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[dict[str, object]]:
    """Issue a bounded single-use job-bound 30s ticket for EventSource SSE streaming."""
    services.check_rate_limit("jobs:stream_ticket", max_requests=120, window_sec=60.0)
    job = services.job_store.get_job(job_id)
    if job is None:
        raise KeyError(f"Job {job_id!r} not found")
    ticket = services.stream_tickets.issue_ticket(job_id)
    return make_api_response(
        request,
        {"ticket": ticket, "job_id": job_id, "ttl_sec": 30},
    )


@router.get(
    "/{job_id}/events",
    dependencies=[Depends(require_sse_auth)],
)
async def stream_job_sse(
    job_id: str,
    services: Annotated[ApiServices, Depends(get_services)],
    after_seq: Annotated[int | None, Query(ge=0)] = None,
    last_event_id_query: Annotated[int | None, Query(alias="last_event_id", ge=0)] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Stream resumable SSE events for job_id honoring Last-Event-ID and ?after_seq=."""
    job = services.job_store.get_job(job_id)
    if job is None:
        raise KeyError(f"Job {job_id!r} not found")

    if after_seq is not None and last_event_id_query is not None:
        effective_after: int | None = max(after_seq, last_event_id_query)
    elif after_seq is not None:
        effective_after = after_seq
    else:
        effective_after = last_event_id_query
    try:
        cursor = parse_resume_seq(last_event_id=last_event_id, after_seq=effective_after)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SSE_CURSOR", "message": str(exc)},
        ) from exc

    if not services.acquire_sse_slot():
        raise HTTPException(
            status_code=429,
            detail={
                "code": "SSE_STREAM_LIMIT",
                "message": "Too many concurrent SSE streams",
            },
        )

    async def _guarded_stream() -> AsyncIterator[str]:
        try:
            async for frame in stream_job_events(
                job_store=services.job_store,
                job_id=job_id,
                after_seq=cursor,
                heartbeat_interval_sec=services.heartbeat_interval_sec,
            ):
                yield frame
        finally:
            services.release_sse_slot()

    return StreamingResponse(
        _guarded_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


__all__ = ["router"]
