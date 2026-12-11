import React, { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, Search, ShieldCheck, Upload } from "lucide-react";
import type { TrackId } from "../api/types";
import { useAuth } from "../state/auth";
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

export function KnowledgePage(): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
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
    if (trimmedCutoff.length > 0 && !/^\d{4}-\d{2}-\d{2}$/.test(trimmedCutoff)) {
      return "Cutoff date must follow YYYY-MM-DD format (or remain empty to use system default).";
    }
    return null;
  })();

  return (
    <div data-testid="page-knowledge" className="space-y-5">
      {/* Stats Summary + Ingest Seed Lineages */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section className="surface-card space-y-3 p-4 lg:col-span-5" data-testid="knowledge-stats-card">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-[var(--accent-track-a)]" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                FTS5 Knowledge Store
              </h2>
            </div>
            <StatusBadge
              value={stats?.db_exists ? "INDEXED" : "EMPTY"}
              variant={stats?.db_exists ? "valid" : "neutral"}
            />
          </div>

          <div className="grid grid-cols-2 gap-2 font-mono-tech text-xs">
            <div className="surface-inset p-2.5">
              <div className="text-[10px] text-[var(--text-muted)]">Total Triplets</div>
              <div className="text-lg font-bold">{stats?.total_triplets ?? 0}</div>
            </div>
            <div className="surface-inset p-2.5">
              <div className="text-[10px] text-[var(--text-muted)]">Latest Published</div>
              <div className="text-sm font-semibold">{stats?.latest_published_date ?? "—"}</div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(stats?.triplets_by_track ?? {}).map(([tid, count]) => (
              <StatusBadge key={tid} value={`${tid}: ${count}`} />
            ))}
          </div>
        </section>

        <section
          className="surface-card space-y-3 p-4 lg:col-span-7"
          data-testid="knowledge-ingest-form"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Ingest Seed Lineages (Temporal Cutoff Sanitizer)
            </h2>
            <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
              System cutoff: {configQuery.data?.knowledge_cutoff_date ?? "—"}
            </span>
          </div>

          {ingestError ? <ErrorBanner error={ingestError} title="Ingest Request Rejected" /> : null}
          {ingestValidationError ? (
            <div
              data-testid="ingest-validation-error"
              role="alert"
              className="rounded border border-[var(--accent-danger)]/50 bg-[var(--accent-danger)]/10 px-2.5 py-1.5 text-xs text-[var(--accent-danger)]"
            >
              {ingestValidationError}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[var(--text-secondary)]">
                Subdir under knowledge/
              </label>
              <input
                type="text"
                data-testid="ingest-seed-dir-input"
                aria-label="Seed Directory under knowledge"
                value={seedDir}
                onChange={(e) => setSeedDir(e.target.value)}
                className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech"
              />
            </div>
            <div>
              <label className="mb-1 block text-[var(--text-secondary)]">Cutoff Date</label>
              <input
                type="text"
                data-testid="ingest-cutoff-input"
                aria-label="Temporal Cutoff Date"
                value={cutoffDate}
                onChange={(e) => setCutoffDate(e.target.value)}
                placeholder="YYYY-MM-DD"
                className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech"
              />
            </div>
            <div>
              <label className="mb-1 block text-[var(--text-secondary)]">Mock Delay (ms)</label>
              <input
                type="number"
                data-testid="ingest-mock-delay"
                aria-label="Ingest Mock Delay"
                min={0}
                max={2000}
                value={mockDelayMs}
                onChange={(e) => setMockDelayMs(Math.max(0, Math.min(2000, Number(e.target.value) || 0)))}
                className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-[var(--text-secondary)]">
              <input
                type="checkbox"
                data-testid="checkbox-drop-post-cutoff"
                aria-label="Drop Post-Cutoff Nodes Instead of Rejecting"
                checked={dropPostCutoff}
                onChange={(e) => setDropPostCutoff(e.target.checked)}
                className="h-3.5 w-3.5 accent-[#38BDF8]"
              />
              <span>drop_post_cutoff (quarantine future-dated entries)</span>
            </label>

            <button
              type="button"
              data-testid="btn-knowledge-ingest"
              aria-label="Ingest Seed Lineages"
              disabled={ingestMutation.isPending || Boolean(ingestValidationError)}
              onClick={() => ingestMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded bg-[#38BDF8] px-3 py-1.5 text-xs font-semibold text-[#090B10] hover:opacity-90 disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{ingestMutation.isPending ? "Enqueuing..." : "Ingest Seed Lineages"}</span>
            </button>
          </div>

          {ingestJobQuery.data ? (
            <div
              data-testid="ingest-quarantine-banner"
              className="surface-inset flex flex-wrap items-center justify-between gap-2 p-2.5 font-mono-tech text-xs"
            >
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-[var(--accent-valid)]" aria-hidden="true" />
                <span>
                  Job {ingestJobQuery.data.job_id.slice(0, 8)} · {ingestJobQuery.data.status}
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

      {/* Search Bar & Quick Failure-Slice Tags */}
      <section className="surface-card space-y-3 p-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setSubmittedQuery(queryInput.trim());
          }}
          className="flex flex-wrap gap-2"
        >
          <div className="relative min-w-[220px] flex-1">
            <Search
              className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-[var(--text-muted)]"
              aria-hidden="true"
            />
            <input
              type="text"
              data-testid="knowledge-search-input"
              aria-label="Search FTS5 Knowledge Triplets"
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder="Search problem slices, mechanisms, or tradeoffs..."
              className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] py-1.5 pr-3 pl-9 font-mono-tech text-xs"
            />
          </div>

          <select
            data-testid="knowledge-track-filter"
            aria-label="Filter Knowledge by Track"
            value={trackFilter}
            onChange={(e) => setTrackFilter(e.target.value as "" | TrackId)}
            className="rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech text-xs"
          >
            <option value="">All Tracks</option>
            <option value="track_a">track_a</option>
            <option value="track_b">track_b</option>
          </select>

          <button
            type="submit"
            data-testid="btn-knowledge-search"
            aria-label="Execute FTS5 Search"
            className="rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-3 py-1.5 text-xs font-semibold hover:bg-[var(--bg-surface-3)]"
          >
            Search FTS5
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-[var(--text-muted)]">Failure slice tags:</span>
          {FAILURE_SLICE_TAGS.map((tag) => (
            <button
              key={tag}
              type="button"
              data-testid={`knowledge-tag-${tag}`}
              aria-label={`Filter by failure slice ${tag}`}
              onClick={() => {
                setQueryInput(tag);
                setSubmittedQuery(tag);
              }}
              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-0.5 font-mono-tech text-[var(--text-secondary)] hover:border-[var(--accent-track-a)] hover:text-[var(--text-primary)]"
            >
              {tag}
            </button>
          ))}
        </div>
      </section>

      {/* Search Results */}
      {searchQuery.isLoading ? (
        <LoadingState label="Querying SQLite FTS5 knowledge triplets..." />
      ) : searchQuery.error ? (
        <ErrorBanner error={searchQuery.error} title="Knowledge Search Failed" />
      ) : triplets.length === 0 ? (
        <EmptyState
          title="No Matching Evolution-Diff Triplets"
          description="Ingest seed lineages or search a broader failure-slice keyword."
        />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2" data-testid="knowledge-triplet-list">
          {triplets.map((t) => (
            <article key={t.triplet_id} className="surface-card space-y-2 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusBadge value={t.track_id} />
                  <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                    {t.axis_hint}
                  </span>
                </div>
                <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                  {t.published_date}
                </span>
              </div>
              <div className="font-mono-tech text-[11px] text-[var(--accent-track-a)]">
                {t.parent_node_id} -&gt; {t.child_node_id}
              </div>
              <div>
                <span className="font-semibold text-[var(--text-secondary)]">Slice: </span>
                <span className="text-[var(--text-primary)]">{t.problem_slice}</span>
              </div>
              <div>
                <span className="font-semibold text-[var(--text-secondary)]">Delta: </span>
                <span className="text-[var(--text-primary)]">{t.mechanism_delta}</span>
              </div>
              <div>
                <span className="font-semibold text-[var(--text-secondary)]">Tradeoff: </span>
                <span className="text-[var(--text-muted)]">{t.expected_tradeoff}</span>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
