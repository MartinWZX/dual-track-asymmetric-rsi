import React from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Cpu, Database, GitBranch, Layers } from "lucide-react";
import { useAuth } from "../state/auth";
import { useSse } from "../state/sseStore";
import type { AppRoute } from "../components/AppShell";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

export function OverviewPage({
  onNavigate,
}: {
  onNavigate: (route: AppRoute, options?: { jobId?: string }) => void;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { openJobStream } = useSse();

  const configQuery = useQuery({
    queryKey: ["system", "config"],
    queryFn: () => apiClient.getConfig(),
    enabled: isUnlocked,
  });
  const envQuery = useQuery({
    queryKey: ["system", "env"],
    queryFn: () => apiClient.getEnvStatus(),
    enabled: isUnlocked,
  });
  const knowledgeQuery = useQuery({
    queryKey: ["knowledge", "stats"],
    queryFn: () => apiClient.getKnowledgeStats(),
    enabled: isUnlocked,
  });
  const experimentsQuery = useQuery({
    queryKey: ["ledger", "experiments", "overview"],
    queryFn: () => apiClient.listExperiments({ limit: 1, offset: 0 }),
    enabled: isUnlocked,
  });
  const paretoQuery = useQuery({
    queryKey: ["ledger", "pareto", "overview"],
    queryFn: () => apiClient.getParetoDashboard(),
    enabled: isUnlocked,
  });
  const metaQuery = useQuery({
    queryKey: ["meta", "state"],
    queryFn: () => apiClient.getMetaState(),
    enabled: isUnlocked,
  });
  const jobsQuery = useQuery({
    queryKey: ["jobs", "recent"],
    queryFn: () => apiClient.listJobs({ limit: 5, offset: 0 }),
    enabled: isUnlocked,
  });
  const tracksQuery = useQuery({
    queryKey: ["tracks", "list"],
    queryFn: () => apiClient.getTracks(),
    enabled: isUnlocked,
  });

  if (configQuery.isLoading || metaQuery.isLoading) {
    return <LoadingState label="Loading system telemetry and loop posture..." />;
  }

  const firstError =
    configQuery.error ??
    envQuery.error ??
    knowledgeQuery.error ??
    experimentsQuery.error ??
    paretoQuery.error ??
    metaQuery.error ??
    jobsQuery.error ??
    tracksQuery.error;

  if (firstError && !configQuery.data) {
    return <ErrorBanner error={firstError} title="Failed to Load Observatory Overview" />;
  }

  const cfg = configQuery.data;
  const envStatus = envQuery.data;
  const kStats = knowledgeQuery.data;
  const expTotal = experimentsQuery.data?.total ?? 0;
  const paretoGroups = paretoQuery.data?.groups ?? [];
  const frontierCount = paretoGroups.reduce((acc, grp) => acc + grp.frontier_experiments.length, 0);
  const recentJobs = jobsQuery.data?.items ?? [];
  const totalJobs = jobsQuery.data?.total ?? 0;
  const activeJobsCount = recentJobs.filter((j) => j.status === "queued" || j.status === "running").length;
  const states = metaQuery.data?.states;
  const tracks = tracksQuery.data?.tracks ?? [];

  return (
    <div data-testid="page-overview" className="space-y-6">
      {firstError ? <ErrorBanner error={firstError} title="Partial Telemetry Warning" /> : null}

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="surface-card p-4" data-testid="kpi-knowledge">
          <div className="flex items-center justify-between text-xs text-[var(--text-secondary)]">
            <span>Knowledge Triplets</span>
            <Database className="h-4 w-4 text-[var(--accent-track-a)]" aria-hidden="true" />
          </div>
          <div className="mt-2 font-mono-tech text-2xl font-bold text-[var(--text-primary)]">
            {kStats?.total_triplets ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-[var(--text-muted)]">
            {kStats?.db_exists
              ? `Latest date: ${kStats.latest_published_date ?? "none"}`
              : "FTS5 store uninitialized"}
          </div>
        </div>

        <div className="surface-card p-4" data-testid="kpi-experiments">
          <div className="flex items-center justify-between text-xs text-[var(--text-secondary)]">
            <span>Experiments / Frontier</span>
            <Layers className="h-4 w-4 text-[var(--accent-valid)]" aria-hidden="true" />
          </div>
          <div className="mt-2 font-mono-tech text-2xl font-bold text-[var(--text-primary)]">
            {expTotal} <span className="text-base text-[var(--accent-valid)]">/ {frontierCount}</span>
          </div>
          <div className="mt-1 text-[11px] text-[var(--text-muted)]">
            Across {paretoGroups.length} track-benchmark pairs
          </div>
        </div>

        <div className="surface-card p-4" data-testid="kpi-meta-fsm">
          <div className="flex items-center justify-between text-xs text-[var(--text-secondary)]">
            <span>Outer Meta FSM</span>
            <GitBranch className="h-4 w-4 text-[var(--accent-cooldown)]" aria-hidden="true" />
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <StatusBadge value={`A:${states?.track_a?.status ?? "IDLE"}`} />
            <StatusBadge value={`B:${states?.track_b?.status ?? "IDLE"}`} />
          </div>
          <div className="mt-2 text-[11px] text-[var(--text-muted)]">
            Cooldown A:{states?.track_a?.cooldown_remaining ?? 0} · B:
            {states?.track_b?.cooldown_remaining ?? 0}
          </div>
        </div>

        <div className="surface-card p-4" data-testid="kpi-jobs">
          <div className="flex items-center justify-between text-xs text-[var(--text-secondary)]">
            <span>Control Plane Jobs</span>
            <Cpu className="h-4 w-4 text-[var(--accent-track-b)]" aria-hidden="true" />
          </div>
          <div className="mt-2 font-mono-tech text-2xl font-bold text-[var(--text-primary)]">
            {totalJobs}
          </div>
          <div className="mt-1 text-[11px] text-[var(--text-muted)]">
            Active queued/running (recent slice): {activeJobsCount}
          </div>
        </div>
      </div>

      {/* L1-L4 Four-Loop Matrix */}
      <section className="surface-card p-4" data-testid="four-loop-matrix">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              L1–L4 Four-Loop Live Matrix
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Derived directly from live Knowledge, Ledger, Tracks, Meta FSM, and Jobs endpoints.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              data-testid="quick-nav-tracks"
              aria-label="Open Tracks Studio"
              onClick={() => onNavigate("tracks")}
              className="inline-flex items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1 text-xs font-medium hover:bg-[var(--bg-surface-3)]"
            >
              <span>Tracks Studio</span>
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </button>
            <button
              type="button"
              data-testid="quick-nav-pareto"
              aria-label="Open Pareto and Ledger"
              onClick={() => onNavigate("pareto")}
              className="inline-flex items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1 text-xs font-medium hover:bg-[var(--bg-surface-3)]"
            >
              <span>Pareto & Ledger</span>
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </button>
            <button
              type="button"
              data-testid="quick-nav-meta"
              aria-label="Open Meta and Harness"
              onClick={() => onNavigate("meta")}
              className="inline-flex items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1 text-xs font-medium hover:bg-[var(--bg-surface-3)]"
            >
              <span>Meta & Harness</span>
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          <div className="surface-inset p-3">
            <div className="text-[11px] font-semibold uppercase text-[var(--accent-track-a)]">
              Loop 1 · Knowledge Sanitizer
            </div>
            <div className="mt-1 font-mono-tech text-xs text-[var(--text-primary)]">
              Cutoff: {cfg?.knowledge_cutoff_date ?? "—"}
            </div>
            <div className="mt-1 text-xs text-[var(--text-secondary)]">
              Indexed: {kStats?.total_triplets ?? 0} triplets (A:
              {kStats?.triplets_by_track?.track_a ?? 0}, B:{kStats?.triplets_by_track?.track_b ?? 0})
            </div>
          </div>

          <div className="surface-inset p-3">
            <div className="text-[11px] font-semibold uppercase text-[var(--accent-track-b)]">
              Loop 2 · Alternating Axis Evolution
            </div>
            <div className="mt-1 font-mono-tech text-xs text-[var(--text-primary)]">
              Tracks registered: {tracks.length}
            </div>
            <div className="mt-1 text-xs text-[var(--text-secondary)]">
              Axes: {tracks.map((t) => `${t.spec.track_id}(${t.schedule.axes.length})`).join(" · ") || "—"}
            </div>
          </div>

          <div className="surface-inset p-3">
            <div className="text-[11px] font-semibold uppercase text-[var(--accent-valid)]">
              Loop 3 · Pareto & Sandbox Gate
            </div>
            <div className="mt-1 font-mono-tech text-xs text-[var(--text-primary)]">
              Sandbox: {cfg?.sandbox_mode ?? "—"}
            </div>
            <div className="mt-1 text-xs text-[var(--text-secondary)]">
              Frontier sets: {frontierCount} non-dominated candidates
            </div>
          </div>

          <div className="surface-inset p-3">
            <div className="text-[11px] font-semibold uppercase text-[var(--accent-cooldown)]">
              Loop 4 · OLS Meta-Evolver
            </div>
            <div className="mt-1 font-mono-tech text-xs text-[var(--text-primary)]">
              min_trials={cfg?.min_trials ?? "—"} · eps={cfg?.slope_epsilon ?? "—"}
            </div>
            <div className="mt-1 text-xs text-[var(--text-secondary)]">
              Rollbacks max={cfg?.max_consecutive_rollbacks ?? "—"} · cooldown={cfg?.cooldown_cycles ?? "—"}
            </div>
          </div>
        </div>
      </section>

      {/* Config Posture + Recent Jobs */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="surface-card p-4" data-testid="overview-config-posture">
          <h2 className="mb-3 text-sm font-semibold text-[var(--text-primary)]">
            Redacted Runtime Config & Pricing Posture
          </h2>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="surface-inset p-2">
              <div className="text-[var(--text-muted)]">Profile / Sandbox</div>
              <div className="font-mono-tech font-medium text-[var(--text-primary)]">
                {cfg?.runtime_profile} / {cfg?.sandbox_mode}
              </div>
            </div>
            <div className="surface-inset p-2">
              <div className="text-[var(--text-muted)]">Active Provider / Agent</div>
              <div className="font-mono-tech font-medium text-[var(--text-primary)]">
                {envStatus?.provider ?? "—"} / {envStatus?.local_cli_agent ?? "—"}
              </div>
            </div>
            <div className="surface-inset p-2">
              <div className="text-[var(--text-muted)]">Daily / Run Cap</div>
              <div className="font-mono-tech font-medium text-[var(--text-primary)]">
                ${cfg?.daily_budget_usd?.toFixed(2) ?? "—"} / $
                {cfg?.run_budget_usd?.toFixed(2) ?? "—"}
              </div>
            </div>
            <div className="surface-inset p-2">
              <div className="text-[var(--text-muted)]">Credentials Configured (Boolean)</div>
              <div className="mt-0.5 flex flex-wrap gap-1 font-mono-tech text-[10px]">
                <StatusBadge
                  value={`OAI:${envStatus?.openai_api_key_configured ? "YES" : "NO"}`}
                  variant={envStatus?.openai_api_key_configured ? "valid" : "neutral"}
                />
                <StatusBadge
                  value={`ANT:${envStatus?.anthropic_api_key_configured ? "YES" : "NO"}`}
                  variant={envStatus?.anthropic_api_key_configured ? "valid" : "neutral"}
                />
              </div>
            </div>
          </div>

          {cfg ? (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-1.5 pr-2">Model</th>
                    <th className="py-1.5 pr-2">Provider</th>
                    <th className="py-1.5 pr-2 text-right">In / 1M</th>
                    <th className="py-1.5 text-right">Out / 1M</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
                  {Object.entries(cfg.available_models).map(([modelName, pricing]) => (
                    <tr key={modelName}>
                      <td className="py-1.5 pr-2 text-[var(--text-primary)]">{modelName}</td>
                      <td className="py-1.5 pr-2 text-[var(--text-secondary)]">{pricing.provider}</td>
                      <td className="py-1.5 pr-2 text-right">
                        ${pricing.input_usd_per_1m_tokens.toFixed(2)}
                      </td>
                      <td className="py-1.5 text-right">
                        ${pricing.output_usd_per_1m_tokens.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>

        <section className="surface-card p-4" data-testid="overview-recent-jobs">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">Recent 5 Jobs</h2>
            <button
              type="button"
              data-testid="overview-view-all-jobs"
              aria-label="View All Jobs"
              onClick={() => onNavigate("jobs")}
              className="text-xs text-[var(--accent-track-a)] hover:underline"
            >
              Open Jobs & Stream
            </button>
          </div>

          {recentJobs.length === 0 ? (
            <EmptyState
              title="No Jobs Recorded Yet"
              description="Launch a baseline, evolution run, or knowledge ingestion job to observe live progress."
            />
          ) : (
            <div className="space-y-2">
              {recentJobs.map((job) => (
                <div
                  key={job.job_id}
                  className="surface-inset flex items-center justify-between gap-2 p-2.5 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-mono-tech font-medium text-[var(--text-primary)]">
                        {job.kind}
                      </span>
                      {job.track_id ? <StatusBadge value={job.track_id} /> : null}
                      <StatusBadge value={job.status} />
                    </div>
                    <div className="mt-0.5 truncate font-mono-tech text-[11px] text-[var(--text-muted)]">
                      {job.job_id} · {job.progress_message || job.created_utc}
                    </div>
                  </div>

                  <button
                    type="button"
                    data-testid={`overview-stream-job-${job.job_id}`}
                    aria-label={`Inspect Job ${job.job_id}`}
                    onClick={() => {
                      openJobStream(job.job_id);
                      onNavigate("jobs", { jobId: job.job_id });
                    }}
                    className="inline-flex shrink-0 items-center gap-1 rounded border border-[var(--border-strong)] px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
                  >
                    <CheckCircle2 className="h-3 w-3 text-[var(--accent-track-a)]" aria-hidden="true" />
                    <span>Inspect</span>
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
