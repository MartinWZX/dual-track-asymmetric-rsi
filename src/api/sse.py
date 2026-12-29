"""M20 resumable Server-Sent Events (SSE) streamer with Last-Event-ID and heartbeat."""

from __future__ import annotations

import asyncio
import datetime
import json
import time
from collections.abc import AsyncIterator, Mapping

from src.api.job_store import ApiJobStore

_TERMINAL_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})


def format_sse_frame(
    *,
    event_id: int | None,
    event_type: str,
    data: Mapping[str, object],
) -> str:
    """Format a single SSE frame with LF line endings."""
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append(f"data: {json.dumps(dict(data), sort_keys=True, ensure_ascii=True)}")
    return "\n".join(lines) + "\n\n"


def parse_resume_seq(*, last_event_id: str | None, after_seq: int | None) -> int:
    """Parse SSE cursor from Last-Event-ID header and/or ?after_seq= query param."""
    cursor = 0
    if after_seq is not None:
        if after_seq < 0:
            raise ValueError("after_seq must be >= 0")
        cursor = max(cursor, after_seq)
    if last_event_id is not None and last_event_id.strip():
        try:
            parsed = int(last_event_id.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid Last-Event-ID header: {last_event_id!r}") from exc
        if parsed < 0:
            raise ValueError("Last-Event-ID must be >= 0")
        cursor = max(cursor, parsed)
    return cursor


async def stream_job_events(
    *,
    job_store: ApiJobStore,
    job_id: str,
    after_seq: int = 0,
    heartbeat_interval_sec: float = 15.0,
    poll_interval_sec: float = 0.05,
    max_poll_interval_sec: float = 0.25,
) -> AsyncIterator[str]:
    """Stream persisted job events from after_seq with single-connection polling & heartbeat."""
    cursor = max(0, after_seq)
    last_emit = time.monotonic()
    current_poll = max(0.01, poll_interval_sec)
    upper_poll = max(current_poll, max_poll_interval_sec)

    while True:
        job, events = await asyncio.to_thread(
            job_store.get_job_and_events, job_id, after_seq=cursor
        )
        for ev in events:
            yield format_sse_frame(
                event_id=ev.event_id,
                event_type=ev.event_type,
                data=ev.model_dump(mode="json"),
            )
            cursor = ev.event_id
            last_emit = time.monotonic()
            current_poll = max(0.01, poll_interval_sec)
            if ev.event_type in _TERMINAL_STATUSES:
                return

        if job is None:
            return
        if job.status in _TERMINAL_STATUSES:
            while True:
                trailing = await asyncio.to_thread(
                    job_store.list_events, job_id, after_seq=cursor
                )
                if not trailing:
                    break
                for ev in trailing:
                    yield format_sse_frame(
                        event_id=ev.event_id,
                        event_type=ev.event_type,
                        data=ev.model_dump(mode="json"),
                    )
                    cursor = ev.event_id
            return

        now = time.monotonic()
        if now - last_emit >= heartbeat_interval_sec:
            yield format_sse_frame(
                event_id=None,
                event_type="heartbeat",
                data={
                    "job_id": job_id,
                    "event_type": "heartbeat",
                    "timestamp_utc": datetime.datetime.now(datetime.UTC).isoformat(),
                },
            )
            last_emit = now

        await asyncio.sleep(current_poll)
        if not events:
            current_poll = min(upper_poll, current_poll * 1.5)


__all__ = ["format_sse_frame", "parse_resume_seq", "stream_job_events"]
