"""M19 L4 composition-root dependency wiring and auth guards for FastAPI routers."""

from __future__ import annotations

import datetime
import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, TypeVar

from fastapi import Depends, HTTPException, Query, Request

from src.api.config import ApiConfig
from src.api.job_manager import ApiJobManager
from src.api.job_store import ApiJobStore
from src.api.security import StreamTicketManager, reject_query_token, verify_bearer_token
from src.contracts.schemas.api import ApiResponse
from src.contracts.schemas.common import TrackId
from src.contracts.schemas.config import (
    ExtrapolationBenchConfig,
    PricingConfig,
    SystemConfig,
    TrackScheduleConfig,
    apply_runtime_overrides,
    load_extrapolation_bench_config,
    load_pricing_config,
    load_system_config,
    load_track_schedule_config,
    resolve_runtime_env,
)
from src.orchestrator.island_ratchet import IslandRatchet
from src.outer.harness_registry import HarnessRegistry
from src.outer.meta_evolver import MetaEvolver
from src.runtime.ledger import SqliteLedger

T = TypeVar("T")


def utc_now_iso() -> str:
    """Return ISO-8601 UTC timestamp string."""
    return datetime.datetime.now(datetime.UTC).isoformat()


def resolve_request_id(request: Request) -> str:
    """Read request_id populated by ApiGuardMiddleware or generate a fallback UUID4 hex."""
    req_id = getattr(request.state, "request_id", None)
    if isinstance(req_id, str) and req_id:
        return req_id
    return uuid.uuid4().hex


def make_api_response(request: Request, data: T) -> ApiResponse[T]:
    """Wrap a typed payload in the canonical ApiResponse[T] envelope."""
    return ApiResponse[T](
        request_id=resolve_request_id(request),
        ok=True,
        data=data,
        error=None,
        timestamp_utc=utc_now_iso(),
    )


_RELEVANT_ENV_KEYS: tuple[str, ...] = (
    "RSI_PROVIDER",
    "RSI_LOCAL_CLI_AGENT",
    "RSI_LOCAL_CLI_BIN",
    "RSI_LOCAL_CLI_TIMEOUT_SEC",
    "RSI_SANDBOX_MODE",
    "RSI_RUNTIME_PROFILE",
    "RSI_API_BASE_URL",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
)


def _file_stat_sig(path: Path) -> tuple[bool, int, int]:
    try:
        st = path.stat()
        return (True, st.st_mtime_ns, st.st_size)
    except OSError:
        return (False, 0, 0)


