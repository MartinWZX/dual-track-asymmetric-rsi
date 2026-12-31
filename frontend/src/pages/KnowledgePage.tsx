import React, { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, Search, ShieldCheck, Upload } from "lucide-react";
import { clsx } from "clsx";
import type { TrackId } from "../api/types";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { useSse } from "../state/sseStore";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

const FAILURE_SLICE_TAGS = [
  "oom",
  "latency",
  "quantization",
  "reasoning",
  "augmentation",
  "calibration",
] as const;

const TAG_STYLE_MAP: Record<string, { bg: string; border: string; text: string }> = {
  oom: {
    bg: "var(--pastel-rose-bg)",
    border: "var(--pastel-rose-border)",
    text: "var(--accent-danger)",
  },
  latency: {
    bg: "var(--pastel-amber-bg)",
    border: "var(--pastel-amber-border)",
    text: "var(--accent-track-b)",
  },
  quantization: {
    bg: "var(--pastel-lavender-bg)",
    border: "var(--pastel-lavender-border)",
    text: "var(--accent-cooldown)",
  },
  reasoning: {
    bg: "var(--pastel-sky-bg)",
    border: "var(--pastel-sky-border)",
    text: "var(--accent-track-a)",
  },
  augmentation: {
    bg: "var(--pastel-mint-bg)",
    border: "var(--pastel-mint-border)",
    text: "var(--accent-valid)",
  },
  calibration: {
    bg: "var(--pastel-mint-bg)",
    border: "var(--pastel-mint-border)",
    text: "var(--accent-valid)",
  },
};

