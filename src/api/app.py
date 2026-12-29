"""M19 FastAPI application factory, lifespan, 4-layer exception handlers, and OpenAPI."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.api.config import ApiConfig
from src.api.dependencies import ApiServices, resolve_request_id, utc_now_iso
from src.api.job_manager import ApiJobManager
from src.api.job_store import ApiJobStore, JobConflictError
from src.api.middleware import ApiGuardMiddleware
from src.api.routers import (
    external_repos_router,
    jobs_router,
    knowledge_router,
    ledger_router,
    meta_router,
    system_router,
    tracks_router,
)
from src.api.security import StreamTicketManager, sanitize_for_api, sanitize_text_for_api
from src.contracts.exceptions import (
    BudgetExceededError,
    CloudEgressPrivacyError,
    IntegrityViolationError,
    MetaCooldownActiveError,
    MetaStateTransitionError,
    PatchValidationError,
    PricingNotFoundError,
    ReadOnlyViolationError,
    RsiBaseError,
    SandboxExecutionError,
    TemporalLeakageError,
)
from src.contracts.schemas.api import ApiErrorDetail, ApiResponse

_HTTP_STATUS_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    402: "BUDGET_EXCEEDED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    502: "BAD_GATEWAY",
}

_STATIC_ASSET_SUFFIXES: frozenset[str] = frozenset(
    {
        ".js",
        ".mjs",
        ".css",
        ".map",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".webp",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".json",
        ".txt",
        ".xml",
        ".wasm",
    }
)

_logger = logging.getLogger(__name__)


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, object] | None = None,
    repo_root: Path | None = None,
) -> JSONResponse:
    safe_msg = sanitize_text_for_api(message or code, repo_root=repo_root)
    raw_details = sanitize_for_api(details or {}, repo_root=repo_root)
    safe_details = raw_details if isinstance(raw_details, dict) else {}
    envelope = ApiResponse[None](
        request_id=resolve_request_id(request),
        ok=False,
        data=None,
        error=ApiErrorDetail(code=code, message=safe_msg, details=safe_details),
        timestamp_utc=utc_now_iso(),
    )
    return JSONResponse(status_code=status_code, content=envelope.model_dump(mode="json"))


def _map_domain_exception(exc: Exception) -> tuple[int, str, dict[str, object]]:
    if isinstance(exc, JobConflictError):
        return (
            409,
            "JOB_CONFLICT",
            {"active_job_id": exc.active_job_id, "lock_key": exc.lock_key},
        )
    if isinstance(exc, BudgetExceededError):
        return 402, "BUDGET_EXCEEDED", {}
    if isinstance(exc, ReadOnlyViolationError):
        return 403, "READ_ONLY_VIOLATION", {}
    if isinstance(exc, IntegrityViolationError):
        return 403, "INTEGRITY_VIOLATION", {}
    if isinstance(exc, CloudEgressPrivacyError):
        return 403, "CLOUD_EGRESS_PRIVACY", {}
    if isinstance(exc, (KeyError, FileNotFoundError)):
        return 404, "NOT_FOUND", {}
    if isinstance(exc, MetaStateTransitionError):
        return 409, "META_STATE_TRANSITION", {}
    if isinstance(exc, MetaCooldownActiveError):
        return 409, "META_COOLDOWN_ACTIVE", {}
    if isinstance(exc, SandboxExecutionError):
        return 502, "SANDBOX_EXECUTION_ERROR", {}
    if isinstance(exc, PatchValidationError):
        return 400, "PATCH_VALIDATION_ERROR", {}
    if isinstance(exc, TemporalLeakageError):
        return 400, "TEMPORAL_LEAKAGE", {}
    if isinstance(exc, PricingNotFoundError):
        return 400, "PRICING_NOT_FOUND", {}
    if isinstance(exc, ValueError):
        return 400, "BAD_REQUEST", {}
    return 400, "RSI_ERROR", {}


def create_app(
    config: ApiConfig | None = None,
    *,
    repo_root: Path | None = None,
    heartbeat_interval_sec: float = 15.0,
) -> FastAPI:
    """Create the FastAPI control-plane application with M19-M22 wiring."""
    resolved_cfg = (
        config if config is not None else ApiConfig.from_env(repo_root=repo_root)
    )

    def _build_services(*, reconcile: bool) -> ApiServices:
        job_store = ApiJobStore(resolved_cfg.jobs_db_path)
        if reconcile:
            job_store.reconcile_interrupted_jobs()
        job_manager = ApiJobManager(
            repo_root=resolved_cfg.repo_root,
            job_store=job_store,
        )
        return ApiServices(
            config=resolved_cfg,
            job_store=job_store,
            job_manager=job_manager,
            stream_tickets=StreamTicketManager(ttl_sec=30.0, max_pool_size=1024),
            heartbeat_interval_sec=heartbeat_interval_sec,
        )

    @asynccontextmanager
    async def _lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        existing = getattr(app_instance.state, "services", None)
        if isinstance(existing, ApiServices):
            existing.job_store.reconcile_interrupted_jobs()
            services = existing
        else:
            services = _build_services(reconcile=True)
            app_instance.state.services = services
        try:
            yield
        finally:
            await asyncio.to_thread(services.job_manager.shutdown)

    app = FastAPI(
        title="Dual-Track Asymmetric RSI Control Plane",
        version="0.1.0",
        description="FastAPI control plane (M19-M22) for Dual-Track Asymmetric L4 RSI.",
        docs_url="/docs" if resolved_cfg.enable_docs else None,
        redoc_url="/redoc" if resolved_cfg.enable_docs else None,
        openapi_url="/openapi.json" if resolved_cfg.enable_docs else None,
        lifespan=_lifespan,
    )

    # Layer 1: Starlette/FastAPI HTTPException
    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail and "message" in detail:
            code = str(detail["code"])
            message = str(detail["message"])
            extra_details = detail.get("details")
            details: dict[str, object] = (
                {str(k): v for k, v in extra_details.items()}
                if isinstance(extra_details, dict)
                else {}
            )
        else:
            code = _HTTP_STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
            message = str(detail) if detail is not None else code
            details = {}
        return _error_response(
            request,
            status_code=exc.status_code,
            code=code,
            message=message,
            details=details,
            repo_root=resolved_cfg.repo_root,
        )

    # Layer 2: Pydantic / FastAPI ValidationError -> 422
    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def _validation_exception_handler(
        request: Request,
        exc: RequestValidationError | ValidationError,
    ) -> JSONResponse:
        err_list = sanitize_for_api(exc.errors(), repo_root=resolved_cfg.repo_root)
        return _error_response(
            request,
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request validation failed",
            details={"errors": err_list},
            repo_root=resolved_cfg.repo_root,
        )

    # Layer 3: Domain, Conflict, NotFound & Value errors
    @app.exception_handler(RsiBaseError)
    @app.exception_handler(JobConflictError)
    @app.exception_handler(KeyError)
    @app.exception_handler(FileNotFoundError)
    @app.exception_handler(ValueError)
    async def _domain_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        status_code, code, details = _map_domain_exception(exc)
        return _error_response(
            request,
            status_code=status_code,
            code=code,
            message=str(exc),
            details=details,
            repo_root=resolved_cfg.repo_root,
        )

    # Layer 4: Catch-all unhandled exception -> logged + generic redacted 500
    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        req_id = resolve_request_id(request)
        _logger.exception("Unhandled API exception request_id=%s", req_id)
        return _error_response(
            request,
            status_code=500,
            code="INTERNAL_ERROR",
            message="Internal server error",
            details={},
            repo_root=resolved_cfg.repo_root,
        )

    # Register ApiGuardMiddleware BEFORE CORSMiddleware so CORSMiddleware sits outermost
    # and attaches CORS headers even on 400/413 guard responses.
    app.add_middleware(ApiGuardMiddleware, max_body_bytes=resolved_cfg.max_body_bytes)

    if resolved_cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved_cfg.cors_origins),
            allow_credentials=resolved_cfg.cors_allow_credentials,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Last-Event-ID"],
            expose_headers=["X-Request-ID"],
        )

    app.include_router(system_router)
    app.include_router(knowledge_router)
    app.include_router(tracks_router)
    app.include_router(ledger_router)
    app.include_router(meta_router)
    app.include_router(jobs_router)
    app.include_router(external_repos_router)
    app.state.services_factory = lambda: _build_services(reconcile=False)

    if (
        resolved_cfg.web_dist_dir is not None
        and (resolved_cfg.web_dist_dir / "index.html").is_file()
    ):
        dist_root = resolved_cfg.web_dist_dir.resolve()
        index_file = dist_root / "index.html"
        assets_dir = dist_root / "assets"
        if assets_dir.is_dir():
            app.mount(
                "/assets",
                StaticFiles(directory=str(assets_dir)),
                name="webui-assets",
            )

        @app.api_route(
            "/api/{full_path:path}",
            methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            include_in_schema=False,
        )
        def _api_not_found(full_path: str) -> JSONResponse:
            raise HTTPException(
                status_code=404,
                detail={"code": "NOT_FOUND", "message": f"Route /api/{full_path} not found"},
            )

        @app.get("/", include_in_schema=False)
        def _serve_webui_root() -> FileResponse:
            return FileResponse(index_file)

        @app.get("/{full_path:path}", include_in_schema=False)
        def _serve_webui_spa(full_path: str) -> FileResponse:
            if "\x00" in full_path or "\\" in full_path:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "BAD_REQUEST", "message": "Malformed path"},
                )
            parts = Path(full_path).parts if full_path else ()
            if ".." in parts:
                raise HTTPException(
                    status_code=404,
                    detail={"code": "NOT_FOUND", "message": "Route not found"},
                )
            if (
                full_path == "api"
                or full_path.startswith(("api/", "docs/", "redoc/"))
                or full_path in {"docs", "redoc", "openapi.json"}
            ):
                raise HTTPException(
                    status_code=404,
                    detail={"code": "NOT_FOUND", "message": f"Route /{full_path} not found"},
                )
            if full_path:
                raw_candidate = dist_root / full_path
                if not raw_candidate.is_symlink():
                    resolved_candidate = raw_candidate.resolve()
                    if (
                        resolved_candidate.is_relative_to(dist_root)
                        and resolved_candidate.is_file()
                    ):
                        return FileResponse(resolved_candidate)
                if Path(full_path).suffix.lower() in _STATIC_ASSET_SUFFIXES:
                    raise HTTPException(
                        status_code=404,
                        detail={"code": "NOT_FOUND", "message": f"Asset /{full_path} not found"},
                    )
            return FileResponse(index_file)

    def _custom_openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        schema["servers"] = [{"url": "/"}]
        app.openapi_schema = schema
        return schema

    app.openapi = _custom_openapi  # type: ignore[method-assign]
    return app


__all__ = ["create_app"]
