import React, { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw, Search, Square } from "lucide-react";
import { clsx } from "clsx";
import type { HardCaseFeedbackSummary, JobStatus } from "../api/types";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { useSse } from "../state/sseStore";
import {
  GenerationalComparisonPanel,
  extractGenerationalRows,
} from "../components/GenerationalComparisonPanel";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

const STATUS_TABS: ReadonlyArray<"ALL" | JobStatus> = [
  "ALL",
  "queued",
  "running",
  "succeeded",
  "cancelled",
  "failed",
];

function statusTabStyle(st: "ALL" | JobStatus, active: boolean): React.CSSProperties | undefined {
  if (!active) {
    if (st === "queued") {
      return {
        backgroundColor: "var(--pastel-lavender-bg)",
        borderColor: "var(--pastel-lavender-border)",
        color: "var(--accent-cooldown)",
      };
    }
    if (st === "running") {
      return {
        backgroundColor: "var(--pastel-sky-bg)",
        borderColor: "var(--pastel-sky-border)",
        color: "var(--accent-track-a)",
      };
    }
    if (st === "succeeded") {
      return {
        backgroundColor: "var(--pastel-mint-bg)",
        borderColor: "var(--pastel-mint-border)",
        color: "var(--accent-valid)",
      };
    }
    if (st === "cancelled" || st === "failed") {
      return {
        backgroundColor: "var(--pastel-rose-bg)",
        borderColor: "var(--pastel-rose-border)",
        color: "var(--accent-danger)",
      };
    }
  }
  return undefined;
}