@dataclass(slots=True)
class ApiServices:
    """Runtime container holding API config, job store/manager, and ticket pool."""

    config: ApiConfig
    job_store: ApiJobStore
    job_manager: ApiJobManager
    stream_tickets: StreamTicketManager
    heartbeat_interval_sec: float = 15.0
    max_concurrent_sse: int = 64
    _rate_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _rate_buckets: dict[str, deque[float]] = field(default_factory=dict, repr=False)
    _sse_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _active_sse: int = field(default=0, repr=False)
    _cfg_cache_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _cfg_cache_key: tuple[object, ...] | None = field(default=None, repr=False)
    _cfg_cache_val: (
        tuple[SystemConfig, ExtrapolationBenchConfig, PricingConfig, dict[str, str]] | None
    ) = field(default=None, repr=False)

    def check_rate_limit(
        self,
        bucket_key: str,
        *,
        max_requests: int,
        window_sec: float = 60.0,
    ) -> None:
        """Enforce bounded per-bucket sliding-window rate limit with HTTP 429."""
        now = time.monotonic()
        cutoff = now - window_sec
        with self._rate_lock:
            if len(self._rate_buckets) > 128:
                stale_keys = [
                    k
                    for k, q in self._rate_buckets.items()
                    if not q or q[-1] <= cutoff
                ]
                for stale_k in stale_keys:
                    del self._rate_buckets[stale_k]
            dq = self._rate_buckets.setdefault(bucket_key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_requests:
                raise HTTPException(
                    status_code=429,
                    detail={
                        "code": "RATE_LIMITED",
                        "message": f"Rate limit exceeded for {bucket_key}",
                    },
                )
            dq.append(now)

    def acquire_sse_slot(self) -> bool:
        with self._sse_lock:
            if self._active_sse >= self.max_concurrent_sse:
                return False
            self._active_sse += 1
            return True

    def release_sse_slot(self) -> None:
        with self._sse_lock:
            if self._active_sse > 0:
                self._active_sse -= 1

    def resolve_repo_path(self, configured: str | Path) -> Path:
        """Resolve a configured relative path against config.repo_root."""
        candidate = Path(configured)
        return candidate if candidate.is_absolute() else (self.config.repo_root / candidate)

    def load_env_vars(self) -> dict[str, str]:
        """Resolve runtime env following process env > .env > defaults."""
        return resolve_runtime_env(env_file=self.config.repo_root / ".env")

    def load_effective_configs(
        self,
    ) -> tuple[SystemConfig, ExtrapolationBenchConfig, PricingConfig, dict[str, str]]:
        """Load system, benchmark, and pricing configs with mtime-keyed cache."""
        root = self.config.repo_root
        sys_path = root / "configs" / "system.yaml"
        bench_path = root / "configs" / "extrapolation_bench.yaml"
        pricing_path = root / "configs" / "pricing.yaml"
        env_path = root / ".env"
        cache_key: tuple[object, ...] = (
            _file_stat_sig(sys_path),
            _file_stat_sig(bench_path),
            _file_stat_sig(pricing_path),
            _file_stat_sig(env_path),
            tuple((k, os.environ.get(k, "")) for k in _RELEVANT_ENV_KEYS),
        )
        with self._cfg_cache_lock:
            if self._cfg_cache_key == cache_key and self._cfg_cache_val is not None:
                c_sys, c_bench, c_pricing, c_env = self._cfg_cache_val
                return c_sys, c_bench, c_pricing, dict(c_env)

        env_vars = self.load_env_vars()
        raw_sys = load_system_config(sys_path)
        sys_cfg = apply_runtime_overrides(raw_sys, env_vars=env_vars)
        benches = load_extrapolation_bench_config(bench_path)
        pricing = load_pricing_config(pricing_path)
        with self._cfg_cache_lock:
            self._cfg_cache_key = cache_key
            self._cfg_cache_val = (sys_cfg, benches, pricing, dict(env_vars))
        return sys_cfg, benches, pricing, env_vars

    def load_track_schedule(self, schedule_path: str) -> TrackScheduleConfig:
        """Load TrackScheduleConfig dynamically from YAML."""
        return load_track_schedule_config(self.resolve_repo_path(schedule_path))

    def get_workspace_root(self, sys_cfg: SystemConfig | None = None) -> Path:
        """Return resolved workspace root directory."""
        if self.config.has_explicit_workspace_root or sys_cfg is None:
            return self.config.workspace_root
        return self.resolve_repo_path(sys_cfg.workspace_root).resolve()

    def get_ledger(self, sys_cfg: SystemConfig | None = None) -> SqliteLedger:
        """Open SqliteLedger backed by configured ledger_db_path."""
        if self.config.has_explicit_workspace_root:
            return SqliteLedger(self.config.workspace_root / "ledger.sqlite")
        if sys_cfg is None:
            raw_sys = load_system_config(self.config.repo_root / "configs" / "system.yaml")
            ledger_path = self.resolve_repo_path(raw_sys.ledger_db_path)
        else:
            ledger_path = self.resolve_repo_path(sys_cfg.ledger_db_path)
        return SqliteLedger(ledger_path)

    def get_knowledge_db_path(self, sys_cfg: SystemConfig | None = None) -> Path:
        """Return path to workspace knowledge.sqlite."""
        return self.get_workspace_root(sys_cfg) / "knowledge.sqlite"

    def build_meta_evolver(
        self,
        sys_cfg: SystemConfig,
        ledger: SqliteLedger,
    ) -> tuple[MetaEvolver, HarnessRegistry]:
        """Construct M2 HarnessRegistry, M10 IslandRatchet, and M3 MetaEvolver."""
        ws_root = self.get_workspace_root(sys_cfg)
        harness_dirs = {tid: spec.harness_dir for tid, spec in sys_cfg.tracks.items()}
        harness_registry = HarnessRegistry(
            ws_root,
            self.config.repo_root,
            harness_dirs=harness_dirs,
        )
        ratchet = IslandRatchet(ws_root, self.config.repo_root)
        evolver = MetaEvolver(sys_cfg, ledger, harness_registry, ratchet)
        return evolver, harness_registry

    def resolve_track_id(self, raw_track_id: str, sys_cfg: SystemConfig) -> TrackId:
        """Validate track_id against TrackId enum and system.yaml tracks registry."""
        try:
            tid = TrackId(raw_track_id)
        except ValueError as exc:
            raise KeyError(f"Unknown track {raw_track_id!r}") from exc
        if tid not in sys_cfg.tracks:
            raise KeyError(f"Track {raw_track_id!r} is not registered in system.yaml")
        return tid


_SERVICES_INIT_LOCK = threading.Lock()


def get_services(request: Request) -> ApiServices:
    """FastAPI dependency returning the lifespan-managed ApiServices container."""
    services = getattr(request.app.state, "services", None)
    if isinstance(services, ApiServices):
        return services
    with _SERVICES_INIT_LOCK:
        services = getattr(request.app.state, "services", None)
        if isinstance(services, ApiServices):
            return services
        factory = getattr(request.app.state, "services_factory", None)
        if callable(factory):
            created = factory()
            if isinstance(created, ApiServices):
                request.app.state.services = created
                return created
    raise RuntimeError("API services are not initialized")


def require_bearer_auth(
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
) -> None:
    """Enforce Bearer auth when api_token is configured; allow direct local access when empty."""
    reject_query_token(request)
    if not services.config.api_token:
        return
    verify_bearer_token(request.headers.get("authorization"), services.config.api_token)


def require_sse_auth(
    job_id: str,
    request: Request,
    services: Annotated[ApiServices, Depends(get_services)],
    ticket: Annotated[str | None, Query()] = None,
) -> None:
    """SSE auth: open when api_token is empty; else Bearer header or single-use stream ticket."""
    reject_query_token(request)
    if not services.config.api_token:
        return
    if ticket is not None:
        if services.stream_tickets.consume_ticket(ticket, job_id):
            return
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_STREAM_TICKET",
                "message": "Invalid or expired stream ticket",
            },
        )
    verify_bearer_token(request.headers.get("authorization"), services.config.api_token)


__all__ = [
    "ApiServices",
    "get_services",
    "make_api_response",
    "require_bearer_auth",
    "require_sse_auth",
    "resolve_request_id",
    "utc_now_iso",
]
