import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  RefreshCw,
  Square,
  Terminal,
  X,
} from "lucide-react";
import { RsiApiClientError } from "../api/client";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { useSse } from "../state/sseStore";
import { StatusBadge } from "./UiPrimitives";

export function SseDrawer({
  onOpenJobsPage,
}: {
  onOpenJobsPage: (jobId?: string) => void;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { t } = useLocale();
  const queryClient = useQueryClient();
  const {
    activeJobId,
    isDrawerOpen,
    setDrawerOpen,
    connectionStatus,
    streamError,
    entriesByJob,
    lastSeqByJob,
    reconnectActiveStream,
    clearAllStreams,
  } = useSse();
  const [copiedJobRef, setCopiedJobRef] = useState(false);

  useEffect(() => {
    if (!isDrawerOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (document.querySelector('[aria-modal="true"]') !== null) {
          return;
        }
        setDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isDrawerOpen, setDrawerOpen]);

  const jobQuery = useQuery({
    queryKey: ["jobs", "detail", activeJobId],
    queryFn: () => apiClient.getJob(activeJobId ?? ""),
    enabled: isUnlocked && Boolean(activeJobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "queued" || status === "running") {
        return 2500;
      }
      return false;
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (jobId: string) => apiClient.cancelJob(jobId),
    onSuccess: () => {
      void jobQuery.refetch();
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  const entries = activeJobId ? (entriesByJob[activeJobId] ?? []) : [];
  const lastSeq = activeJobId ? (lastSeqByJob[activeJobId] ?? 0) : 0;
  const activeJob = jobQuery.data;
  const isCancellable = activeJob?.status === "queued" || activeJob?.status === "running";

  return (
    <section
      data-testid="sse-drawer"
      aria-label="Global Job SSE Telemetry Drawer"
      className="surface-card shrink-0 overflow-hidden transition-all"
      style={{ height: isDrawerOpen ? "280px" : "36px" }}
    >
      <div className="flex h-9 items-center justify-between px-3.5 text-xs">
        <div className="flex items-center gap-2 overflow-hidden">
          <Terminal className="h-3.5 w-3.5 shrink-0 text-[var(--accent-track-a)]" aria-hidden="true" />
          <span className="font-semibold text-[var(--text-primary)]">
            {t("SSE Stream", "SSE 实时流")}
          </span>
          <span
            className={
              connectionStatus === "streaming"
                ? "status-dot-live h-2 w-2 shrink-0 rounded-full"
                : "h-2 w-2 shrink-0 rounded-full"
            }
            style={{
              backgroundColor:
                connectionStatus === "streaming"
                  ? "#10b981"
                  : connectionStatus === "error"
                    ? "#ef4444"
                    : "#94a3b8",
            }}
            aria-hidden="true"
          />
          {activeJobId ? (
            <>
              <span className="truncate font-mono-tech text-[11px] text-[var(--text-secondary)]">
                {activeJobId}
              </span>
              <StatusBadge value={activeJob?.status ?? connectionStatus} />
              <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                seq={lastSeq} · events={entries.length}
              </span>
            </>
          ) : (
            <span className="truncate text-[var(--text-muted)]">
              {t("No active job selected", "未选择活动任务")}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {activeJobId && isCancellable ? (
            <button
              type="button"
              data-testid="sse-drawer-cancel"
              aria-label="Cancel Active Job"
              disabled={cancelMutation.isPending}
              onClick={() => cancelMutation.mutate(activeJobId)}
              className="btn-danger-soft inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium"
            >
              <Square className="h-2.5 w-2.5" aria-hidden="true" />
              <span>{t("Cancel", "取消")}</span>
            </button>
          ) : null}

          {activeJobId ? (
            <>
              <button
                type="button"
                data-testid="sse-drawer-reconnect"
                aria-label="Reconnect SSE Stream"
                onClick={reconnectActiveStream}
                className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] text-[var(--text-secondary)]"
              >
                <RefreshCw className="h-3 w-3" aria-hidden="true" />
                <span>{t("Reconnect", "重连")}</span>
              </button>
              <button
                type="button"
                data-testid="sse-drawer-open-jobs"
                aria-label="Open Job in Jobs and Stream Page"
                onClick={() => onOpenJobsPage(activeJobId)}
                className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] text-[var(--text-secondary)]"
              >
                <ExternalLink className="h-3 w-3" aria-hidden="true" />
                <span>{t("Jobs View", "任务视图")}</span>
              </button>
              <button
                type="button"
                data-testid="sse-drawer-clear"
                aria-label="Clear Active Job Stream"
                onClick={clearAllStreams}
                className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] text-[var(--text-secondary)]"
              >
                <X className="h-3 w-3" aria-hidden="true" />
                <span>{t("Clear", "清除")}</span>
              </button>
            </>
          ) : null}

          <button
            type="button"
            data-testid="sse-drawer-toggle"
            aria-label={isDrawerOpen ? "Collapse SSE Drawer" : "Expand SSE Drawer"}
            onClick={() => setDrawerOpen(!isDrawerOpen)}
            className="inline-flex items-center rounded-full p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
          >
            {isDrawerOpen ? (
              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      {isDrawerOpen ? (
        <div
          data-testid="sse-drawer-events"
          className="h-[calc(280px-36px)] overflow-y-auto border-t border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 p-3 font-mono-tech text-xs"
        >
          {jobQuery.error instanceof RsiApiClientError && jobQuery.error.status === 404 ? (
            <div
              data-testid="sse-drawer-job-not-found"
              className="mb-2 flex items-center justify-between gap-2 rounded-xl border px-3 py-1.5 text-[var(--accent-track-b)]"
              style={{
                backgroundColor: "var(--pastel-amber-bg)",
                borderColor: "var(--pastel-amber-border)",
              }}
            >
              <span>
                {t(
                  `Job ${activeJobId} no longer exists on the server (workspace may have been reset).`,
                  `服务端已不存在任务 ${activeJobId}（可能已重置工作区）。`
                )}
              </span>
              <button
                type="button"
                onClick={clearAllStreams}
                className="btn-secondary-soft rounded-full px-2 py-0.5 text-[10px]"
              >
                {t("Dismiss", "关闭")}
              </button>
            </div>
          ) : null}

          {streamError ? (
            <div
              className="mb-2 rounded-xl border px-3 py-1.5 text-[var(--accent-danger)]"
              style={{
                backgroundColor: "var(--pastel-rose-bg)",
                borderColor: "var(--pastel-rose-border)",
              }}
            >
              Stream notice: {streamError}
            </div>
          ) : null}

          {cancelMutation.isError ? (
            <div
              role="alert"
              className="mb-2 rounded-xl border px-3 py-1.5 text-[var(--accent-danger)]"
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

          {activeJob?.error ? (
            <div
              data-testid="sse-drawer-job-error"
              role="alert"
              className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-[var(--accent-danger)]"
              style={{
                backgroundColor: "var(--pastel-rose-bg)",
                borderColor: "var(--pastel-rose-border)",
              }}
            >
              <div>
                <span className="font-semibold">{activeJob.error.code}</span>
                <span className="ml-2 text-[var(--text-primary)]">{activeJob.error.message}</span>
                <span className="ml-2 text-[var(--text-muted)]">job_id: {activeJob.job_id}</span>
              </div>
              <button
                type="button"
                data-testid="btn-copy-drawer-job-id"
                aria-label="Copy Job ID"
                onClick={() => {
                  void navigator.clipboard?.writeText(activeJob.job_id).catch(() => {
                    // Clipboard write may be denied in restricted browser contexts
                  });
                  setCopiedJobRef(true);
                  window.setTimeout(() => setCopiedJobRef(false), 1500);
                }}
                className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] text-[var(--text-secondary)]"
              >
                {copiedJobRef ? (
                  <Check className="h-2.5 w-2.5 text-[var(--accent-valid)]" aria-hidden="true" />
                ) : (
                  <Copy className="h-2.5 w-2.5" aria-hidden="true" />
                )}
                <span>{copiedJobRef ? t("Copied", "已复制") : t("Copy", "复制")}</span>
              </button>
            </div>
          ) : null}

          {!activeJobId ? (
            <p className="text-[var(--text-muted)]">
              Submit a baseline, evolution run, or knowledge ingestion job to stream live events.
            </p>
          ) : entries.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              Waiting for SSE frames on job {activeJobId} (status: {connectionStatus})...
            </p>
          ) : (
            <div className="space-y-1">
              {entries.slice(-150).map((entry) => (
                <div key={entry.key} className="flex gap-2 leading-5">
                  <span className="shrink-0 text-[var(--text-muted)]">
                    #{entry.seq ?? "hb"}
                  </span>
                  <span className="shrink-0 font-medium text-[var(--accent-track-a)]">
                    [{entry.eventType}]
                  </span>
                  <span className="break-all text-[var(--text-primary)]">
                    {typeof entry.payload.message === "string"
                      ? entry.payload.message
                      : JSON.stringify(entry.payload)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}