export function JobsStreamPage({
  initialSelectedJobId,
}: {
  initialSelectedJobId?: string | null;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { t } = useLocale();
  const {
    activeJobId,
    openJobStream,
    entriesByJob,
    connectionStatus,
    streamError,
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
  const lastAppliedInitialJobIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (initialSelectedJobId && lastAppliedInitialJobIdRef.current !== initialSelectedJobId) {
      lastAppliedInitialJobIdRef.current = initialSelectedJobId;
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

  const externalReposQuery = useQuery({
    queryKey: ["external-repos", "list"],
    queryFn: () => apiClient.listExternalRepos(),
    enabled: isUnlocked,
    staleTime: 30_000,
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
  const generationalRows = useMemo(
    () => (detail ? extractGenerationalRows(detail.kind, detail.result_payload) : []),
    [detail]
  );
  const higherIsBetter = useMemo(() => {
    if (!detail) {
      return true;
    }
    if (typeof detail.result_payload?.higher_is_better === "boolean") {
      return detail.result_payload.higher_is_better;
    }
    if (detail.kind === "external_repo_run") {
      const repoId =
        typeof detail.result_payload?.repo_id === "string"
          ? detail.result_payload.repo_id
          : detail.benchmark_id;
      const matched = (externalReposQuery.data?.repos ?? []).find(
        (item) => item.spec.repo_id === repoId
      );
      if (matched && typeof matched.spec.metrics_mapping?.higher_is_better === "boolean") {
        return matched.spec.metrics_mapping.higher_is_better;
      }
    }
    return true;
  }, [detail, externalReposQuery.data?.repos]);

  if (jobsQuery.isLoading) {
    return <LoadingState label="Loading job queue and persisted event logs..." />;
  }

  return (
    <div data-testid="page-jobs" className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Job Queue */}
      <section className="surface-card flex flex-col p-4 lg:col-span-5" data-testid="jobs-queue-list">
        <div className="mb-3 flex flex-wrap gap-1.5" data-testid="jobs-status-filter">
          {STATUS_TABS.map((st) => {
            const active = statusFilter === st;
            return (
              <button
                key={st}
                type="button"
                data-testid={`jobs-filter-${st}`}
                aria-label={`Filter Jobs by ${st}`}
                onClick={() => setStatusFilter(st)}
                style={statusTabStyle(st, active)}
                className={clsx(
                  "rounded-full border px-2.5 py-1 font-mono-tech text-[11px] font-medium transition",
                  active
                    ? "btn-primary-soft border-transparent text-white"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:opacity-90"
                )}
              >
                {st.toUpperCase()}
              </button>
            );
          })}
        </div>

        <div className="flex-1">
          {jobsQuery.error ? (
            <ErrorBanner error={jobsQuery.error} title="Failed to List Jobs" />
          ) : jobs.length === 0 ? (
            <EmptyState
              title={t("No Jobs in Queue", "当前队列无任务")}
              description={t(
                "Submit a job from Tracks Studio or Knowledge page.",
                "请从双轨训练台或知识库发起任务。"
              )}
            />
          ) : (
            <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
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
                    "card-3d-hover w-full rounded-xl border p-3 text-left text-xs transition",
                    selectedJobId === job.job_id
                      ? "border-[var(--accent-track-a)] bg-[var(--pastel-sky-bg)] shadow-[inset_0_1px_0_rgba(255,255,255,0.6),0_6px_16px_-4px_rgba(37,99,235,0.22)]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-2)]"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                      {job.kind}
                    </span>
                    <StatusBadge value={job.status} />
                  </div>
                  <div className="mt-1.5 flex items-center justify-between font-mono-tech text-[11px] text-[var(--text-muted)]">
                    <span>{job.job_id.slice(0, 12)}</span>
                    <span>{Math.round(job.progress * 100)}%</span>
                  </div>
                  <div className="progress-bar-3d mt-1.5 h-1.5 w-full">
                    <div
                      className={clsx(
                        "progress-bar-fill h-full",
                        job.status === "failed"
                          ? "progress-bar-danger"
                          : job.status === "succeeded"
                            ? "progress-bar-valid"
                            : "progress-bar-active"
                      )}
                      style={{ width: `${Math.max(0, Math.min(100, Math.round(job.progress * 100)))}%` }}
                    />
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
        </div>

        <div className="mt-3 flex items-center justify-between border-t border-[var(--border-subtle)] pt-2.5">
          <StatusBadge value={`${jobs.length} jobs in queue`} variant="neutral" />
        </div>
      </section>

      {/* Right Live Terminal & Structured Result */}
      <section className="surface-card flex flex-col p-4 lg:col-span-7">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3">
          <div className="pill-segmented inline-flex p-1">
            <button
              type="button"
              data-testid="job-tab-terminal"
              aria-label="Live Terminal Tab"
              onClick={() => setActiveTab("terminal")}
              className={clsx(
                "rounded-lg px-3 py-1 text-xs font-medium transition",
                activeTab === "terminal"
                  ? "bg-[var(--bg-surface-solid)] text-[var(--text-primary)] shadow-xs"
                  : "text-[var(--text-secondary)]"
              )}
            >
              {t("Live Terminal", "实时终端")}
            </button>
            <button
              type="button"
              data-testid="job-tab-result"
              aria-label="Structured Result and Error Tab"
              onClick={() => setActiveTab("result")}
              className={clsx(
                "rounded-lg px-3 py-1 text-xs font-medium transition",
                activeTab === "result"
                  ? "bg-[var(--bg-surface-solid)] text-[var(--text-primary)] shadow-xs"
                  : "text-[var(--text-secondary)]"
              )}
            >
              {t("Structured Result & Error", "结构化结果")}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <select
              data-testid="job-transport-select"
              aria-label="SSE Transport Mode"
              value={transportMode}
              onChange={(e) => setTransportMode(e.target.value as "bearer" | "stream_ticket")}
              className="ui-input rounded-full px-3 py-1 font-mono-tech text-[11px]"
            >
              <option value="bearer">Bearer Header</option>
              <option value="stream_ticket">Stream Ticket</option>
            </select>

            <button
              type="button"
              data-testid="btn-job-reconnect"
              aria-label="Reconnect Job Stream"
              disabled={!selectedJobId}
              onClick={() => {
                if (selectedJobId && activeJobId !== selectedJobId) {
                  openJobStream(selectedJobId, { expandDrawer: false });
                } else {
                  reconnectActiveStream();
                }
              }}
              className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium"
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
              className="btn-danger-soft inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-semibold"
            >
              <Square className="h-2.5 w-2.5" aria-hidden="true" />
              <span>Cancel Job</span>
            </button>
          </div>
        </div>

        {cancelMutation.isError ? (
          <div
            data-testid="job-cancel-error"
            role="alert"
            className="mb-2.5 rounded-xl border px-3 py-2 text-xs text-[var(--accent-danger)]"
            style={{
              backgroundColor: "var(--pastel-rose-bg)",
              borderColor: "var(--pastel-rose-border)",
            }}
          >
            Cancel failed:{" "}
            {cancelMutation.error instanceof Error
              ? cancelMutation.error.message
              : String(cancelMutation.error)}
          </div>
        ) : null}

        {activeTab === "terminal" ? (
          <div className="flex flex-1 flex-col space-y-2.5">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="relative flex-1">
                <Search
                  className="pointer-events-none absolute top-2 left-3 h-3.5 w-3.5 text-[var(--text-muted)]"
                  aria-hidden="true"
                />
                <input
                  type="text"
                  data-testid="job-log-filter-input"
                  aria-label="Filter Stream Logs by Keyword"
                  value={keywordFilter}
                  onChange={(e) => setKeywordFilter(e.target.value)}
                  placeholder="Filter stream frames by keyword..."
                  className="ui-input w-full rounded-full py-1.5 pr-3 pl-8 font-mono-tech text-xs"
                />
              </div>

              <button
                type="button"
                data-testid="btn-job-autoscroll"
                aria-label="Toggle Log Auto-Scroll"
                onClick={() => setAutoScroll((prev) => !prev)}
                className="btn-secondary-soft inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-mono-tech text-[11px]"
                style={
                  autoScroll
                    ? {
                        backgroundColor: "var(--pastel-mint-bg)",
                        borderColor: "var(--pastel-mint-border)",
                        color: "var(--accent-valid)",
                      }
                    : undefined
                }
              >
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: autoScroll ? "#10b981" : "#94a3b8" }}
                  aria-hidden="true"
                />
                <span>Auto-scroll: {autoScroll ? "ON" : "OFF"}</span>
              </button>
            </div>

            <div className="surface-inset overflow-hidden rounded-2xl">
              {/* macOS-style minimal window chrome */}
              <div className="flex items-center gap-1.5 border-b border-[var(--border-subtle)] px-3.5 py-2">
                <span className="h-2.5 w-2.5 rounded-full bg-[#fb7185]" aria-hidden="true" />
                <span className="h-2.5 w-2.5 rounded-full bg-[#fbbf24]" aria-hidden="true" />
                <span className="h-2.5 w-2.5 rounded-full bg-[#34d399]" aria-hidden="true" />
                <span className="ml-2 font-mono-tech text-[10px] text-[var(--text-muted)]">
                  {selectedJobId ?? "stream-console"}
                </span>
                {filteredEntries.length > 500 ? (
                  <span className="ml-auto font-mono-tech text-[10px] text-[var(--text-muted)]">
                    showing latest 500 of {filteredEntries.length}
                  </span>
                ) : null}
              </div>
              {streamError ? (
                <div
                  data-testid="job-stream-error"
                  role="alert"
                  className="border-b border-[var(--pastel-rose-border)] bg-[var(--pastel-rose-bg)] px-3.5 py-1.5 font-mono-tech text-[11px] text-[var(--accent-danger)]"
                >
                  SSE error: {streamError}
                </div>
              ) : null}
              <div
                ref={terminalRef}
                data-testid="job-terminal-output"
                className="h-[410px] overflow-y-auto p-3.5 font-mono-tech text-xs"
              >
                {!selectedJobId ? (
                  <p className="text-[var(--text-muted)]">
                    &gt; Select a job to view SSE stream output.
                  </p>
                ) : filteredEntries.length === 0 ? (
                  <p className="text-[var(--text-muted)]">
                    No frames captured yet for {selectedJobId} (connection: {connectionStatus}).
                  </p>
                ) : (
                  <div className="space-y-1">
                    {filteredEntries.slice(-500).map((entry) => (
                      <div key={entry.key} className="flex gap-2 leading-5">
                        <span className="shrink-0 text-[var(--text-muted)]">
                          #{entry.seq ?? "hb"}
                        </span>
                        <span className="shrink-0 font-medium text-[var(--accent-track-a)]">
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
          </div>
        ) : (
          <div data-testid="job-structured-result" className="space-y-3 text-xs">
            {selectedDetailQuery.error ? (
              <ErrorBanner error={selectedDetailQuery.error} title="Failed to Load Job Detail" />
            ) : detail ? (
              <>
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge value={detail.status} />
                    <span className="font-mono-tech text-[var(--text-secondary)]">
                      progress={Math.round(detail.progress * 100)}% · {detail.progress_message}
                    </span>
                  </div>
                  <div className="progress-bar-3d h-2 w-full">
                    <div
                      className={clsx(
                        "progress-bar-fill h-full",
                        detail.status === "failed"
                          ? "progress-bar-danger"
                          : detail.status === "succeeded"
                            ? "progress-bar-valid"
                            : "progress-bar-active"
                      )}
                      style={{
                        width: `${Math.max(0, Math.min(100, Math.round(detail.progress * 100)))}%`,
                      }}
                    />
                  </div>
                </div>
                {detail.error ? (
                  <div
                    className="rounded-xl border p-3 font-mono-tech"
                    style={{
                      backgroundColor: "var(--pastel-rose-bg)",
                      borderColor: "var(--pastel-rose-border)",
                    }}
                  >
                    <div className="font-semibold text-[var(--accent-danger)]">
                      {detail.error.code}
                    </div>
                    <div className="mt-1 text-[var(--text-primary)]">{detail.error.message}</div>
                  </div>
                ) : null}
                {generationalRows.length > 0 ? (
                  <GenerationalComparisonPanel
                    testId="job-generational-comparison"
                    title={t("Generational Comparison Outcome", "代际对比与基线晋升结果")}
                    subtitle={`${detail.kind} · ${detail.track_id ?? "—"}`}
                    rows={generationalRows}
                    higherIsBetter={higherIsBetter}
                    hardCaseFeedback={
                      (detail.result_payload?.hard_case_feedback as
                        | HardCaseFeedbackSummary
                        | null
                        | undefined) ?? null
                    }
                    chartHeight={180}
                  />
                ) : null}
                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <h3 className="font-semibold text-[var(--text-secondary)]">Result Payload</h3>
                    <button
                      type="button"
                      data-testid="btn-download-job-json"
                      aria-label="Download Job Result JSON"
                      onClick={() => {
                        const content = JSON.stringify(
                          {
                            job_id: detail.job_id,
                            kind: detail.kind,
                            status: detail.status,
                            track_id: detail.track_id,
                            benchmark_id: detail.benchmark_id,
                            result_payload: detail.result_payload ?? {},
                            error: detail.error,
                          },
                          null,
                          2
                        );
                        const blob = new Blob([content], { type: "application/json;charset=utf-8" });
                        const url = URL.createObjectURL(blob);
                        const anchor = document.createElement("a");
                        anchor.href = url;
                        anchor.download = `rsi_job_${detail.job_id}.json`;
                        document.body.appendChild(anchor);
                        anchor.click();
                        anchor.remove();
                        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
                      }}
                      className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium"
                    >
                      <Download className="h-3 w-3" aria-hidden="true" />
                      <span>{t("Download Result (.json)", "下载结果 (.json)")}</span>
                    </button>
                  </div>
                  <pre className="surface-inset max-h-64 overflow-auto p-3 font-mono-tech text-xs">
                    {JSON.stringify(detail.result_payload ?? {}, null, 2)}
                  </pre>
                </div>
                <div>
                  <h3 className="mb-1.5 font-semibold text-[var(--text-secondary)]">
                    Request Payload
                  </h3>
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