export function KnowledgePage(): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { t } = useLocale();
  const { openJobStream } = useSse();
  const queryClient = useQueryClient();

  const [queryInput, setQueryInput] = useState<string>("reasoning");
  const [submittedQuery, setSubmittedQuery] = useState<string>("reasoning");
  const [trackFilter, setTrackFilter] = useState<"" | TrackId>("");

  const [seedDir, setSeedDir] = useState<string>("seed_lineages");
  const [cutoffDate, setCutoffDate] = useState<string>("");
  const cutoffInitializedRef = useRef<boolean>(false);
  const [dropPostCutoff, setDropPostCutoff] = useState<boolean>(true);
  const [mockDelayMs, setMockDelayMs] = useState<number>(0);
  const [lastIngestJobId, setLastIngestJobId] = useState<string | null>(null);
  const [ingestError, setIngestError] = useState<unknown>(null);

  const configQuery = useQuery({
    queryKey: ["system", "config"],
    queryFn: () => apiClient.getConfig(),
    enabled: isUnlocked,
  });

  useEffect(() => {
    if (configQuery.data?.knowledge_cutoff_date && !cutoffInitializedRef.current) {
      cutoffInitializedRef.current = true;
      setCutoffDate(configQuery.data.knowledge_cutoff_date);
    }
  }, [configQuery.data]);

  const statsQuery = useQuery({
    queryKey: ["knowledge", "stats"],
    queryFn: () => apiClient.getKnowledgeStats(),
    enabled: isUnlocked,
  });

  const searchQuery = useQuery({
    queryKey: ["knowledge", "search", submittedQuery, trackFilter],
    queryFn: () =>
      apiClient.searchKnowledge({
        q: submittedQuery,
        ...(trackFilter ? { track_id: trackFilter } : {}),
        limit: 50,
        offset: 0,
      }),
    enabled: isUnlocked,
  });

  const ingestJobQuery = useQuery({
    queryKey: ["jobs", "detail", lastIngestJobId],
    queryFn: () => apiClient.getJob(lastIngestJobId ?? ""),
    enabled: isUnlocked && Boolean(lastIngestJobId),
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "queued" || st === "running" ? 1000 : false;
    },
  });

  useEffect(() => {
    if (ingestJobQuery.data?.status === "succeeded") {
      void queryClient.invalidateQueries({ queryKey: ["knowledge"] });
    }
  }, [ingestJobQuery.data?.status, queryClient]);

  const ingestMutation = useMutation({
    mutationFn: () =>
      apiClient.ingestKnowledge({
        seed_files: [],
        seed_dir: seedDir.trim() || "seed_lineages",
        cutoff_date: cutoffDate.trim() || null,
        drop_post_cutoff: dropPostCutoff,
        mock_delay_ms: mockDelayMs,
      }),
    onSuccess: (created) => {
      setIngestError(null);
      setLastIngestJobId(created.job_id);
      openJobStream(created.job_id, { expandDrawer: true });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => setIngestError(err),
  });

  const stats = statsQuery.data;
  const triplets = searchQuery.data?.triplets ?? [];
  const ingestResult = ingestJobQuery.data?.result_payload;

  const trimmedSeedDir = seedDir.trim();
  const trimmedCutoff = cutoffDate.trim();
  const ingestValidationError: string | null = (() => {
    if (
      trimmedSeedDir.includes("..") ||
      trimmedSeedDir.startsWith("/") ||
      trimmedSeedDir.startsWith("\\") ||
      trimmedSeedDir.includes("\0")
    ) {
      return "Seed directory must be a safe relative path under knowledge/ (no '..' or leading slash).";
    }
    if (trimmedCutoff.length > 0) {
      const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmedCutoff);
      if (!m) {
        return "Cutoff date must follow YYYY-MM-DD format (or remain empty to use system default).";
      }
      const year = Number(m[1]);
      const month = Number(m[2]);
      const day = Number(m[3]);
      const probe = new Date(Date.UTC(year, month - 1, day));
      if (
        probe.getUTCFullYear() !== year ||
        probe.getUTCMonth() + 1 !== month ||
        probe.getUTCDate() !== day
      ) {
        return "Cutoff date is not a valid calendar date.";
      }
    }
    return null;
  })();

  return (
    <div data-testid="page-knowledge" className="space-y-4">
      {statsQuery.error ? (
        <ErrorBanner error={statsQuery.error} title="Failed to Load Knowledge Stats" />
      ) : null}
      {searchQuery.error ? (
        <ErrorBanner error={searchQuery.error} title="Knowledge Search Failed" />
      ) : null}
      {/* Stats Summary + Ingest Seed Lineages */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section
          className="surface-card flex flex-col justify-between space-y-4 p-5 lg:col-span-5"
          data-testid="knowledge-stats-card"
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div
                className="icon-orb h-9 w-9 text-white"
                style={{ background: "linear-gradient(135deg, #60a5fa 0%, #2563eb 100%)" }}
              >
                <Database className="h-4 w-4" aria-hidden="true" />
              </div>
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                {t("FTS5 Knowledge Store", "FTS5 演进谱系知识库")}
              </h2>
            </div>
            <StatusBadge
              value={stats?.db_exists ? "INDEXED" : "EMPTY"}
              variant={stats?.db_exists ? "valid" : "cooldown"}
            />
          </div>

          <div className="grid grid-cols-2 gap-3 font-mono-tech text-xs">
            <div className="surface-inset p-3.5">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t("Total Triplets", "三元组总数")}
              </div>
              <div className="mt-1 text-2xl font-bold text-[var(--text-primary)]">
                {stats?.total_triplets ?? 0}
              </div>
            </div>
            <div className="surface-inset p-3.5">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t("Latest Published", "最新文献日期")}
              </div>
              <div className="mt-1.5 text-sm font-semibold text-[var(--text-primary)]">
                {stats?.latest_published_date ?? "—"}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(stats?.triplets_by_track ?? {}).map(([tid, count]) => (
              <StatusBadge key={tid} value={`${tid}: ${count}`} />
            ))}
          </div>
        </section>

        <section
          className="surface-card space-y-3.5 p-5 lg:col-span-7"
          data-testid="knowledge-ingest-form"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                {t(
                  "Ingest Seed Lineages (Temporal Cutoff Sanitizer)",
                  "导入演进谱系种子（时序截断防泄漏清洗）"
                )}
              </h2>
            </div>
            <StatusBadge
              value={`System cutoff: ${configQuery.data?.knowledge_cutoff_date ?? "—"}`}
              variant="neutral"
            />
          </div>

          {ingestError ? <ErrorBanner error={ingestError} title="Ingest Request Rejected" /> : null}
          {ingestValidationError ? (
            <div
              data-testid="ingest-validation-error"
              role="alert"
              className="rounded-xl border px-3 py-2 text-xs text-[var(--accent-danger)]"
              style={{
                backgroundColor: "var(--pastel-rose-bg)",
                borderColor: "var(--pastel-rose-border)",
              }}
            >
              {ingestValidationError}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
            <div>
              <label className="mb-1.5 block font-medium text-[var(--text-secondary)]">
                {t("Subdir under knowledge/", "knowledge/ 子目录")}
              </label>
              <input
                type="text"
                data-testid="ingest-seed-dir-input"
                aria-label="Seed Directory under knowledge"
                value={seedDir}
                onChange={(e) => setSeedDir(e.target.value)}
                className="ui-input w-full px-3 py-2 font-mono-tech"
              />
            </div>
            <div>
              <label className="mb-1.5 block font-medium text-[var(--text-secondary)]">
                {t("Cutoff Date", "截断日期")}
              </label>
              <input
                type="text"
                data-testid="ingest-cutoff-input"
                aria-label="Temporal Cutoff Date"
                value={cutoffDate}
                onChange={(e) => setCutoffDate(e.target.value)}
                placeholder="YYYY-MM-DD"
                className="ui-input w-full px-3 py-2 font-mono-tech"
              />
            </div>
            <div>
              <label className="mb-1.5 block font-medium text-[var(--text-secondary)]">
                {t("Mock Delay (ms)", "模拟延迟 (ms)")}
              </label>
              <input
                type="number"
                data-testid="ingest-mock-delay"
                aria-label="Ingest Mock Delay"
                min={0}
                max={2000}
                value={mockDelayMs}
                onChange={(e) =>
                  setMockDelayMs(Math.max(0, Math.min(2000, Number(e.target.value) || 0)))
                }
                className="ui-input w-full px-3 py-2 font-mono-tech"
              />
            </div>
          </div>

          <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              data-testid="checkbox-drop-post-cutoff"
              aria-label="Drop Post-Cutoff Nodes Instead of Rejecting"
              checked={dropPostCutoff}
              onChange={(e) => setDropPostCutoff(e.target.checked)}
              className="h-3.5 w-3.5 accent-[#2563eb]"
            />
            <span>drop_post_cutoff ({t("quarantine future-dated entries", "隔离超期条目")})</span>
          </label>

          <button
            type="button"
            data-testid="btn-knowledge-ingest"
            aria-label="Ingest Seed Lineages"
            disabled={ingestMutation.isPending || Boolean(ingestValidationError)}
            onClick={() => ingestMutation.mutate()}
            className="btn-primary-soft flex w-full items-center justify-center gap-2 px-4 py-2.5 text-xs font-semibold"
          >
            <Upload className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {ingestMutation.isPending
                ? t("Enqueuing...", "正在入队...")
                : t("Ingest Seed Lineages", "导入谱系知识")}
            </span>
          </button>

          {ingestJobQuery.data ? (
            <div
              data-testid="ingest-quarantine-banner"
              className="surface-inset flex flex-wrap items-center justify-between gap-2 px-3 py-2 font-mono-tech text-xs"
            >
              <div className="flex items-center gap-2">
                <ShieldCheck
                  className={
                    ingestJobQuery.data.status === "failed"
                      ? "h-4 w-4 text-[var(--accent-danger)]"
                      : "h-4 w-4 text-[var(--accent-valid)]"
                  }
                  aria-hidden="true"
                />
                <span
                  className={
                    ingestJobQuery.data.status === "failed"
                      ? "text-[var(--accent-danger)]"
                      : undefined
                  }
                >
                  Job {ingestJobQuery.data.job_id.slice(0, 8)} · {ingestJobQuery.data.status}
                  {ingestJobQuery.data.status === "failed" && ingestJobQuery.data.error?.message
                    ? ` · ${ingestJobQuery.data.error.message}`
                    : ""}
                </span>
              </div>
              {ingestResult ? (
                <div className="text-[var(--text-primary)]">
                  ingested_nodes={String(ingestResult.ingested_nodes ?? 0)} · ingested_triplets=
                  {String(ingestResult.ingested_triplets ?? 0)} · quarantined_post_cutoff_count=
                  <span className="font-bold text-[var(--accent-track-b)]">
                    {String(ingestResult.quarantined_post_cutoff_count ?? 0)}
                  </span>
                </div>
              ) : null}
            </div>
          ) : null}
        </section>
      </div>

      {/* Search Bar & Colorful Slice Tags */}
      <section className="surface-card space-y-3 p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setSubmittedQuery(queryInput.trim());
          }}
          className="flex flex-wrap gap-2.5"
        >
          <div className="relative min-w-[220px] flex-1">
            <Search
              className="pointer-events-none absolute top-2.5 left-3.5 h-4 w-4 text-[var(--text-muted)]"
              aria-hidden="true"
            />
            <input
              type="text"
              data-testid="knowledge-search-input"
              aria-label="Search FTS5 Knowledge Triplets"
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder={t(
                "Search problem slices, mechanisms, or tradeoffs...",
                "搜索问题切片、改进机制或权衡..."
              )}
              className="ui-input w-full rounded-full py-2 pr-4 pl-10 font-mono-tech text-xs"
            />
          </div>

          <select
            data-testid="knowledge-track-filter"
            aria-label="Filter Knowledge by Track"
            value={trackFilter}
            onChange={(e) => setTrackFilter(e.target.value as "" | TrackId)}
            className="ui-input rounded-full px-3.5 py-2 font-mono-tech text-xs"
          >
            <option value="">All Tracks</option>
            <option value="track_a">track_a</option>
            <option value="track_b">track_b</option>
          </select>

          <button
            type="submit"
            data-testid="btn-knowledge-search"
            aria-label="Execute FTS5 Search"
            className="btn-secondary-soft rounded-full px-4 py-2 text-xs font-semibold"
          >
            {t("Search FTS5", "检索")}
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="mr-1 text-[var(--text-muted)]">
            {t("Failure slice tags:", "失败切片标签:")}
          </span>
          {FAILURE_SLICE_TAGS.map((tag) => {
            const st = TAG_STYLE_MAP[tag];
            const active = submittedQuery === tag;
            return (
              <button
                key={tag}
                type="button"
                data-testid={`knowledge-tag-${tag}`}
                aria-label={`Filter by failure slice ${tag}`}
                onClick={() => {
                  setQueryInput(tag);
                  setSubmittedQuery(tag);
                }}
                style={
                  active
                    ? undefined
                    : st
                      ? { backgroundColor: st.bg, borderColor: st.border, color: st.text }
                      : undefined
                }
                className={clsx(
                  "status-badge-3d rounded-full border px-2.5 py-0.5 font-mono-tech font-medium transition hover:-translate-y-0.5 hover:opacity-95",
                  active && "btn-primary-soft border-transparent px-3 py-0.5 text-white"
                )}
              >
                {tag}
              </button>
            );
          })}
        </div>
      </section>

      {/* Search Results */}
      {searchQuery.isLoading ? (
        <LoadingState label="Querying SQLite FTS5 knowledge triplets..." />
      ) : searchQuery.error ? (
        <ErrorBanner error={searchQuery.error} title="Knowledge Search Failed" />
      ) : triplets.length === 0 ? (
        <div className="surface-card p-6">
          <EmptyState
            title={t("No Matching Evolution-Diff Triplets", "未找到匹配的演进三元组")}
            description={t(
              "Ingest seed lineages or search a broader failure-slice keyword.",
              "请先导入谱系种子，或尝试更宽泛的失败切片关键词。"
            )}
          />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2" data-testid="knowledge-triplet-list">
          {triplets.map((tr) => (
            <article key={tr.triplet_id} className="surface-card card-3d-hover space-y-2.5 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusBadge value={tr.track_id} />
                  <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                    {tr.axis_hint}
                  </span>
                </div>
                <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                  {tr.published_date}
                </span>
              </div>
              <div className="rounded-lg bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech text-[11px] text-[var(--accent-track-a)]">
                {tr.parent_node_id} -&gt; {tr.child_node_id}
              </div>
              <div>
                <span className="font-semibold text-[var(--text-secondary)]">Slice: </span>
                <span className="text-[var(--text-primary)]">{tr.problem_slice}</span>
              </div>
              <div>
                <span className="font-semibold text-[var(--text-secondary)]">Delta: </span>
                <span className="text-[var(--text-primary)]">{tr.mechanism_delta}</span>
              </div>
              <div>
                <span className="font-semibold text-[var(--text-secondary)]">Tradeoff: </span>
                <span className="text-[var(--text-muted)]">{tr.expected_tradeoff}</span>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
