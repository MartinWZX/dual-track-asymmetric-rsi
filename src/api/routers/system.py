"""M21 System domain router: public /health and protected manifest/config/env endpoints."""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import shutil
import subprocess
import threading
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Request

from src.api.dependencies import (
    ApiServices,
    get_services,
    make_api_response,
    require_bearer_auth,
    utc_now_iso,
)
from src.api.security import sanitize_text_for_api
from src.contracts.exceptions import IntegrityViolationError
from src.contracts.schemas.api import (
    ApiResponse,
    HealthResponse,
    ManifestVerifyRequest,
    ManifestVerifyResponse,
    RuntimeEnvStatusResponse,
    SystemConfigSummaryResponse,
)
from src.runtime.sandbox_runner import verify_eval_manifest

router = APIRouter(prefix="/api/v1", tags=["system"])

_GPU_PROBE_LOCK = threading.Lock()
_GPU_PROBE_CACHE: tuple[tuple[str | None, bool], float, bool] | None = None
_GPU_PROBE_TTL_SEC: float = 10.0


def _probe_gpu_available() -> bool:
    """Return True only when an actual GPU driver/device responds cleanly (TTL-cached)."""
    global _GPU_PROBE_CACHE
    has_pynvml = importlib.util.find_spec("pynvml") is not None
    nvidia_smi = shutil.which("nvidia-smi")
    probe_key = (nvidia_smi, has_pynvml)
    now = time.monotonic()
    with _GPU_PROBE_LOCK:
        if (
            _GPU_PROBE_CACHE is not None
            and _GPU_PROBE_CACHE[0] == probe_key
            and (now - _GPU_PROBE_CACHE[1]) < _GPU_PROBE_TTL_SEC
        ):
            return _GPU_PROBE_CACHE[2]

    detected = False
    if has_pynvml:
        with contextlib.suppress(Exception):
            nvml = importlib.import_module("pynvml")
            init_fn = getattr(nvml, "nvmlInit", None)
            if callable(init_fn):
                init_fn()
                try:
                    count_fn = getattr(nvml, "nvmlDeviceGetCount", None)
                    if callable(count_fn):
                        raw = count_fn()
                        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                            detected = True
                finally:
                    shutdown_fn = getattr(nvml, "nvmlShutdown", None)
                    if callable(shutdown_fn):
                        with contextlib.suppress(Exception):
                            shutdown_fn()
    if not detected and nvidia_smi is not None:
        try:
            proc = subprocess.run(
                [nvidia_smi, "-L"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            detected = proc.returncode == 0 and bool(proc.stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            detected = False

    with _GPU_PROBE_LOCK:
        _GPU_PROBE_CACHE = (probe_key, time.monotonic(), detected)
    return detected


@router.get("/health", response_model=ApiResponse[HealthResponse])
def get_health(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[HealthResponse]:
    """Sole public liveness and non-secret runtime posture probe."""
    services.check_rate_limit("system:health", max_requests=300, window_sec=60.0)
    sys_cfg, _, _, _ = services.load_effective_configs()
    health_status: Literal["ok", "degraded"] = "ok"
    try:
        services.job_store.list_jobs(limit=1, offset=0)
    except Exception:
        health_status = "degraded"
    payload = HealthResponse(
        status=health_status,
        version="0.1.0",
        runtime_profile=sys_cfg.runtime_profile,
        sandbox_mode=sys_cfg.sandbox_mode,
        auth_enabled=bool(services.config.api_token),
        docs_enabled=services.config.enable_docs,
        web_only_operations=sys_cfg.web_only_operations,
        timestamp_utc=utc_now_iso(),
    )
    return make_api_response(request, payload)


@router.post(
    "/manifest/verify",
    response_model=ApiResponse[ManifestVerifyResponse],
    dependencies=[Depends(require_bearer_auth)],
)
def verify_manifest(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    body: Annotated[ManifestVerifyRequest | None, Body()] = None,
) -> ApiResponse[ManifestVerifyResponse]:
    """Invoke M16 verify_eval_manifest SSOT against eval_readonly/integrity_manifest.sha256."""
    req_body = body if body is not None else ManifestVerifyRequest()
    sys_cfg, _, _, _ = services.load_effective_configs()
    manifest_path = services.resolve_repo_path(sys_cfg.eval_manifest_path)
    safe_manifest_path = sanitize_text_for_api(
        str(manifest_path), repo_root=services.config.repo_root
    )
    try:
        anchor = verify_eval_manifest(
            services.config.repo_root,
            manifest_path,
            sys_cfg.eval_manifest_anchor_sha256,
        )
    except IntegrityViolationError as exc:
        if not req_body.check_only:
            raise
        return make_api_response(
            request,
            ManifestVerifyResponse(
                verified=False,
                manifest_path=safe_manifest_path,
                anchor_sha256=None,
                error_message=sanitize_text_for_api(
                    str(exc), repo_root=services.config.repo_root
                ),
            ),
        )
    return make_api_response(
        request,
        ManifestVerifyResponse(
            verified=True,
            manifest_path=safe_manifest_path,
            anchor_sha256=anchor,
            error_message=None,
        ),
    )


@router.get(
    "/config",
    response_model=ApiResponse[SystemConfigSummaryResponse],
    dependencies=[Depends(require_bearer_auth)],
)
def get_config_summary(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[SystemConfigSummaryResponse]:
    """Return redacted effective system, benchmark, and pricing configuration."""
    sys_cfg, benches, pricing, _ = services.load_effective_configs()
    safe_manifest = sanitize_text_for_api(
        str(services.resolve_repo_path(sys_cfg.eval_manifest_path)),
        repo_root=services.config.repo_root,
    )
    payload = SystemConfigSummaryResponse(
        runtime_profile=sys_cfg.runtime_profile,
        sandbox_mode=sys_cfg.sandbox_mode,
        knowledge_cutoff_date=sys_cfg.knowledge_cutoff_date,
        daily_budget_usd=sys_cfg.daily_budget_usd,
        run_budget_usd=sys_cfg.run_budget_usd,
        max_cli_calls_per_run=sys_cfg.max_cli_calls_per_run,
        min_trials=sys_cfg.min_trials,
        max_consecutive_rollbacks=sys_cfg.max_consecutive_rollbacks,
        cooldown_cycles=sys_cfg.cooldown_cycles,
        slope_epsilon=sys_cfg.slope_epsilon,
        min_valid_rate_floor=sys_cfg.min_valid_rate_floor,
        eval_seeds=sys_cfg.eval_seeds,
        fixed_val_subset=sys_cfg.fixed_val_subset,
        eval_manifest_path=safe_manifest,
        eval_manifest_anchor_sha256=sys_cfg.eval_manifest_anchor_sha256,
        tracks=sys_cfg.tracks,
        benchmarks=benches.benchmarks,
        available_models=pricing.models,
        local_cli_agents=tuple(sorted(sys_cfg.local_cli_agents.keys())),
        outer_coordinator_frozen=sys_cfg.outer_coordinator_frozen,
        web_only_operations=sys_cfg.web_only_operations,
    )
    return make_api_response(request, payload)


@router.get(
    "/env/status",
    response_model=ApiResponse[RuntimeEnvStatusResponse],
    dependencies=[Depends(require_bearer_auth)],
)
def get_env_status(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> ApiResponse[RuntimeEnvStatusResponse]:
    """Return boolean-only credential and runtime environment status without secrets."""
    sys_cfg, _, _, env_vars = services.load_effective_configs()
    provider = (env_vars.get("RSI_PROVIDER") or "mock").strip() or "mock"
    local_agent = (env_vars.get("RSI_LOCAL_CLI_AGENT") or "agy").strip() or "agy"
    cli_availability = {
        name: (shutil.which(agent_spec.executable) is not None)
        for name, agent_spec in sorted(sys_cfg.local_cli_agents.items())
    }
    gpu_available = _probe_gpu_available()
    webui_bundled = bool(
        services.config.web_dist_dir is not None
        and (services.config.web_dist_dir / "index.html").is_file()
    )
    payload = RuntimeEnvStatusResponse(
        provider=provider,
        local_cli_agent=local_agent,
        openai_api_key_configured=bool(env_vars.get("OPENAI_API_KEY", "").strip()),
        anthropic_api_key_configured=bool(env_vars.get("ANTHROPIC_API_KEY", "").strip()),
        api_base_url_configured=bool(env_vars.get("RSI_API_BASE_URL", "").strip()),
        api_token_configured=bool(services.config.api_token),
        sandbox_mode=sys_cfg.sandbox_mode,
        runtime_profile=sys_cfg.runtime_profile,
        local_cli_agent_available=cli_availability,
        gpu_available=gpu_available,
        webui_bundled=webui_bundled,
    )
    return make_api_response(request, payload)


__all__ = ["router"]
