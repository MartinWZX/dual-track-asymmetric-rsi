import { RsiApiClientError, resolveApiBaseUrl, type RsiApiClient } from "./client";

export const SSE_RING_BUFFER_CAP = 5000;
const LAST_SEQ_STORAGE_PREFIX = "rsi_sse_last_seq_";

export type SseTransportMode = "bearer" | "stream_ticket";

export interface ParsedSseFrame {
  id: string | null;
  seq: number | null;
  event: string;
  data: string;
}

export interface JobStreamEntry {
  key: string;
  seq: number | null;
  eventType: string;
  jobId: string;
  createdUtc: string;
  payload: Record<string, unknown>;
  rawData: string;
}

export function isTerminalSseEvent(eventType: string): boolean {
  const normalized = eventType.toLowerCase();
  return (
    normalized === "succeeded" ||
    normalized === "failed" ||
    normalized === "cancelled" ||
    normalized === "done" ||
    normalized === "error" ||
    normalized === "canceled"
  );
}

export function getStoredLastSeq(jobId: string): number {
  if (typeof window === "undefined" || !jobId) {
    return 0;
  }
  try {
    const raw = window.sessionStorage.getItem(`${LAST_SEQ_STORAGE_PREFIX}${jobId}`);
    if (!raw) {
      return 0;
    }
    const parsed = Number.parseInt(raw, 10);
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
  } catch {
    return 0;
  }
}

export function setStoredLastSeq(jobId: string, seq: number): void {
  if (typeof window === "undefined" || !jobId || !Number.isFinite(seq) || seq < 0) {
    return;
  }
  try {
    window.sessionStorage.setItem(`${LAST_SEQ_STORAGE_PREFIX}${jobId}`, String(Math.floor(seq)));
  } catch {
    // sessionStorage may be unavailable in restricted contexts
  }
}

export function appendToRingBuffer(
  existing: JobStreamEntry[],
  incoming: JobStreamEntry,
  cap = SSE_RING_BUFFER_CAP
): JobStreamEntry[] {
  if (cap <= 0) {
    return [];
  }
  const next = [...existing, incoming];
  if (next.length <= cap) {
    return next;
  }
  return next.slice(next.length - cap);
}

export function parseSseFrameBlock(block: string): ParsedSseFrame | null {
  const lines = block.split(/\r\n|\n|\r/);
  let id: string | null = null;
  let event = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    const colonIdx = line.indexOf(":");
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }
    if (field === "id") {
      id = value;
    } else if (field === "event") {
      event = value || "message";
    } else if (field === "data") {
      dataLines.push(value);
    }
  }

  if (id === null && dataLines.length === 0 && event === "message") {
    return null;
  }

  const parsedSeq = id !== null && /^\d+$/.test(id) ? Number.parseInt(id, 10) : null;
  return {
    id,
    seq: parsedSeq,
    event,
    data: dataLines.join("\n"),
  };
}

export class IncrementalSseParser {
  private buffer = "";

  public feed(chunk: string): ParsedSseFrame[] {
    if (!chunk) {
      return [];
    }
    this.buffer += chunk;
    const frames: ParsedSseFrame[] = [];

    while (true) {
      const idxLf = this.buffer.indexOf("\n\n");
      const idxCrLf = this.buffer.indexOf("\r\n\r\n");

      let splitIdx = -1;
      let delimLen = 0;

      if (idxLf !== -1 && (idxCrLf === -1 || idxLf < idxCrLf)) {
        splitIdx = idxLf;
        delimLen = 2;
      } else if (idxCrLf !== -1) {
        splitIdx = idxCrLf;
        delimLen = 4;
      }

      if (splitIdx === -1) {
        break;
      }

      const rawBlock = this.buffer.slice(0, splitIdx);
      this.buffer = this.buffer.slice(splitIdx + delimLen);
      const parsed = parseSseFrameBlock(rawBlock);
      if (parsed) {
        frames.push(parsed);
      }
    }

    return frames;
  }

  public flush(): ParsedSseFrame[] {
    const trimmed = this.buffer.trim();
    this.buffer = "";
    if (!trimmed) {
      return [];
    }
    const parsed = parseSseFrameBlock(trimmed);
    return parsed ? [parsed] : [];
  }
}

export function frameToJobEntry(jobId: string, frame: ParsedSseFrame, fallbackIndex: number): JobStreamEntry {
  let payload: Record<string, unknown> = {};
  let createdUtc = new Date().toISOString();
  let seq = frame.seq;
  let eventType = frame.event;

  if (frame.data) {
    try {
      const parsed = JSON.parse(frame.data) as Record<string, unknown>;
      if (typeof parsed === "object" && parsed !== null) {
        if (typeof parsed.event_id === "number" && Number.isFinite(parsed.event_id)) {
          seq = parsed.event_id;
        }
        if (typeof parsed.event_type === "string" && parsed.event_type) {
          eventType = parsed.event_type;
        }
        if (typeof parsed.created_utc === "string" && parsed.created_utc) {
          createdUtc = parsed.created_utc;
        } else if (typeof parsed.timestamp_utc === "string" && parsed.timestamp_utc) {
          createdUtc = parsed.timestamp_utc;
        }
        if (typeof parsed.payload === "object" && parsed.payload !== null) {
          payload = parsed.payload as Record<string, unknown>;
        } else {
          payload = parsed;
        }
      }
    } catch {
      payload = { message: frame.data };
    }
  }

  const key = seq !== null ? `${jobId}:seq:${seq}` : `${jobId}:hb:${fallbackIndex}:${createdUtc}`;
  return {
    key,
    seq,
    eventType,
    jobId,
    createdUtc,
    payload,
    rawData: frame.data,
  };
}

