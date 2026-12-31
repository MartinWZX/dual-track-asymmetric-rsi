"""M19 FastAPI control-plane runtime settings and CORS/token validation."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from src.contracts.schemas.config import load_system_config, resolve_runtime_env

_UNSET_PATH = Path("__unset__")
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})


def _parse_bool(raw: str | None, *, default: bool = False) -> bool:
    if raw is None:
        return default
    norm = raw.strip().lower()
    if norm in {"1", "true", "yes", "on"}:
        return True
    if norm in {"0", "false", "no", "off", ""}:
        return False
    raise ValueError(f"Invalid boolean setting value: {raw!r}")


def _parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _resolve_default_workspace(repo_root: Path) -> Path:
    cfg_path = repo_root / "configs" / "system.yaml"
    if cfg_path.is_file():
        sys_cfg = load_system_config(cfg_path)
        ws = Path(sys_cfg.workspace_root)
        return ws if ws.is_absolute() else (repo_root / ws)
    return repo_root / "workspace"


class ApiConfig(BaseModel):
    """Immutable control-plane configuration (R-API-2, R-API-3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    repo_root: Path
    host: str = Field(default="localhost", min_length=1)
    port: int = Field(default=8000, ge=1, le=65535)
    api_token: str = ""
    enable_docs: bool = False
    cors_origins: tuple[str, ...] = ()
    cors_allow_credentials: bool = False
    max_body_bytes: int = Field(default=1_048_576, ge=1024)
    workspace_root: Path = Field(default_factory=lambda: _UNSET_PATH)
    jobs_db_path: Path = Field(default_factory=lambda: _UNSET_PATH)
    web_dist_dir: Path | None = None
    _workspace_root_explicit: bool = PrivateAttr(default=False)

    @property
    def has_explicit_workspace_root(self) -> bool:
        """Return True when workspace_root was explicitly provided by caller."""
        return self._workspace_root_explicit

    @field_validator("host")
    @classmethod
    def _validate_host(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or "://" in stripped or "/" in stripped:
            raise ValueError(f"Invalid bind host {value!r}; expected bare hostname or IP")
        return stripped

    @field_validator("api_token")
    @classmethod
    def _validate_api_token(cls, value: str) -> str:
        if value and not value.strip():
            raise ValueError("RSI_API_TOKEN must not be whitespace-only")
        return value.strip()

    @field_validator("cors_origins")
    @classmethod
    def _validate_cors_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        cleaned: list[str] = []
        for raw_origin in origins:
            origin = raw_origin.strip()
            if not origin:
                continue
            if origin == "*":
                raise ValueError("Wildcard '*' is forbidden in RSI_API_CORS_ORIGINS")
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or origin.endswith("/")
            ):
                raise ValueError(
                    f"Invalid CORS origin {origin!r}; expected bare http(s)://host[:port]"
                )
            cleaned.append(origin)
        return tuple(cleaned)

    @model_validator(mode="after")
    def _finalize_paths_and_cors(self) -> ApiConfig:
        if self.host.lower() not in _LOOPBACK_HOSTS and not self.api_token:
            raise ValueError(
                f"Binding non-loopback host {self.host!r} requires a non-empty RSI_API_TOKEN"
            )
        resolved_repo = self.repo_root.resolve()
        object.__setattr__(self, "repo_root", resolved_repo)

        explicit_ws = self.workspace_root != _UNSET_PATH
        self._workspace_root_explicit = explicit_ws
        ws = (
            _resolve_default_workspace(resolved_repo)
            if not explicit_ws
            else (
                self.workspace_root
                if self.workspace_root.is_absolute()
                else resolved_repo / self.workspace_root
            )
        )
        object.__setattr__(self, "workspace_root", ws.resolve())

        db_path = (
            self.workspace_root / "_api_state" / "api_jobs.sqlite"
            if self.jobs_db_path == _UNSET_PATH
            else (
                self.jobs_db_path
                if self.jobs_db_path.is_absolute()
                else resolved_repo / self.jobs_db_path
            )
        )
        object.__setattr__(self, "jobs_db_path", db_path.resolve())
        if self.web_dist_dir is not None:
            resolved_ui = (
                self.web_dist_dir
                if self.web_dist_dir.is_absolute()
                else resolved_repo / self.web_dist_dir
            )
            object.__setattr__(self, "web_dist_dir", resolved_ui.resolve())
        return self

    @classmethod
    def from_env(
        cls,
        repo_root: Path | None = None,
        *,
        environ: Mapping[str, str] | None = None,
        host: str | None = None,
        port: int | None = None,
        web_dist_dir: Path | None = None,
        require_token: bool = False,
    ) -> ApiConfig:
        """Build ApiConfig following CLI > os.environ > .env > defaults precedence."""
        root = (repo_root if repo_root is not None else Path.cwd()).resolve()
        env_file = None if environ is not None else (root / ".env")
        env_vars = resolve_runtime_env(
            env_file=env_file,
            environ=environ,
            cli_overrides={
                "RSI_API_HOST": host,
                "RSI_API_PORT": str(port) if port is not None else None,
            },
        )
        raw_token = env_vars.get("RSI_API_TOKEN", "")
        if raw_token and not raw_token.strip():
            raise ValueError("RSI_API_TOKEN must not be whitespace-only")
        token = raw_token.strip()
        if require_token and not token:
            raise ValueError("RSI_API_TOKEN is required when require_token=True (fail-closed)")

        raw_port = env_vars.get("RSI_API_PORT", "").strip() or "8000"
        raw_max_body = env_vars.get("RSI_API_MAX_BODY_BYTES", "").strip() or "1048576"
        cors_origins = _parse_cors_origins(env_vars.get("RSI_API_CORS_ORIGINS"))
        raw_web_dist = env_vars.get("RSI_WEB_DIST_DIR", "").strip()
        resolved_web_dist = (
            web_dist_dir
            if web_dist_dir is not None
            else (Path(raw_web_dist) if raw_web_dist else None)
        )
        raw_host = env_vars.get("RSI_API_HOST", "").strip() or "localhost"
        return cls(
            repo_root=root,
            host=raw_host,
            port=int(raw_port),
            api_token=token,
            enable_docs=_parse_bool(env_vars.get("RSI_API_ENABLE_DOCS"), default=False),
            cors_origins=cors_origins,
            cors_allow_credentials=_parse_bool(
                env_vars.get("RSI_API_CORS_ALLOW_CREDENTIALS"), default=False
            ),
            max_body_bytes=int(raw_max_body),
            web_dist_dir=resolved_web_dist,
        )


__all__ = ["ApiConfig"]
