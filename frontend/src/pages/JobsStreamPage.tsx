import React, { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Search, Square } from "lucide-react";
import { clsx } from "clsx";
import type { JobStatus } from "../api/types";
import { useAuth } from "../state/auth";
import { useSse } from "../state/sseStore";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

const STATUS_TABS: ReadonlyArray<"ALL" | JobStatus> = [
  "ALL",
  "queued",
  "running",
  "succeeded",
  "cancelled",
  "failed",
];

export function JobsStreamPage({
  initialSelectedJobId,
}: {
  initialSelectedJobId?: string | null;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const {
    activeJobId,
    openJobStream,
    entriesByJob,
    connectionStatus,
    transportMode,
    setTransportMode,
    reconnectActiveStream,
  } = useSse();
  const queryClient = useQueryClient();

  const [statusFilter, setStatusFilter] = useState<"ALL" | JobStatus>("ALL");
  const [selectedJobId, setSelectedJobId] = useState<string | null>(
    initialSelectedJobId ?? activeJobId
  );
  const [activeTab, setActiveTab] = useState<"terminal" | "result">("terminal");
  const [keywordFilter, setKeywordFilter] = useState<string>("");
  const [autoScroll, setAutoScroll] = useState<boolean>(true);
  const terminalRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (initialSelectedJobId) {
      setSelectedJobId(initialSelectedJobId);
      openJobStream(initialSelectedJobId, { expandDrawer: false });
    }
  }, [initialSelectedJobId, openJobStream]);

  const jobsQuery = useQuery({
    queryKey: ["jobs", "list", statusFilter],
    queryFn: () =>
      apiClient.listJobs({
        ...(statusFilter !== "ALL" ? { status: statusFilter } : {}),
        limit: 100,
        offset: 0,
      }),
    enabled: isUnlocked,
    refetchInterval: 3000,
  });

  const selectedDetailQuery = useQuery({
    queryKey: ["jobs", "detail", selectedJobId],
    queryFn: () => apiClient.getJob(selectedJobId ?? ""),
    enabled: isUnlocked && Boolean(selectedJobId),
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "queued" || st === "running" ? 2000 : false;
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: string) => apiClient.cancelJob(jobId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  const jobs = useMemo(() => jobsQuery.data?.items ?? [], [jobsQuery.data?.items]);

  useEffect(() => {
    if (!selectedJobId && jobs.length > 0) {
      const firstId = jobs[0]?.job_id ?? null;
      if (firstId) {
        setSelectedJobId(firstId);
        openJobStream(firstId, { expandDrawer: false });
      }
    }
  }, [jobs, selectedJobId, openJobStream]);

  const entries = useMemo(
    () => (selectedJobId ? (entriesByJob[selectedJobId] ?? []) : []),
    [entriesByJob, selectedJobId]
  );

  const filteredEntries = useMemo(() => {
    const q = keywordFilter.trim().toLowerCase();
    if (!q) {
      return entries;
    }
    return entries.filter(
      (e) =>
        e.eventType.toLowerCase().includes(q) ||
        e.rawData.toLowerCase().includes(q) ||
        JSON.stringify(e.payload).toLowerCase().includes(q)
    );
  }, [entries, keywordFilter]);

  useEffect(() => {
    if (autoScroll && terminalRef.current) {
      terminalRef.current.scrollTop = terminalRef.current.scrollHeight;
    }
  }, [filteredEntries, autoScroll]);

  const detail = selectedDetailQuery.data;
  const isCancellable = detail?.status === "queued" || detail?.status === "running";

  if (jobsQuery.isLoading) {
    return <LoadingState label="Loading job queue and persisted event logs..." />;
  }

  return (
    <div data-testid="page-jobs" className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Job Queue */}
      <section className="surface-card flex flex-col p-4 lg:col-span-5" data-testid="jobs-queue-list">
        <div className="mb-3 flex flex-wrap gap-1" data-testid="jobs-status-filter">
          {STATUS_TABS.map((st) => (
            <button
              key={st}
              type="button"
              data-testid={`jobs-filter-${st}`}
              aria-label={`Filter Jobs by ${st}`}
              onClick={() => setStatusFilter(st)}
              className={clsx(
                "rounded px-2 py-1 font-mono-tech text-[11px] font-medium",
                statusFilter === st
                  ? "bg-[var(--bg-surface-3)] text-[var(--text-primary)]"
                  : "text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]"
              )}
            >
              {st.toUpperCase()}
            </button>
          ))}
        </div>

        {jobsQuery.error ? (
          <ErrorBanner error={jobsQuery.error} title="Failed to List Jobs" />
        ) : jobs.length === 0 ? (
          <EmptyState
            title="No Jobs in Queue"
            description="Submit a job from Tracks Studio or Knowledge page."
          />
        ) : (
          <div className="max-h-[520px] space-y-2 overflow-y-auto pr-1">
            {jobs.map((job) => (
              <button
                key={job.job_id}
                type="button"
                data-testid={`job-queue-item-${job.job_id}`}
                aria-label={`Select Job ${job.job_id}`}
                onClick={() => {
                  setSelectedJobId(job.job_id);
                  openJobStream(job.job_id, { expandDrawer: false });
                }}
                className={clsx(
                  "w-full rounded border p-2.5 text-left text-xs transition",
                  selectedJobId === job.job_id
                    ? "border-[var(--accent-track-a)] bg-[var(--bg-surface-2)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:bg-[var(--bg-surface-2)]"
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                    {job.kind}
                  </span>
                  <StatusBadge value={job.status} />
                </div>
                <div className="mt-1 flex items-center justify-between font-mono-tech text-[11px] text-[var(--text-muted)]">
                  <span>{job.job_id.slice(0, 12)}</span>
                  <span>{Math.round(job.progress * 100)}%</span>
                </div>
                {job.track_id ? (
                  <div className="mt-1 font-mono-tech text-[11px] text-[var(--text-secondary)]">
                    {job.track_id} / {job.benchmark_id ?? "—"}
                  </div>
                ) : null}
              </button>
            ))}
          </div>
        )}
      </section>

      {/* Right Live Terminal & Structured Result */}
      <section className="surface-card flex flex-col p-4 lg:col-span-7">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
          <div className="flex gap-2">
            <button
              type="button"
              data-testid="job-tab-terminal"
              aria-label="Live Terminal Tab"
              onClick={() => setActiveTab("terminal")}
              className={
                activeTab === "terminal"
                  ? "rounded bg-[var(--bg-surface-3)] px-3 py-1 text-xs font-semibold"
                  : "rounded px-3 py-1 text-xs text-[var(--text-secondary)]"
              }
            >
              Live Terminal
            </button>
            <button
              type="button"
              data-testid="job-tab-result"
              aria-label="Structured Result and Error Tab"
              onClick={() => setActiveTab("result")}
              className={
                activeTab === "result"
                  ? "rounded bg-[var(--bg-surface-3)] px-3 py-1 text-xs font-semibold"
                  : "rounded px-3 py-1 text-xs text-[var(--text-secondary)]"
              }
            >
              Structured Result & Error
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <select
              data-testid="job-transport-select"
              aria-label="SSE Transport Mode"
              value={transportMode}
              onChange={(e) => setTransportMode(e.target.value as "bearer" | "stream_ticket")}
              className="rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 py-1 font-mono-tech text-[11px]"
            >
              <option value="bearer">Bearer Header</option>
              <option value="stream_ticket">Stream Ticket</option>
            </select>

            <button
              type="button"
              data-testid="btn-job-reconnect"
              aria-label="Reconnect Job Stream"
              disabled={!selectedJobId}
              onClick={reconnectActiveStream}
              className="inline-flex items-center gap-1 rounded border border-[var(--border-strong)] px-2 py-1 text-[11px] hover:bg-[var(--bg-surface-3)] disabled:opacity-40"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              <span>Reconnect</span>
            </button>

            <button
              type="button"
              data-testid="btn-job-cancel"
              aria-label="Cancel Selected Job"
              disabled={!selectedJobId || !isCancellable || cancelMutation.isPending}
              onClick={() => selectedJobId && cancelMutation.mutate(selectedJobId)}
              className="inline-flex items-center gap-1 rounded border border-[var(--accent-danger)]/50 bg-[var(--accent-danger)]/15 px-2 py-1 text-[11px] font-medium text-[var(--accent-danger)] disabled:opacity-40"
            >
              <Square className="h-3 w-3" aria-hidden="true" />
              <span>Cancel Job</span>
            </button>
          </div>
        </div>

        {cancelMutation.isError ? (
          <div
            data-testid="job-cancel-error"
            role="alert"
            className="mb-2 rounded border border-[var(--accent-danger)]/50 bg-[var(--accent-danger)]/10 px-2.5 py-1.5 text-xs text-[var(--accent-danger)]"
          >
            Cancel failed:{" "}
            {cancelMutation.error instanceof Error
              ? cancelMutation.error.message
              : String(cancelMutation.error)}
          </div>
        ) : null}

        {activeTab === "terminal" ? (
          <div className="flex flex-1 flex-col space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="relative flex-1">
                <Search
                  className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-[var(--text-muted)]"
                  aria-hidden="true"
                />
                <input
                  type="text"
                  data-testid="job-log-filter-input"
                  aria-label="Filter Stream Logs by Keyword"
                  value={keywordFilter}
                  onChange={(e) => setKeywordFilter(e.target.value)}
                  placeholder="Filter stream frames by keyword..."
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] py-1 pr-2 pl-8 font-mono-tech text-xs"
                />
              </div>

              <button
                type="button"
                data-testid="btn-job-autoscroll"
                aria-label="Toggle Log Auto-Scroll"
                onClick={() => setAutoScroll((prev) => !prev)}
                className={clsx(
                  "rounded border px-2.5 py-1 font-mono-tech text-[11px]",
                  autoScroll
                    ? "border-[var(--accent-valid)] bg-[var(--accent-valid)]/15 text-[var(--accent-valid)]"
                    : "border-[var(--border-subtle)] text-[var(--text-secondary)]"
                )}
              >
                Auto-scroll: {autoScroll ? "ON" : "OFF"}
              </button>
            </div>

            <div
              ref={terminalRef}
              data-testid="job-terminal-output"
              className="surface-inset h-[440px] overflow-y-auto bg-[var(--bg-canvas)] p-3 font-mono-tech text-xs"
            >
              {!selectedJobId ? (
                <p className="text-[var(--text-muted)]">Select a job to view SSE stream output.</p>
              ) : filteredEntries.length === 0 ? (
                <p className="text-[var(--text-muted)]">
                  No frames captured yet for {selectedJobId} (connection: {connectionStatus}).
                </p>
              ) : (
                <div className="space-y-1">
                  {filteredEntries.map((entry) => (
                    <div key={entry.key} className="flex gap-2 leading-5">
                      <span className="shrink-0 text-[var(--text-muted)]">
                        #{entry.seq ?? "hb"}
                      </span>
                      <span className="shrink-0 text-[var(--accent-track-a)]">
                        [{entry.eventType}]
                      </span>
                      <span className="break-all text-[var(--text-primary)]">
                        {JSON.stringify(entry.payload)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div data-testid="job-structured-result" className="space-y-3 text-xs">
            {detail ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge value={detail.status} />
                  <span className="font-mono-tech text-[var(--text-secondary)]">
                    progress={Math.round(detail.progress * 100)}% · {detail.progress_message}
                  </span>
                </div>
                {detail.error ? (
                  <div className="rounded border border-[var(--accent-danger)]/50 bg-[var(--accent-danger)]/10 p-3 font-mono-tech">
                    <div className="font-semibold text-[var(--accent-danger)]">
                      {detail.error.code}
                    </div>
                    <div className="mt-1 text-[var(--text-primary)]">{detail.error.message}</div>
                  </div>
                ) : null}
                <div>
                  <h3 className="mb-1 font-semibold text-[var(--text-secondary)]">Result Payload</h3>
                  <pre className="surface-inset max-h-64 overflow-auto p-3 font-mono-tech text-xs">
                    {JSON.stringify(detail.result_payload ?? {}, null, 2)}
                  </pre>
                </div>
                <div>
                  <h3 className="mb-1 font-semibold text-[var(--text-secondary)]">Request Payload</h3>
                  <pre className="surface-inset max-h-48 overflow-auto p-3 font-mono-tech text-xs">
                    {JSON.stringify(detail.request_payload, null, 2)}
                  </pre>
                </div>
              </>
            ) : (
              <EmptyState
                title="No Job Selected"
                description="Pick a job from the queue to inspect structured results."
              />
            )}
          </div>
        )}
      </section>
    </div>
  );
}
