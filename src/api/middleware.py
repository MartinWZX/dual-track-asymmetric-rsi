"""M19 pure ASGI middleware for X-Request-ID, security headers, and 413 body cap."""

from __future__ import annotations

import datetime
import json
import re
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.contracts.schemas.api import ApiErrorDetail, ApiResponse

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")

_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"cache-control", b"no-store"),
)

_IMMUTABLE_ASSET_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"cache-control", b"public, max-age=31536000, immutable"),
)

_BODYLESS_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat()


def _extract_header(headers: list[tuple[bytes, bytes]], name_lower: bytes) -> str | None:
    for key, val in headers:
        if key.lower() == name_lower:
            return val.decode("latin-1").strip()
    return None


def _extract_all_headers(headers: list[tuple[bytes, bytes]], name_lower: bytes) -> list[str]:
    return [val.decode("latin-1").strip() for key, val in headers if key.lower() == name_lower]


def _normalize_request_id(raw: str | None) -> str:
    if raw is not None and _REQUEST_ID_RE.match(raw):
        return raw
    return uuid.uuid4().hex


def _upsert_headers(
    raw_headers: list[tuple[bytes, bytes]],
    additions: tuple[tuple[bytes, bytes], ...],
) -> list[tuple[bytes, bytes]]:
    replace_keys = {k.lower() for k, _ in additions}
    preserved = [(k, v) for k, v in raw_headers if k.lower() not in replace_keys]
    preserved.extend(additions)
    return preserved


async def _send_json_error(
    send: Send,
    *,
    status_code: int,
    request_id: str,
    code: str,
    message: str,
    details: dict[str, object] | None = None,
) -> None:
    envelope = ApiResponse[None](
        request_id=request_id,
        ok=False,
        data=None,
        error=ApiErrorDetail(code=code, message=message, details=details or {}),
        timestamp_utc=_utc_now_iso(),
    )
    body = json.dumps(envelope.model_dump(mode="json"), ensure_ascii=True).encode("utf-8")
    headers = _upsert_headers(
        [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        (
            *_SECURITY_HEADERS,
            (b"x-request-id", request_id.encode("ascii")),
        ),
    )
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


class ApiGuardMiddleware:
    """Pure ASGI middleware enforcing X-Request-ID, security headers, and max_body_bytes."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int = 1_048_576) -> None:
        self.app = app
        self._max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_headers = list(scope.get("headers", []))
        request_id = _normalize_request_id(_extract_header(raw_headers, b"x-request-id"))
        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["request_id"] = request_id

        content_length_vals = _extract_all_headers(raw_headers, b"content-length")
        if len(content_length_vals) > 1:
            await _send_json_error(
                send,
                status_code=400,
                request_id=request_id,
                code="BAD_REQUEST",
                message="Duplicate Content-Length headers are forbidden",
            )
            return
        content_length_raw = content_length_vals[0] if content_length_vals else None
        if content_length_raw is not None:
            try:
                declared_len = int(content_length_raw)
            except ValueError:
                await _send_json_error(
                    send,
                    status_code=400,
                    request_id=request_id,
                    code="BAD_REQUEST",
                    message="Invalid Content-Length header",
                )
                return
            if declared_len < 0:
                await _send_json_error(
                    send,
                    status_code=400,
                    request_id=request_id,
                    code="BAD_REQUEST",
                    message="Negative Content-Length header",
                )
                return
            if declared_len > self._max_body_bytes:
                await _send_json_error(
                    send,
                    status_code=413,
                    request_id=request_id,
                    code="PAYLOAD_TOO_LARGE",
                    message=f"Request body exceeds {self._max_body_bytes} byte limit",
                    details={"max_body_bytes": self._max_body_bytes},
                )
                return

        method = str(scope.get("method", "GET")).upper()
        has_transfer_encoding = _extract_header(raw_headers, b"transfer-encoding") is not None
        should_read_body = (
            method not in _BODYLESS_METHODS
            or content_length_raw is not None
            or has_transfer_encoding
        )

        effective_receive = receive
        if should_read_body:
            chunks: list[bytes] = []
            total_bytes = 0
            disconnected = False
            while True:
                message = await receive()
                msg_type = message.get("type")
                if msg_type == "http.disconnect":
                    disconnected = True
                    break
                if msg_type != "http.request":
                    continue
                chunk = message.get("body", b"")
                if isinstance(chunk, (bytes, bytearray)) and chunk:
                    total_bytes += len(chunk)
                    if total_bytes > self._max_body_bytes:
                        await _send_json_error(
                            send,
                            status_code=413,
                            request_id=request_id,
                            code="PAYLOAD_TOO_LARGE",
                            message=f"Request body exceeds {self._max_body_bytes} byte limit",
                            details={"max_body_bytes": self._max_body_bytes},
                        )
                        return
                    chunks.append(bytes(chunk))
                if not bool(message.get("more_body", False)):
                    break

            if disconnected:
                return

            buffered_body = b"".join(chunks)
            replayed = False

            async def replay_receive() -> Message:
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {
                        "type": "http.request",
                        "body": buffered_body,
                        "more_body": False,
                    }
                return await receive()

            effective_receive = replay_receive

        req_path = str(scope.get("path", ""))
        is_immutable_asset = req_path.startswith("/assets/") and method in {"GET", "HEAD"}

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = list(message.get("headers", []))
                status_code = int(message.get("status", 200))
                base_headers = (
                    _IMMUTABLE_ASSET_HEADERS
                    if (is_immutable_asset and status_code == 200)
                    else _SECURITY_HEADERS
                )
                updated = _upsert_headers(
                    existing,
                    (
                        *base_headers,
                        (b"x-request-id", request_id.encode("ascii")),
                    ),
                )
                message = {**message, "headers": updated}
            await send(message)

        await self.app(scope, effective_receive, send_with_headers)


__all__ = ["ApiGuardMiddleware"]
