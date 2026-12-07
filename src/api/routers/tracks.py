"""M21-M22 Tracks domain router: dynamic track metadata and async baseline/run jobs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.api.security import validate_live_execution_gate
from src.contracts.schemas.api import (
    ApiResponse,
    JobCreateResponse,
    TrackBaselineRequest,
    TrackDetailResponse,
    TrackListResponse,
    TrackRunRequest,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import BenchmarkSpec, ExtrapolationBenchConfig, SystemConfig
from src.runtime.ledger import SqliteLedger

router = APIRouter(
    prefix="/api/v1/tracks",
    tags=["tracks"],
    dependencies=[Depends(require_bearer_auth)],
)


def _build_track_detail(
    *,
    services: ApiServices,
    sys_cfg: SystemConfig,
    benches: ExtrapolationBenchConfig,
    ledger: SqliteLedger,
    track_id: TrackId,
) -> TrackDetailResponse:
    spec = sys_cfg.tracks[track_id]
    schedule = services.load_track_schedule(spec.schedule_path)
    track_benchmarks = tuple(
        bench
        for _, bench in sorted(benches.benchmarks.items())
        if bench.track_id == track_id
    )
    fsm_state = ledger.get_fsm_state(track_id, default_harness_commit="bootstrap")
    return TrackDetailResponse(
        spec=spec,
        schedule=schedule,
        benchmarks=track_benchmarks,
        fsm_state=fsm_state,
    )


def _validate_track_benchmark(
    *,
    benches: ExtrapolationBenchConfig,
    track_id: TrackId,
    benchmark_id: str,
) -> BenchmarkSpec:
    if benchmark_id not in benches.benchmarks:
        raise KeyError(f"Unknown benchmark {benchmark_id!r}")
    bench = benches.benchmarks[benchmark_id]
    if bench.track_id != track_id:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "BENCHMARK_TRACK_MISMATCH",
                "message": (
                    f"Benchmark {benchmark_id!r} belongs to {bench.track_id.value}, "
                    f"not {track_id.value}"
                ),
            },
        )
    return bench


@router.get("", response_model=ApiResponse[TrackListResponse])
def list_tracks(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[TrackListResponse]:
    """Return dynamic track specifications, schedules, benchmarks, and FSM states."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    details = tuple(
        _build_track_detail(
            services=services,
            sys_cfg=sys_cfg,
            benches=benches,
            ledger=ledger,
            track_id=tid,
        )
        for tid in sorted(sys_cfg.tracks.keys(), key=lambda item: item.value)
    )
    return make_api_response(request, TrackListResponse(tracks=details))


@router.get("/{track_id}", response_model=ApiResponse[TrackDetailResponse])
def get_track_detail(
    track_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[TrackDetailResponse]:
    """Return dynamic track detail for a single registered track_id."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    tid = services.resolve_track_id(track_id, sys_cfg)
    ledger = services.get_ledger(sys_cfg)
    detail = _build_track_detail(
        services=services,
        sys_cfg=sys_cfg,
        benches=benches,
        ledger=ledger,
        track_id=tid,
    )
    return make_api_response(request, detail)


@router.post(
    "/{track_id}/baseline",
    status_code=202,
    response_model=ApiResponse[JobCreateResponse],
)
def run_track_baseline(
    track_id: str,
    request: Request,
    body: TrackBaselineRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[JobCreateResponse]:
    """Enqueue an async frozen baseline evaluation job with live confirmation gate."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    tid = services.resolve_track_id(track_id, sys_cfg)
    _validate_track_benchmark(benches=benches, track_id=tid, benchmark_id=body.benchmark_id)
    validate_live_execution_gate(
        mock=body.mock,
        confirm_live=body.confirm_live,
        run_budget_usd=body.run_budget_usd,
    )

    job = services.job_manager.submit_track_baseline(tid, body)
    return make_api_response(
        request,
        JobCreateResponse(
            job_id=job.job_id,
            kind=job.kind,
            status=job.status,
            track_id=job.track_id,
            benchmark_id=job.benchmark_id,
            created_utc=job.created_utc,
        ),
    )


@router.post(
    "/{track_id}/run",
    status_code=202,
    response_model=ApiResponse[JobCreateResponse],
)
def run_track_evolution(
    track_id: str,
    request: Request,
    body: TrackRunRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[JobCreateResponse]:
    """Enqueue an async bounded RSI evolution run job with live confirmation gate."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    tid = services.resolve_track_id(track_id, sys_cfg)
    _validate_track_benchmark(benches=benches, track_id=tid, benchmark_id=body.benchmark_id)
    validate_live_execution_gate(
        mock=body.mock,
        confirm_live=body.confirm_live,
        run_budget_usd=body.run_budget_usd,
    )

    job = services.job_manager.submit_track_run(tid, body)
    return make_api_response(
        request,
        JobCreateResponse(
            job_id=job.job_id,
            kind=job.kind,
            status=job.status,
            track_id=job.track_id,
            benchmark_id=job.benchmark_id,
            created_utc=job.created_utc,
        ),
    )


__all__ = ["router"]
