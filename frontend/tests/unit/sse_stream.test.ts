import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  IncrementalSseParser,
  SSE_RING_BUFFER_CAP,
  appendToRingBuffer,
  connectJobSseStream,
  getStoredLastSeq,
  setStoredLastSeq,
  type JobStreamEntry,
} from "../../src/api/sse";
import type { RsiApiClient } from "../../src/api/client";

function makeReadableStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const ch of chunks) {
        controller.enqueue(encoder.encode(ch));
      }
      controller.close();
    },
  });
}

describe("M24 Resumable SSE Client", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("parses incremental frames across chunk boundaries with both LF and CRLF delimiters", () => {
    const parser = new IncrementalSseParser();
    const f1 = parser.feed('id: 1\r\nevent: progress\r\ndata: {"event_id":1,"event_type":"progress"}\r\n');
    expect(f1).toHaveLength(0);

    const f2 = parser.feed('\r\nid: 2\nevent: log\ndata: {"message":"hello"}\n\n');
    expect(f2).toHaveLength(2);
    expect(f2[0]?.seq).toBe(1);
    expect(f2[0]?.event).toBe("progress");
    expect(f2[1]?.seq).toBe(2);
    expect(f2[1]?.event).toBe("log");
  });

  it("caps job stream entries at a strict 5,000-entry ring buffer", () => {
    let entries: JobStreamEntry[] = [];
    for (let i = 1; i <= SSE_RING_BUFFER_CAP + 75; i += 1) {
      entries = appendToRingBuffer(entries, {
        key: `job-1:seq:${i}`,
        seq: i,
        eventType: "log",
        jobId: "job-1",
        createdUtc: "2026-01-01T00:00:00Z",
        payload: { line: i },
        rawData: String(i),
      });
    }
    expect(entries).toHaveLength(SSE_RING_BUFFER_CAP);
    expect(entries[0]?.seq).toBe(76);
    expect(entries[entries.length - 1]?.seq).toBe(SSE_RING_BUFFER_CAP + 75);
  });

  it("sends Authorization Bearer and Last-Event-ID and stops cleanly on terminal event", async () => {
    setStoredLastSeq("job-abc", 3);
    const received: JobStreamEntry[] = [];
    const onTerminal = vi.fn();

    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      expect(String(input)).toContain("/api/v1/jobs/job-abc/events");
      expect(headers.get("Authorization")).toBe("Bearer tok-sse");
      expect(headers.get("Last-Event-ID")).toBe("3");

      return new Response(
        makeReadableStream([
          'id: 4\nevent: progress\ndata: {"event_id":4,"event_type":"progress","payload":{"message":"step"}}\n\n',
          'id: 5\nevent: succeeded\ndata: {"event_id":5,"event_type":"succeeded","payload":{"ok":true}}\n\n',
        ]),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      );
    });

    const controller = new AbortController();
    await connectJobSseStream({
      jobId: "job-abc",
      token: "tok-sse",
      mode: "bearer",
      fetchImpl: mockFetch as typeof fetch,
      signal: controller.signal,
      onEntry: (entry) => received.push(entry),
      onTerminal,
    });

    expect(received.map((e) => e.seq)).toEqual([4, 5]);
    expect(getStoredLastSeq("job-abc")).toBe(5);
    expect(onTerminal).toHaveBeenCalledWith("succeeded");
  });

  it("mints a fresh single-use stream-ticket and passes ?after_seq= on reconnect", async () => {
    setStoredLastSeq("job-tkt", 9);
    const createStreamTicket = vi
      .fn()
      .mockResolvedValueOnce({ ticket: "ticket-one", job_id: "job-tkt", ttl_sec: 30 })
      .mockResolvedValueOnce({ ticket: "ticket-two", job_id: "job-tkt", ttl_sec: 30 });

    const seenUrls: string[] = [];
    const mockFetch = vi.fn(async (input: RequestInfo | URL) => {
      seenUrls.push(String(input));
      if (seenUrls.length === 1) {
        return new Response(
          makeReadableStream([
            'id: 10\nevent: log\ndata: {"event_id":10,"event_type":"log","payload":{"msg":"a"}}\n\n',
          ]),
          { status: 200, headers: { "Content-Type": "text/event-stream" } }
        );
      }
      return new Response(
        makeReadableStream([
          'id: 11\nevent: cancelled\ndata: {"event_id":11,"event_type":"cancelled","payload":{}}\n\n',
        ]),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      );
    });

    const apiClient = { createStreamTicket } as unknown as RsiApiClient;
    const c1 = new AbortController();
    await connectJobSseStream({
      jobId: "job-tkt",
      token: "tok",
      mode: "stream_ticket",
      apiClient,
      fetchImpl: mockFetch as typeof fetch,
      signal: c1.signal,
      onEntry: () => {},
    });

    const c2 = new AbortController();
    await connectJobSseStream({
      jobId: "job-tkt",
      token: "tok",
      mode: "stream_ticket",
      apiClient,
      fetchImpl: mockFetch as typeof fetch,
      signal: c2.signal,
      onEntry: () => {},
    });

    expect(createStreamTicket).toHaveBeenCalledTimes(2);
    expect(seenUrls[0]).toContain("ticket=ticket-one");
    expect(seenUrls[0]).toContain("after_seq=9");
    expect(seenUrls[1]).toContain("ticket=ticket-two");
    expect(seenUrls[1]).toContain("after_seq=10");
  });

  it("handles stream_ticket creation errors cleanly without unhandled rejection", async () => {
    const createStreamTicket = vi.fn().mockRejectedValueOnce(new Error("HTTP 401 unauthorized"));
    const apiClient = { createStreamTicket } as unknown as RsiApiClient;
    const statuses: string[] = [];
    const errors: string[] = [];
    const controller = new AbortController();

    await connectJobSseStream({
      jobId: "job-err",
      token: "bad-tok",
      mode: "stream_ticket",
      apiClient,
      signal: controller.signal,
      onEntry: () => {},
      onStatusChange: (status) => statuses.push(status),
      onError: (err) => errors.push(err.message),
    });

    expect(statuses).toEqual(["connecting", "error"]);
    expect(errors).toEqual(["HTTP 401 unauthorized"]);
  });
});
