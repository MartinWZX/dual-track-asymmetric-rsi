"""External GitHub training repository adapter router (Part 2 mount & generational runs)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.api.security import (
    EXTERNAL_REPO_REGISTRY_LOCK,
    atomic_write_json,
    validate_live_execution_gate,
)
from src.contracts.exceptions import IntegrityViolationError, ReadOnlyViolationError
from src.contracts.schemas.api import (
    ApiResponse,
    ExternalRepoAnalyzeRequest,
    ExternalRepoAnalyzeResponse,
    ExternalRepoCodifyRequest,
    ExternalRepoCodifyResponse,
    ExternalRepoDeleteResponse,
    ExternalRepoExportRequest,
    ExternalRepoExportResponse,
    ExternalRepoHoldoutRequest,
    ExternalRepoHoldoutResponse,
    ExternalRepoListResponse,
    ExternalRepoRunRequest,
    ExternalRepoStatusItem,
    ExternalRepoValidateRequest,
    ExternalRepoValidateResponse,
    JobCreateResponse,
)
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import apply_runtime_overrides, resolve_runtime_env
from src.contracts.schemas.external_repo import (
    ExternalRepoMountSpec,
    load_external_repos_config,
)
from src.outer.api_router import ApiRouter
from src.outer.harness_registry import HarnessRegistry
from src.outer.planner import CloudPlanner
from src.runtime.external_repo_adapter import ExternalRepoAdapter

router = APIRouter(
    prefix="/api/v1/external-repos",
    tags=["external-repos"],
    dependencies=[Depends(require_bearer_auth)],
)

_REGISTRY_FILENAME: str = "external_repos_registry.json"
_logger = logging.getLogger(__name__)


def _load_builtin_external_repos(services: ApiServices) -> dict[str, ExternalRepoMountSpec]:
    cfg_path = services.config.repo_root / "configs" / "external_repos.yaml"
    return dict(load_external_repos_config(cfg_path).repos)


def _load_user_external_repos_registry(services: ApiServices) -> dict[str, ExternalRepoMountSpec]:
    sys_cfg, _, _, _ = services.load_effective_configs()
    ws_root = services.get_workspace_root(sys_cfg)
    registry_path = ws_root / _REGISTRY_FILENAME
    registry: dict[str, ExternalRepoMountSpec] = {}
    if registry_path.is_file():
        raw = json.loads(registry_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key, item in raw.items():
                try:
                    registry[str(key)] = ExternalRepoMountSpec.model_validate(item)
                except ValidationError:
                    _logger.warning(
                        "Skipping policy-invalid legacy external repo entry %r",
                        str(key),
                    )
                    continue
    return registry


def _load_merged_external_repos(services: ApiServices) -> dict[str, ExternalRepoMountSpec]:
    merged = _load_builtin_external_repos(services)
    merged.update(_load_user_external_repos_registry(services))
    return merged


def _write_user_external_repos_registry(
    services: ApiServices,
    registry: dict[str, ExternalRepoMountSpec],
) -> Path:
    sys_cfg, _, _, _ = services.load_effective_configs()
    ws_root = services.get_workspace_root(sys_cfg)
    ws_root.mkdir(parents=True, exist_ok=True)
    registry_path = ws_root / _REGISTRY_FILENAME
    serialized = {
        key: spec.model_dump(mode="json")
        for key, spec in sorted(registry.items())
    }
    atomic_write_json(registry_path, serialized)
    return registry_path


def _save_registered_external_repo(services: ApiServices, spec: ExternalRepoMountSpec) -> Path:
    with EXTERNAL_REPO_REGISTRY_LOCK:
        registry = _load_user_external_repos_registry(services)
        registry[spec.repo_id] = spec
        return _write_user_external_repos_registry(services, registry)


@router.get("", response_model=ApiResponse[ExternalRepoListResponse])
def list_external_repos(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoListResponse]:
    """List configured and user-registered external GitHub training repositories."""
    adapter = ExternalRepoAdapter()
    builtins = _load_builtin_external_repos(services)
    merged = dict(builtins)
    merged.update(_load_user_external_repos_registry(services))
    items: list[ExternalRepoStatusItem] = []
    for repo_id in sorted(merged.keys()):
        spec = merged[repo_id]
        mounted, valid, issues = adapter.validate_mount(spec, services.config.repo_root)
        items.append(
            ExternalRepoStatusItem(
                spec=spec,
                mounted=mounted,
                valid=valid,
                issues=issues,
                is_builtin=(repo_id in builtins),
            )
        )
    return make_api_response(request, ExternalRepoListResponse(repos=tuple(items)))


@router.post("/validate", response_model=ApiResponse[ExternalRepoValidateResponse])
def validate_external_repo(
    request: Request,
    body: ExternalRepoValidateRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoValidateResponse]:
    """Validate an external training repository mount spec without persisting it."""
    adapter = ExternalRepoAdapter()
    mounted, valid, issues = adapter.validate_mount(body.spec, services.config.repo_root)
    return make_api_response(
        request,
        ExternalRepoValidateResponse(
            repo_id=body.spec.repo_id,
            mounted=mounted,
            valid=valid,
            issues=issues,
        ),
    )


@router.post("/analyze", response_model=ApiResponse[ExternalRepoAnalyzeResponse])
def analyze_external_repo(
    request: Request,
    body: ExternalRepoAnalyzeRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoAnalyzeResponse]:
    """Analyze a cloned training repo once via Part 1 Skill+CLI+Schema to route Track A/B."""
    services.check_rate_limit("external_repos:analyze", max_requests=60, window_sec=60.0)
    validate_live_execution_gate(
        mock=body.mock,
        confirm_live=body.confirm_live,
        run_budget_usd=body.run_budget_usd,
    )
    adapter = ExternalRepoAdapter()
    inspection = adapter.inspect_repo_structure(
        body.local_path,
        services.config.repo_root,
        github_url=body.github_url,
        repo_id_hint=body.repo_id,
    )

    merged = _load_merged_external_repos(services)
    existing_spec = merged.get(inspection.repo_id_hint)
    if existing_spec is None:
        existing_spec = next(
            (s for s in merged.values() if s.local_path == body.local_path),
            None,
        )
    already_codified = bool(
        existing_spec is not None and existing_spec.pipeline_status == "codified_locked"
    )
    existing_sha = (
        existing_spec.codified_profile_sha256
        if (existing_spec is not None and already_codified)
        else None
    )

    sys_cfg, _, pricing_cfg, _ = services.load_effective_configs()
    ws_root = services.get_workspace_root(sys_cfg)
    env_vars = resolve_runtime_env(
        env_file=services.config.repo_root / ".env",
        cli_overrides={
            "RSI_PROVIDER": "mock" if body.mock else body.provider,
            "RSI_LOCAL_CLI_AGENT": body.cli_agent,
        },
    )
    resolved_cfg = apply_runtime_overrides(
        sys_cfg,
        env_vars=env_vars,
        run_budget_usd=(body.run_budget_usd if not body.mock else None),
    )
    ledger = services.get_ledger(resolved_cfg)
    harness_dirs = {tid: tspec.harness_dir for tid, tspec in resolved_cfg.tracks.items()}
    harness_registry = HarnessRegistry(
        ws_root, services.config.repo_root, harness_dirs=harness_dirs
    )
    active_harness = harness_registry.init_or_open(TrackId.TRACK_A)
    harness_files = harness_registry.load_harness(TrackId.TRACK_A, active_harness)

    eff_provider = (
        "mock"
        if body.mock
        else (body.provider or env_vars.get("RSI_PROVIDER") or "local_cli").strip().lower()
    )
    eff_agent = (
        (body.cli_agent or env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy")
        if eff_provider == "local_cli"
        else None
    )
    api_router = ApiRouter(
        resolved_cfg,
        pricing_cfg,
        ledger,
        env_vars=env_vars,
        cli_agent=eff_agent,
    )
    if body.model is not None:
        active_model = body.model
    elif eff_provider == "mock":
        active_model = "mock-coding"
    elif eff_provider == "local_cli":
        cand_model = f"local-cli/{eff_agent}"
        active_model = cand_model if cand_model in pricing_cfg.models else "local-cli/custom"
    elif eff_provider == "anthropic":
        active_model = "claude-3-5-haiku-20241022"
    else:
        active_model = "gpt-4o-mini"

    planner = CloudPlanner(
        api_router,
        model=active_model,
        max_schema_retries=resolved_cfg.max_schema_retries,
    )
    plan = planner.analyze_external_repo(
        inspection=inspection,
        harness_files=harness_files,
        mock=body.mock,
        user_prompt=body.user_prompt,
    )
    return make_api_response(
        request,
        ExternalRepoAnalyzeResponse(
            inspection=inspection,
            plan=plan,
            already_codified=already_codified,
            codified_profile_sha256=existing_sha,
        ),
    )


@router.post("/register", response_model=ApiResponse[ExternalRepoStatusItem])
def register_external_repo(
    request: Request,
    body: ExternalRepoValidateRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoStatusItem]:
    """Register or update an external GitHub training repository mount specification."""
    adapter = ExternalRepoAdapter()
    mounted, valid, issues = adapter.validate_mount(body.spec, services.config.repo_root)
    if mounted:
        policy_issues = [
            msg
            for msg in issues
            if "copyleft" in msg.lower() or "ultralytics" in msg.lower()
        ]
        if policy_issues:
            raise ReadOnlyViolationError(
                f"External repo {body.spec.repo_id!r} rejected by license policy: "
                f"{'; '.join(policy_issues)}"
            )
    with EXTERNAL_REPO_REGISTRY_LOCK:
        registry = _load_user_external_repos_registry(services)
        existing = registry.get(body.spec.repo_id)
        if (
            existing is not None
            and existing.pipeline_status == "codified_locked"
            and not body.unlock_codified
        ):
            raise ReadOnlyViolationError(
                f"External repo {body.spec.repo_id!r} pipeline is codified_locked "
                f"(sha256={existing.codified_profile_sha256}); pass unlock_codified=True "
                "to overwrite"
            )
        registry[body.spec.repo_id] = body.spec
        _write_user_external_repos_registry(services, registry)
    builtins = _load_builtin_external_repos(services)
    return make_api_response(
        request,
        ExternalRepoStatusItem(
            spec=body.spec,
            mounted=mounted,
            valid=valid,
            issues=issues,
            is_builtin=(body.spec.repo_id in builtins),
        ),
    )


@router.post("/{repo_id}/codify", response_model=ApiResponse[ExternalRepoCodifyResponse])
def codify_external_repo(
    repo_id: str,
    request: Request,
    body: ExternalRepoCodifyRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoCodifyResponse]:
    """Scaffold missing EVOLVE-BLOCK recipes, validate mount, and lock codified SHA-256."""
    with EXTERNAL_REPO_REGISTRY_LOCK:
        merged = _load_merged_external_repos(services)
        if repo_id not in merged:
            raise HTTPException(
                status_code=404,
                detail={"code": "NOT_FOUND", "message": f"Unknown external repo {repo_id!r}"},
            )
        spec = merged[repo_id]
        if (
            spec.pipeline_status == "codified_locked"
            and spec.codified_profile_sha256 is not None
            and not body.force_recodify
        ):
            return make_api_response(
                request,
                ExternalRepoCodifyResponse(
                    repo_id=repo_id,
                    pipeline_status="codified_locked",
                    codified_profile_sha256=spec.codified_profile_sha256,
                    created_files=(),
                    spec=spec,
                ),
            )

        adapter = ExternalRepoAdapter()
        locked_spec, created_files = adapter.codify_repo_pipeline(
            spec,
            services.config.repo_root,
            scaffold_missing_recipes=body.scaffold_missing_recipes,
        )
        registry = _load_user_external_repos_registry(services)
        registry[locked_spec.repo_id] = locked_spec
        _write_user_external_repos_registry(services, registry)
    assert locked_spec.codified_profile_sha256 is not None
    return make_api_response(
        request,
        ExternalRepoCodifyResponse(
            repo_id=repo_id,
            pipeline_status=locked_spec.pipeline_status,
            codified_profile_sha256=locked_spec.codified_profile_sha256,
            created_files=created_files,
            spec=locked_spec,
        ),
    )


@router.post("/{repo_id}/delete", response_model=ApiResponse[ExternalRepoDeleteResponse])
def delete_external_repo(
    repo_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoDeleteResponse]:
    """Delete a user-registered external repo (or revert an overridden built-in template)."""
    builtins = _load_builtin_external_repos(services)
    with EXTERNAL_REPO_REGISTRY_LOCK:
        registry = _load_user_external_repos_registry(services)
        if repo_id in registry:
            if registry[repo_id].pipeline_status == "codified_locked":
                raise ReadOnlyViolationError(
                    f"External repo {repo_id!r} is codified_locked; unlock it before deleting"
                )
            del registry[repo_id]
            _write_user_external_repos_registry(services, registry)
            return make_api_response(
                request,
                ExternalRepoDeleteResponse(
                    repo_id=repo_id,
                    deleted=True,
                    restored_builtin=(repo_id in builtins),
                ),
            )
    if repo_id in builtins:
        raise ReadOnlyViolationError(
            f"Built-in external repo template {repo_id!r} cannot be deleted"
        )
    raise HTTPException(
        status_code=404,
        detail={"code": "NOT_FOUND", "message": f"Unknown external repo {repo_id!r}"},
    )


@router.post(
    "/{repo_id}/run",
    status_code=202,
    response_model=ApiResponse[JobCreateResponse],
)
def run_external_repo(
    repo_id: str,
    request: Request,
    body: ExternalRepoRunRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[JobCreateResponse]:
    """Enqueue an async generational comparison run for a mounted external training repo."""
    merged = _load_merged_external_repos(services)
    if repo_id not in merged:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": f"Unknown external repo {repo_id!r}"},
        )
    spec = merged[repo_id]
    validate_live_execution_gate(
        mock=body.mock,
        confirm_live=body.confirm_live,
        run_budget_usd=body.run_budget_usd,
    )
    if not body.mock:
        adapter = ExternalRepoAdapter()
        mounted, valid, issues = adapter.validate_mount(spec, services.config.repo_root)
        if mounted:
            blocking = [
                msg
                for msg in issues
                if "copyleft" in msg.lower()
                or "ultralytics" in msg.lower()
                or "overlaps read-only" in msg.lower()
            ]
            if blocking:
                raise ReadOnlyViolationError(
                    f"External repo {repo_id!r} blocked from live run: {'; '.join(blocking)}"
                )
        if (
            spec.pipeline_status == "codified_locked"
            and spec.codified_profile_sha256 is not None
            and spec.compute_profile_sha256() != spec.codified_profile_sha256
        ):
            raise IntegrityViolationError(
                f"External repo {repo_id!r} codified profile SHA-256 mismatch"
            )
        if not mounted or not valid:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "EXTERNAL_REPO_INVALID_MOUNT",
                    "message": (
                        f"External repo {repo_id!r} is not ready for live execution: "
                        f"{'; '.join(issues) or 'repository not mounted'}"
                    ),
                },
            )
    job = services.job_manager.submit_external_repo_run(spec, body)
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
    "/{repo_id}/export",
    response_model=ApiResponse[ExternalRepoExportResponse],
)
def export_external_repo(
    repo_id: str,
    request: Request,
    body: ExternalRepoExportRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoExportResponse]:
    """Directly export the converged external repository baseline model (no optimization)."""
    merged = _load_merged_external_repos(services)
    if repo_id not in merged:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": f"Unknown external repo {repo_id!r}"},
        )
    spec = merged[repo_id]
    if not body.mock:
        validate_live_execution_gate(
            mock=False,
            confirm_live=body.confirm_live,
            run_budget_usd=0.0,
            require_budget=False,
        )
    sys_cfg, _, _, _ = services.load_effective_configs()
    ws_root = services.get_workspace_root(sys_cfg)
    adapter = ExternalRepoAdapter(
        train_timeout_sec=sys_cfg.sandbox_train_timeout_sec,
        poll_interval_sec=sys_cfg.hardware_poll_interval_sec,
    )
    exported = adapter.export_baseline_model(
        spec,
        ws_root,
        services.config.repo_root,
        export_format=body.export_format,
        output_subdir=body.output_subdir,
        mock=body.mock,
    )
    return make_api_response(
        request,
        ExternalRepoExportResponse.model_validate(exported),
    )


@router.post(
    "/{repo_id}/holdout",
    response_model=ApiResponse[ExternalRepoHoldoutResponse],
)
def run_external_repo_holdout(
    repo_id: str,
    request: Request,
    body: ExternalRepoHoldoutRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoHoldoutResponse]:
    """Run isolated sealed holdout evaluation strictly outside the optimization loop."""
    merged = _load_merged_external_repos(services)
    if repo_id not in merged:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": f"Unknown external repo {repo_id!r}"},
        )
    spec = merged[repo_id]
    if not body.mock:
        validate_live_execution_gate(
            mock=False,
            confirm_live=body.confirm_live,
            run_budget_usd=0.0,
            require_budget=False,
        )
    sys_cfg, _, _, _ = services.load_effective_configs()
    ws_root = services.get_workspace_root(sys_cfg)
    adapter = ExternalRepoAdapter(
        train_timeout_sec=sys_cfg.sandbox_train_timeout_sec,
        poll_interval_sec=sys_cfg.hardware_poll_interval_sec,
    )
    holdout_result = adapter.run_sealed_holdout_eval(
        spec,
        ws_root,
        services.config.repo_root,
        mock=body.mock,
    )
    return make_api_response(
        request,
        ExternalRepoHoldoutResponse.model_validate(holdout_result),
    )


__all__ = ["router"]
