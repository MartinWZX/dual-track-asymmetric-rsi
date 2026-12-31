"""M21-M22 Tracks domain router: dynamic track metadata and async baseline/run jobs."""

from __future__ import annotations

import hashlib
import json
import subprocess
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.api.security import (
    resolve_safe_subpath,
    sanitize_text_for_api,
    validate_live_execution_gate,
)
from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.schemas.api import (
    ApiResponse,
    JobCreateResponse,
    TrackAxisFileResponse,
    TrackBaselineRequest,
    TrackDetailResponse,
    TrackExportRequest,
    TrackExportResponse,
    TrackListResponse,
    TrackRunRequest,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import BenchmarkSpec, ExtrapolationBenchConfig, SystemConfig
from src.orchestrator.island_ratchet import get_track_repo_lock
from src.orchestrator.patch_engine import (
    MD_END_MARKER,
    MD_START_MARKER,
    PY_END_MARKER,
    PY_START_MARKER,
)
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


def _extract_evolve_block_info(
    file_path: str,
    content: str,
) -> tuple[str | None, int | None, int | None]:
    start_marker = MD_START_MARKER if file_path.endswith(".md") else PY_START_MARKER
    end_marker = MD_END_MARKER if file_path.endswith(".md") else PY_END_MARKER
    lines = content.splitlines(keepends=True)
    start_line: int | None = None
    end_line: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.rstrip("\r\n")
        if stripped == start_marker and start_line is None:
            start_line = idx
        elif stripped == end_marker and start_line is not None:
            end_line = idx
            break
    if start_line is None or end_line is None or start_line >= end_line:
        return None, None, None
    body = "".join(lines[start_line : end_line - 1])
    return body, start_line, end_line


def _read_frontier_axis_file(
    *,
    services: ApiServices,
    sys_cfg: SystemConfig,
    track_id: TrackId,
    benchmark_id: str,
    file_path: str,
) -> tuple[str, str] | None:
    ws_root = services.get_workspace_root(sys_cfg)
    track_repo = ws_root / track_id.value / "track_repo"
    with get_track_repo_lock(track_repo):
        if not (track_repo / ".git").exists():
            return None
        ref_proc = subprocess.run(
            ["git", "rev-parse", "--verify", f"refs/heads/frontier-{benchmark_id}"],
            cwd=track_repo,
            capture_output=True,
            text=True,
            timeout=30.0,
            check=False,
        )
        if ref_proc.returncode != 0:
            return None
        commit_sha = ref_proc.stdout.strip()
        if not commit_sha:
            return None
        show_proc = subprocess.run(
            ["git", "show", f"{commit_sha}:{file_path}"],
            cwd=track_repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30.0,
            check=False,
        )
        if show_proc.returncode != 0:
            return None
        return commit_sha[:12], show_proc.stdout


@router.get("/{track_id}/axis-file", response_model=ApiResponse[TrackAxisFileResponse])
def get_track_axis_file(
    track_id: str,
    file_path: Annotated[str, Query(min_length=1)],
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    benchmark_id: Annotated[str | None, Query()] = None,
) -> ApiResponse[TrackAxisFileResponse]:
    """Read a white-box evolvable axis target file and locate its EVOLVE-BLOCK."""
    sys_cfg, benches, _, _ = services.load_effective_configs()
    tid = services.resolve_track_id(track_id, sys_cfg)
    spec = sys_cfg.tracks[tid]
    schedule = services.load_track_schedule(spec.schedule_path)

    matched_axis: str | None = None
    for axis in schedule.axes:
        if file_path in axis.mutable_files:
            matched_axis = axis.axis_id
            break
    if matched_axis is None:
        raise ReadOnlyViolationError(
            f"File {file_path!r} is not an evolvable axis target for {tid.value}"
        )

    safe_target = resolve_safe_subpath(services.config.repo_root, file_path, must_exist=True)
    source_ref = "baseline"
    raw_content: str | None = None

    if benchmark_id is not None and benchmark_id.strip():
        clean_bench = benchmark_id.strip()
        _validate_track_benchmark(benches=benches, track_id=tid, benchmark_id=clean_bench)
        frontier_result = _read_frontier_axis_file(
            services=services,
            sys_cfg=sys_cfg,
            track_id=tid,
            benchmark_id=clean_bench,
            file_path=file_path,
        )
        if frontier_result is not None:
            source_ref, raw_content = frontier_result

    if raw_content is None:
        raw_content = safe_target.read_text(encoding="utf-8")

    block_body, start_line, end_line = _extract_evolve_block_info(file_path, raw_content)
    safe_content = sanitize_text_for_api(raw_content, repo_root=services.config.repo_root)
    safe_block = (
        sanitize_text_for_api(block_body, repo_root=services.config.repo_root)
        if block_body is not None
        else None
    )
    return make_api_response(
        request,
        TrackAxisFileResponse(
            track_id=tid,
            axis_id=matched_axis,
            file_path=file_path,
            source_ref=source_ref,
            content=safe_content,
            evolve_block_content=safe_block,
            evolve_start_line=start_line,
            evolve_end_line=end_line,
        ),
    )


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


@router.post(
    "/{track_id}/export",
    response_model=ApiResponse[TrackExportResponse],
)
def export_track_model(
    track_id: str,
    request: Request,
    body: TrackExportRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[TrackExportResponse]:
    """Directly export converged frontier artifacts for a track/benchmark (no optimization)."""
    if body.export_format != "native":
        raise HTTPException(
            status_code=400,
            detail={
                "code": "UNSUPPORTED_EXPORT_FORMAT",
                "message": (
                    f"Built-in surrogate track {track_id!r} supports only export_format='native'; "
                    f"got {body.export_format!r}. Use an external repository export_entrypoint "
                    "for ONNX/SafeTensors/GGUF weight exports."
                ),
            },
        )
    sys_cfg, benches, _, _ = services.load_effective_configs()
    tid = services.resolve_track_id(track_id, sys_cfg)
    _validate_track_benchmark(benches=benches, track_id=tid, benchmark_id=body.benchmark_id)
    spec = sys_cfg.tracks[tid]
    schedule = services.load_track_schedule(spec.schedule_path)
    ws_root = services.get_workspace_root(sys_cfg)
    track_repo = ws_root / tid.value / "track_repo"

    commit_hash = "bootstrap"
    file_contents_map: dict[str, bytes] = {}
    with get_track_repo_lock(track_repo):
        if (track_repo / ".git").exists():
            ref_proc = subprocess.run(
                ["git", "rev-parse", "--verify", f"refs/heads/frontier-{body.benchmark_id}"],
                cwd=track_repo,
                capture_output=True,
                text=True,
                timeout=30.0,
                check=False,
            )
            if ref_proc.returncode == 0 and ref_proc.stdout.strip():
                commit_hash = ref_proc.stdout.strip()
        if commit_hash != "bootstrap" and (track_repo / ".git").exists():
            for axis in schedule.axes:
                for rel_file in axis.mutable_files:
                    show_proc = subprocess.run(
                        ["git", "show", f"{commit_hash}:{rel_file}"],
                        cwd=track_repo,
                        capture_output=True,
                        timeout=30.0,
                        check=False,
                    )
                    if show_proc.returncode == 0:
                        file_contents_map[rel_file] = show_proc.stdout

    exports_root = (ws_root / "exports").resolve()
    bench_exports_root = (exports_root / tid.value / body.benchmark_id).resolve()
    subdir = (
        body.output_subdir.strip()
        if (body.output_subdir and body.output_subdir.strip())
        else commit_hash[:12]
    )
    export_dir = (bench_exports_root / subdir).resolve()
    if not export_dir.is_relative_to(bench_exports_root):
        raise ReadOnlyViolationError(
            f"Export output_subdir escaped benchmark export root: {subdir!r}"
        )
    export_dir.mkdir(parents=True, exist_ok=True)

    exported_files: list[str] = []
    file_hashes: dict[str, str] = {}
    for axis in schedule.axes:
        for rel_file in axis.mutable_files:
            content_bytes: bytes | None = file_contents_map.get(rel_file)
            if content_bytes is None:
                fallback = resolve_safe_subpath(
                    services.config.repo_root, rel_file, must_exist=True
                )
                content_bytes = fallback.read_bytes()
            dst = export_dir / rel_file
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(content_bytes)
            rel_posix = dst.relative_to(export_dir).as_posix()
            exported_files.append(rel_posix)
            file_hashes[rel_posix] = hashlib.sha256(content_bytes).hexdigest()

    ledger = services.get_ledger(sys_cfg)
    frontier_groups = ledger.get_pareto_frontier(track_id=tid, benchmark_id=body.benchmark_id)
    all_frontier = [
        exp for group in frontier_groups for exp in group.frontier_experiments
    ]
    best_score: float | None = (
        max(exp.primary_score for exp in all_frontier) if all_frontier else None
    )

    manifest_payload = {
        "track_id": tid.value,
        "benchmark_id": body.benchmark_id,
        "commit_hash": commit_hash,
        "export_format": body.export_format,
        "primary_score": best_score,
        "files": file_hashes,
    }
    manifest_bytes = (
        json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    (export_dir / "export_manifest.json").write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    return make_api_response(
        request,
        TrackExportResponse(
            track_id=tid,
            benchmark_id=body.benchmark_id,
            commit_hash=commit_hash,
            export_format=body.export_format,
            export_dir=export_dir.relative_to(ws_root.resolve()).as_posix(),
            exported_files=tuple(exported_files),
            manifest_sha256=manifest_sha,
            primary_score=best_score,
            notes="Direct export of converged frontier artifacts (outside optimization loop).",
        ),
    )


__all__ = ["router"]
