"""M22 Meta-evolution domain router: FSM state, ref-pinned harness, propose, and evaluate."""

from __future__ import annotations

import re
import subprocess
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.schemas.api import (
    ApiResponse,
    MetaEvaluateRequest,
    MetaHarnessResponse,
    MetaProposeRequest,
    MetaProposeResponse,
    MetaStateResponse,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.hypothesis import EvolutionHypothesis
from src.contracts.schemas.meta_review import (
    FsmStateRecord,
    HarnessRevisionProposal,
    MetaRevisionDecision,
)
from src.orchestrator.island_ratchet import IslandRatchet

router = APIRouter(
    prefix="/api/v1/meta",
    tags=["meta"],
    dependencies=[Depends(require_bearer_auth)],
)

_SAFE_GIT_REF_RE = re.compile(r"^[A-Za-z0-9_./-]+$")


def _validate_git_ref(ref: str) -> str:
    stripped = ref.strip()
    if (
        not stripped
        or stripped.startswith("-")
        or ".." in stripped
        or not _SAFE_GIT_REF_RE.match(stripped)
    ):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_GIT_REF", "message": f"Unsafe git ref {ref!r}"},
        )
    return stripped


@router.get("/state", response_model=ApiResponse[MetaStateResponse])
def get_meta_state(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[MetaStateResponse]:
    """Return current M3/M18 FSM state keyed by TrackId."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    ledger = services.get_ledger(sys_cfg)
    persisted = ledger.list_fsm_states()
    states: dict[TrackId, FsmStateRecord] = {}
    for tid in sorted(sys_cfg.tracks.keys(), key=lambda item: item.value):
        states[tid] = persisted.get(
            tid,
            ledger.get_fsm_state(tid, default_harness_commit="bootstrap"),
        )
    return make_api_response(
        request,
        MetaStateResponse(
            states=states,
            outer_coordinator_frozen=sys_cfg.outer_coordinator_frozen,
        ),
    )


@router.get("/harness/{track_id}", response_model=ApiResponse[MetaHarnessResponse])
def get_meta_harness(
    track_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    ref: Annotated[str, Query(min_length=1)] = "active",
) -> ApiResponse[MetaHarnessResponse]:
    """Load read-only ref-pinned harness files from M2 HarnessRegistry."""
    sys_cfg, _, _, _ = services.load_effective_configs()
    tid = services.resolve_track_id(track_id, sys_cfg)
    safe_ref = _validate_git_ref(ref)
    ledger = services.get_ledger(sys_cfg)
    _, harness_registry = services.build_meta_evolver(sys_cfg, ledger)
    harness_registry.init_or_open(tid)
    try:
        files = harness_registry.load_harness(tid, safe_ref)
    except subprocess.CalledProcessError as exc:
        raise KeyError(f"Harness ref {safe_ref!r} not found for {tid.value}") from exc
    skills = tuple(
        sorted(k for k in files if "/skills/" in k or k.startswith("skills/"))
    )
    return make_api_response(
        request,
        MetaHarnessResponse(
            track_id=tid,
            ref=safe_ref,
            files=files,
            skills=skills,
            output_schema_name="EvolutionHypothesis",
            output_json_schema=EvolutionHypothesis.model_json_schema(),
        ),
    )


@router.post("/propose", response_model=ApiResponse[MetaProposeResponse])
def propose_meta_revision(
    request: Request,
    body: MetaProposeRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[MetaProposeResponse]:
    """Propose an outer harness revision via M3 MetaEvolver (enters PENDING_AB_EVAL)."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    if sys_cfg.outer_coordinator_frozen:
        raise ReadOnlyViolationError(
            "Part 1 (Outer Coordinator & Track-specific Systematic Prompts) "
            "is frozen and immutable by design"
        )
    services.resolve_track_id(body.track_id.value, sys_cfg)
    if body.benchmark_id not in benches.benchmarks:
        raise KeyError(f"Unknown benchmark {body.benchmark_id!r}")
    bench = benches.benchmarks[body.benchmark_id]
    if bench.track_id != body.track_id:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "BENCHMARK_TRACK_MISMATCH",
                "message": (
                    f"Benchmark {body.benchmark_id!r} belongs to {bench.track_id.value}, "
                    f"not {body.track_id.value}"
                ),
            },
        )

    if "\x00" in body.rationale:
        raise ValueError("NUL byte is forbidden in rationale")
    for rel_path, content in body.file_updates.items():
        if "\x00" in rel_path or "\x00" in content:
            raise ValueError("NUL byte is forbidden in file_updates")

    ws_root = services.get_workspace_root(sys_cfg)
    ledger = services.get_ledger(sys_cfg)
    ratchet = IslandRatchet(ws_root, services.config.repo_root)
    track_benchmarks = [
        spec.benchmark_id
        for spec in benches.benchmarks.values()
        if spec.track_id == body.track_id
    ]
    ratchet.init_or_open(body.track_id, track_benchmarks)
    evolver, harness_registry = services.build_meta_evolver(sys_cfg, ledger)
    active_harness = harness_registry.init_or_open(body.track_id)
    ledger.upsert_fsm_state(
        ledger.get_fsm_state(body.track_id, default_harness_commit=active_harness)
    )

    proposal = HarnessRevisionProposal(
        track_id=body.track_id,
        benchmark_id=body.benchmark_id,
        file_updates=body.file_updates,
        rationale=body.rationale,
    )
    revision_id = evolver.propose_revision(body.track_id, body.benchmark_id, proposal)
    updated_state = ledger.get_fsm_state(body.track_id, default_harness_commit=active_harness)
    return make_api_response(
        request,
        MetaProposeResponse(
            revision_id=revision_id,
            track_id=body.track_id,
            benchmark_id=body.benchmark_id,
            fsm_state=updated_state,
        ),
    )


@router.post("/evaluate", response_model=ApiResponse[MetaRevisionDecision])
def evaluate_meta_revision(
    request: Request,
    body: MetaEvaluateRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[MetaRevisionDecision]:
    """Adjudicate a pending paired A/B harness revision via M3 zero-intercept OLS."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    if sys_cfg.outer_coordinator_frozen:
        raise ReadOnlyViolationError(
            "Part 1 (Outer Coordinator & Track-specific Systematic Prompts) "
            "is frozen and immutable by design"
        )
    services.resolve_track_id(body.track_id.value, sys_cfg)
    if body.benchmark_id not in benches.benchmarks:
        raise KeyError(f"Unknown benchmark {body.benchmark_id!r}")
    bench = benches.benchmarks[body.benchmark_id]
    if bench.track_id != body.track_id:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "BENCHMARK_TRACK_MISMATCH",
                "message": (
                    f"Benchmark {body.benchmark_id!r} belongs to {bench.track_id.value}, "
                    f"not {body.track_id.value}"
                ),
            },
        )
    ledger = services.get_ledger(sys_cfg)
    evolver, _ = services.build_meta_evolver(sys_cfg, ledger)
    decision = evolver.evaluate_pending_revision(body.track_id, body.benchmark_id)
    return make_api_response(request, decision)


__all__ = ["router"]
