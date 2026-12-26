"""External GitHub training repository adapter router (Part 2 mount & generational runs)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
)
from src.api.security import validate_live_execution_gate
from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.schemas.api import (
    ApiResponse,
    ExternalRepoDeleteResponse,
    ExternalRepoListResponse,
    ExternalRepoRunRequest,
    ExternalRepoStatusItem,
    ExternalRepoValidateRequest,
    ExternalRepoValidateResponse,
    JobCreateResponse,
)
from src.contracts.schemas.external_repo import (
    ExternalRepoMountSpec,
    load_external_repos_config,
)
from src.runtime.external_repo_adapter import ExternalRepoAdapter

router = APIRouter(
    prefix="/api/v1/external-repos",
    tags=["external-repos"],
    dependencies=[Depends(require_bearer_auth)],
)

_REGISTRY_FILENAME: str = "external_repos_registry.json"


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
                registry[str(key)] = ExternalRepoMountSpec.model_validate(item)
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
    registry_path.write_text(
        json.dumps(serialized, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return registry_path


def _save_registered_external_repo(services: ApiServices, spec: ExternalRepoMountSpec) -> Path:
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


@router.post("/register", response_model=ApiResponse[ExternalRepoStatusItem])
def register_external_repo(
    request: Request,
    body: ExternalRepoValidateRequest,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoStatusItem]:
    """Register or update an external GitHub training repository mount specification."""
    _save_registered_external_repo(services, body.spec)
    builtins = _load_builtin_external_repos(services)
    adapter = ExternalRepoAdapter()
    mounted, valid, issues = adapter.validate_mount(body.spec, services.config.repo_root)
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


@router.post("/{repo_id}/delete", response_model=ApiResponse[ExternalRepoDeleteResponse])
def delete_external_repo(
    repo_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[ExternalRepoDeleteResponse]:
    """Delete a user-registered external repo (or revert an overridden built-in template)."""
    builtins = _load_builtin_external_repos(services)
    registry = _load_user_external_repos_registry(services)
    if repo_id in registry:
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


__all__ = ["router"]
