"""M21 Ledger domain router: pure read-only paginated queries and Pareto dashboard."""

from __future__ import annotations

import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.contracts.schemas.api import (
    ApiResponse,
    BaselineRecord,
    CostSummaryResponse,
    ExperimentDetailRecord,
    MetaRevisionRecord,
    PaginatedResponse,
    ParetoDashboardResponse,
)
from src.contracts.schemas.common import AbArm, TrackId
from src.contracts.schemas.eval_report import ExperimentRecord
from src.runtime.ledger import format_pareto_dashboard

router = APIRouter(
    prefix="/api/v1/ledger",
    tags=["ledger"],
    dependencies=[Depends(require_bearer_auth)],
)


def _filter_dashboard_sections(
    dashboard: str,
    *,
    track_id: TrackId | None,
    benchmark_id: str | None,
) -> str:
    if track_id is None and benchmark_id is None:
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
        if benchmark_id is not None and sec_bench.strip() != benchmark_id:
            continue
        kept.append(f"## {section}")
    if not kept:
        return f"{header}\n\nNo matching experiments recorded.\n"
    return f"{header}\n\n" + "\n".join(kept)


@router.get("/experiments", response_model=ApiResponse[PaginatedResponse[ExperimentRecord]])
def list_experiments(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    track_id: Annotated[TrackId | None, Query()] = None,
    benchmark_id: Annotated[str | None, Query()] = None,
    valid_only: Annotated[bool, Query()] = False,
    ab_arm: Annotated[AbArm | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[PaginatedResponse[ExperimentRecord]]:
    """Return paginated M18 experiments ordered by experiment_id DESC."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    items, total = ledger.query_experiments(
        track_id=track_id,
        benchmark_id=benchmark_id,
        valid_only=valid_only,
        ab_arm=ab_arm,
        limit=limit,
        offset=offset,
    )
    return make_api_response(
        request,
        PaginatedResponse[ExperimentRecord](
            items=tuple(items),
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


@router.get(
    "/experiments/{experiment_id}",
    response_model=ApiResponse[ExperimentDetailRecord],
)
def get_experiment_detail(
    experiment_id: int,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExperimentDetailRecord]:
    """Return full persisted experiment row with veto_reasons, error_buckets, and frontier flag."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    record = ledger.get_experiment(experiment_id)
    if record is None:
        raise KeyError(f"Experiment {experiment_id} not found")
    return make_api_response(request, record)


@router.get("/baselines", response_model=ApiResponse[PaginatedResponse[BaselineRecord]])
def list_baselines(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    track_id: Annotated[TrackId | None, Query()] = None,
    benchmark_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[PaginatedResponse[BaselineRecord]]:
    """Return paginated M18 baseline records ordered by baseline_id DESC."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    items, total = ledger.query_baselines(
        track_id=track_id,
        benchmark_id=benchmark_id,
        limit=limit,
        offset=offset,
    )
    return make_api_response(
        request,
        PaginatedResponse[BaselineRecord](
            items=tuple(items),
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/meta-revisions", response_model=ApiResponse[PaginatedResponse[MetaRevisionRecord]])
def list_meta_revisions(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    track_id: Annotated[TrackId | None, Query()] = None,
    benchmark_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[PaginatedResponse[MetaRevisionRecord]]:
    """Return paginated M3/M18 paired A/B OLS meta-revision records."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    items, total = ledger.query_meta_revisions(
        track_id=track_id,
        benchmark_id=benchmark_id,
        limit=limit,
        offset=offset,
    )
    return make_api_response(
        request,
        PaginatedResponse[MetaRevisionRecord](
            items=tuple(items),
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/pareto", response_model=ApiResponse[ParetoDashboardResponse])
def get_pareto_dashboard(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    track_id: Annotated[TrackId | None, Query()] = None,
    benchmark_id: Annotated[str | None, Query()] = None,
) -> ApiResponse[ParetoDashboardResponse]:
    """Return structured Pareto frontier groups plus M18 SSOT Markdown dashboard."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    groups = ledger.get_pareto_frontier(track_id=track_id, benchmark_id=benchmark_id)
    filtered_md = format_pareto_dashboard(
        ledger,
        track_id=track_id,
        benchmark_id=benchmark_id,
    )
    return make_api_response(
        request,
        ParetoDashboardResponse(groups=tuple(groups), markdown=filtered_md),
    )


@router.get("/costs", response_model=ApiResponse[CostSummaryResponse])
def get_cost_summary(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    utc_date: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    provider: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[CostSummaryResponse]:
    """Return daily/total API cost summary and paginated cost ledger entries."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    today_utc = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    entries, total, total_cost_usd = ledger.query_costs(
        utc_date=utc_date,
        provider=provider,
        limit=limit,
        offset=offset,
    )
    today_cost_usd = ledger.get_daily_cost(today_utc)
    return make_api_response(
        request,
        CostSummaryResponse(
            total_cost_usd=total_cost_usd,
            today_utc=today_utc,
            today_cost_usd=today_cost_usd,
            daily_budget_usd=sys_cfg.daily_budget_usd,
            entries=tuple(entries),
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


__all__ = ["router"]
