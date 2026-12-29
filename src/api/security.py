"""M19 API security, Bearer/ticket auth, path safety, and API payload sanitization."""

from __future__ import annotations

import hmac
import json
import math
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from fastapi import HTTPException, Request

from src.contracts.exceptions import ReadOnlyViolationError
from src.contracts.redactor import REDACTED_PLACEHOLDER, redact_mapping, redact_text

_SENSITIVE_QUERY_KEYS: frozenset[str] = frozenset({"token", "api_key", "apikey", "access_token"})
_UNIX_HOST_PREFIXES: tuple[str, ...] = tuple(
    f"/{name}/" for name in ("Users", "Volumes", "home", "root", "mnt")
)
_DELIMITERS: frozenset[str] = frozenset(" \t\r\n\"'`<>()[]{};,=")


@dataclass(frozen=True, slots=True)
class _TicketRecord:
    job_id: str
    expires_at: float


class StreamTicketManager:
    """Bounded single-use job-bound stream ticket pool (TTL=30s, max_pool_size<=1024)."""

    def __init__(
        self,
        *,
        ttl_sec: float = 30.0,
        max_pool_size: int = 1024,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if ttl_sec <= 0.0:
            raise ValueError("ttl_sec must be positive")
        if max_pool_size < 1:
            raise ValueError("max_pool_size must be >= 1")
        self._ttl_sec = ttl_sec
        self._max_pool_size = max_pool_size
        self._clock = clock if clock is not None else time.monotonic
        self._lock = threading.Lock()
        self._tickets: dict[str, _TicketRecord] = {}

    def _prune_expired_locked(self, now: float) -> None:
        expired = [tok for tok, rec in self._tickets.items() if rec.expires_at <= now]
        for tok in expired:
            del self._tickets[tok]

    def issue_ticket(self, job_id: str) -> str:
        """Issue a single-use ticket bound to job_id with bounded pool size."""
        now = self._clock()
        with self._lock:
            self._prune_expired_locked(now)
            while len(self._tickets) >= self._max_pool_size:
                oldest_key = next(iter(self._tickets))
                del self._tickets[oldest_key]
            token = secrets.token_urlsafe(32)
            self._tickets[token] = _TicketRecord(job_id=job_id, expires_at=now + self._ttl_sec)
            return token

    def consume_ticket(self, ticket: str, job_id: str) -> bool:
        """Verify and atomically consume a single-use ticket bound to job_id."""
        if not ticket:
            return False
        now = self._clock()
        with self._lock:
            self._prune_expired_locked(now)
            rec = self._tickets.get(ticket)
            if rec is None:
                return False
            if rec.job_id != job_id:
                return False
            del self._tickets[ticket]
            return rec.expires_at > now

    def pool_size(self) -> int:
        """Return count of active non-expired tickets currently in the pool."""
        now = self._clock()
        with self._lock:
            self._prune_expired_locked(now)
            return len(self._tickets)


def verify_bearer_token(authorization: str | None, expected_token: str) -> None:
    """Validate Authorization: Bearer <token> using constant-time hmac.compare_digest."""
    if not expected_token:
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHORIZED", "message": "API token is not configured"},
        )
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHORIZED", "message": "Missing Authorization Bearer header"},
        )
    scheme, sep, provided = authorization.partition(" ")
    if not sep or scheme.lower() != "bearer" or not provided:
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHORIZED", "message": "Invalid Authorization header format"},
        )
    if not hmac.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8")):
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHORIZED", "message": "Invalid Bearer token"},
        )


def reject_query_token(request: Request) -> None:
    """Reject ?token= or ?api_key= query-string authentication attempts with HTTP 401."""
    for key in request.query_params:
        if key.lower() in _SENSITIVE_QUERY_KEYS:
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "UNAUTHORIZED",
                    "message": "Query-string credential parameters are forbidden",
                },
            )


def _is_windows_drive_path(token: str) -> bool:
    return len(token) >= 3 and token[0].isalpha() and token[1] == ":" and token[2] in {"\\", "/"}


def _scrub_external_host_paths(text: str) -> str:
    """Replace non-repo host absolute paths with <REDACTED_PATH> preserving delimiters."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] in _DELIMITERS:
            out.append(text[i])
            i += 1
            continue
        j = i
        while j < n and text[j] not in _DELIMITERS:
            j += 1
        token = text[i:j]
        is_unix_host = any(token.startswith(pref) for pref in _UNIX_HOST_PREFIXES)
        if is_unix_host or _is_windows_drive_path(token) or token.startswith("\\\\"):
            out.append("<REDACTED_PATH>")
        elif ":" in token:
            prefix, sep, rest = token.partition(":")
            rest_unix = rest.lstrip("/") if rest.startswith("//") else rest
            rest_pref = f"/{rest_unix}" if rest.startswith("//") and rest_unix else rest
            if (
                _is_windows_drive_path(rest)
                or rest.startswith("\\\\")
                or any(rest_pref.startswith(pref) for pref in _UNIX_HOST_PREFIXES)
            ):
                out.append(f"{prefix}{sep}<REDACTED_PATH>")
            else:
                out.append(token)
        else:
            out.append(token)
        i = j
    return "".join(out)


def sanitize_text_for_api(text: str, *, repo_root: Path | None = None) -> str:
    """Sanitize repository paths, external host paths, credentials, and PII for API responses."""
    out = text
    if repo_root is not None:
        candidates = sorted(
            {
                str(repo_root.resolve()),
                repo_root.resolve().as_posix(),
                str(repo_root),
                repo_root.as_posix(),
            },
            key=len,
            reverse=True,
        )
        for root_str in candidates:
            if root_str:
                out = out.replace(root_str, "<REPO_ROOT>")
    out = _scrub_external_host_paths(out)
    return redact_text(out)


def sanitize_mapping_for_api(
    mapping: Mapping[str, object],
    *,
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Recursively sanitize a mapping for safe API JSON responses."""
    redacted = redact_mapping(mapping)
    return {
        k: sanitize_for_api(v, repo_root=repo_root)
        for k, v in redacted.items()
    }