export interface StreamJobOptions {
  jobId: string;
  token: string | null;
  mode: SseTransportMode;
  apiClient?: RsiApiClient;
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  signal: AbortSignal;
  initialAfterSeq?: number;
  onEntry: (entry: JobStreamEntry) => void;
  onSeqUpdate?: (seq: number) => void;
  onStatusChange?: (status: "connecting" | "streaming" | "closed" | "error") => void;
  onTerminal?: (eventType: string) => void;
  onError?: (err: Error) => void;
}

export async function connectJobSseStream(options: StreamJobOptions): Promise<void> {
  const {
    jobId,
    token,
    mode,
    apiClient,
    signal,
    onEntry,
    onSeqUpdate,
    onStatusChange,
    onTerminal,
    onError,
  } = options;
  const fetchFn = options.fetchImpl ?? fetch;
  const baseUrl = options.baseUrl ?? resolveApiBaseUrl();
  const afterSeq = options.initialAfterSeq ?? getStoredLastSeq(jobId);

  onStatusChange?.("connecting");

  const headers: Record<string, string> = {
    Accept: "text/event-stream",
  };
  let url = `${baseUrl}/api/v1/jobs/${encodeURIComponent(jobId)}/events`;

  try {
    if (mode === "stream_ticket") {
      if (!apiClient) {
        throw new Error("stream_ticket mode requires apiClient");
      }
      const ticketRes = await apiClient.createStreamTicket(jobId);
      const search = new URLSearchParams();
      search.set("ticket", ticketRes.ticket);
      if (afterSeq > 0) {
        search.set("after_seq", String(afterSeq));
      }
      url = `${url}?${search.toString()}`;
    } else {
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
      if (afterSeq > 0) {
        headers["Last-Event-ID"] = String(afterSeq);
      }
    }

    const response = await fetchFn(url, {
      method: "GET",
      headers,
      signal,
    });

    if (!response.ok) {
      if (response.status === 401) {
        throw new RsiApiClientError({
          status: 401,
          code: "UNAUTHORIZED",
          message: `SSE HTTP 401 ${response.statusText || "Unauthorized"}`.trim(),
          requestId: response.headers.get("X-Request-ID") ?? "",
        });
      }
      throw new Error(`SSE HTTP ${response.status} ${response.statusText}`.trim());
    }
    if (!response.body) {
      throw new Error("SSE response missing ReadableStream body");
    }

    onStatusChange?.("streaming");
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    const parser = new IncrementalSseParser();
    let fallbackCounter = 0;
    let streamEndedNormally = false;

    try {
      while (!signal.aborted) {
        const { done, value } = await reader.read();
        if (done) {
          streamEndedNormally = true;
          const tailText = decoder.decode();
          const frames = [...parser.feed(tailText), ...parser.flush()];
          for (const frame of frames) {
            fallbackCounter += 1;
            const entry = frameToJobEntry(jobId, frame, fallbackCounter);
            if (entry.seq !== null) {
              setStoredLastSeq(jobId, entry.seq);
              onSeqUpdate?.(entry.seq);
            }
            onEntry(entry);
            if (isTerminalSseEvent(entry.eventType)) {
              onTerminal?.(entry.eventType);
              onStatusChange?.("closed");
              return;
            }
          }
          break;
        }

        const chunk = decoder.decode(value, { stream: true });
        const frames = parser.feed(chunk);
        for (const frame of frames) {
          fallbackCounter += 1;
          const entry = frameToJobEntry(jobId, frame, fallbackCounter);
          if (entry.seq !== null) {
            setStoredLastSeq(jobId, entry.seq);
            onSeqUpdate?.(entry.seq);
          }
          onEntry(entry);
          if (isTerminalSseEvent(entry.eventType)) {
            onTerminal?.(entry.eventType);
            onStatusChange?.("closed");
            streamEndedNormally = true;
            await reader.cancel();
            return;
          }
        }
      }
      onStatusChange?.("closed");
    } finally {
      if (!streamEndedNormally) {
        try {
          await reader.cancel();
        } catch {
          // ignore stream cancel errors on abort
        }
      }
      reader.releaseLock();
    }
  } catch (err) {
    if (signal.aborted) {
      onStatusChange?.("closed");
      return;
    }
    onStatusChange?.("error");
    onError?.(err instanceof Error ? err : new Error(String(err)));
  }
}