def sanitize_for_api(value: object, *, repo_root: Path | None = None) -> object:
    """Recursively sanitize arbitrary API response/error payloads."""
    if isinstance(value, str):
        if value == REDACTED_PLACEHOLDER:
            return value
        return sanitize_text_for_api(value, repo_root=repo_root)
    if isinstance(value, BaseException):
        return sanitize_text_for_api(str(value), repo_root=repo_root)
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, Mapping):
        return sanitize_mapping_for_api(value, repo_root=repo_root)
    if isinstance(value, list):
        return [sanitize_for_api(item, repo_root=repo_root) for item in value]
    if isinstance(value, tuple):
        return [sanitize_for_api(item, repo_root=repo_root) for item in value]
    return sanitize_text_for_api(str(value), repo_root=repo_root)


def resolve_safe_subpath(
    base_dir: Path,
    user_path: str | Path,
    *,
    must_exist: bool = False,
) -> Path:
    """Resolve user_path strictly inside base_dir, blocking traversal, symlinks, and truth files."""
    raw_str = str(user_path)
    if "\x00" in raw_str or "\\" in raw_str:
        raise ReadOnlyViolationError(f"Unsafe path rejected: {raw_str!r}")

    rel_candidate = Path(raw_str)
    if rel_candidate.is_absolute():
        base_resolved = base_dir.resolve()
        try:
            rel_candidate = rel_candidate.relative_to(base_dir)
        except ValueError:
            try:
                rel_candidate = rel_candidate.resolve().relative_to(base_resolved)
            except ValueError as exc:
                raise ReadOnlyViolationError(
                    f"Path {raw_str!r} escapes allowed root {base_dir.name}"
                ) from exc

    posix = PurePosixPath(rel_candidate.as_posix())
    if ".." in posix.parts or "eval_readonly" in posix.parts:
        raise ReadOnlyViolationError(f"Forbidden path segment in {raw_str!r}")
    if posix.name.lower().endswith("_truth.jsonl"):
        raise ReadOnlyViolationError(f"Ground-truth dataset access forbidden: {raw_str!r}")

    if base_dir.is_symlink():
        raise ReadOnlyViolationError(f"Symlink base directory forbidden: {base_dir.name}")
    base_resolved = base_dir.resolve()

    cursor = base_dir
    for part in rel_candidate.parts:
        if part in {"", "."}:
            continue
        cursor = cursor / part
        if cursor.is_symlink():
            raise ReadOnlyViolationError(f"Symlink component forbidden: {raw_str!r}")

    resolved_target = cursor.resolve()
    if not resolved_target.is_relative_to(base_resolved):
        raise ReadOnlyViolationError(f"Resolved path escapes allowed root: {raw_str!r}")
    if "eval_readonly" in resolved_target.parts or resolved_target.name.lower().endswith(
        "_truth.jsonl"
    ):
        raise ReadOnlyViolationError(f"Protected read-only target forbidden: {raw_str!r}")

    if must_exist and not resolved_target.exists():
        raise FileNotFoundError(f"Path not found under {base_dir.name}: {posix.as_posix()}")
    return resolved_target


EXTERNAL_REPO_REGISTRY_LOCK = threading.Lock()


def atomic_write_json(target_path: Path, payload: object) -> None:
    """Write UTF-8 LF JSON atomically via temp file + os.replace in the same directory."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def validate_live_execution_gate(
    *,
    mock: bool,
    confirm_live: bool,
    run_budget_usd: float,
    require_budget: bool = True,
) -> None:
    """Enforce fail-closed live confirmation gate (HTTP 400 when unconfirmed or zero budget)."""
    if mock:
        return
    if not confirm_live or (require_budget and run_budget_usd <= 0.0):
        message = (
            "Non-mock live execution requires confirm_live=True and run_budget_usd > 0.0"
            if require_budget
            else "Non-mock live execution requires confirm_live=True"
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "LIVE_CONFIRMATION_REQUIRED",
                "message": message,
            },
        )


__all__ = [
    "EXTERNAL_REPO_REGISTRY_LOCK",
    "StreamTicketManager",
    "atomic_write_json",
    "reject_query_token",
    "resolve_safe_subpath",
    "sanitize_for_api",
    "sanitize_mapping_for_api",
    "sanitize_text_for_api",
    "validate_live_execution_gate",
    "verify_bearer_token",
]
