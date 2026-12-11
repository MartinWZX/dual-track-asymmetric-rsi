import React, { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronDown, ChevronRight, Play, ShieldAlert, Zap } from "lucide-react";
import { clsx } from "clsx";
import { RsiApiClientError } from "../api/client";
import type { TrackId, TrackRunRequest } from "../api/types";
import { useAuth } from "../state/auth";
import { useSse } from "../state/sseStore";
import type { AppRoute } from "../components/AppShell";
import { LiveDangerModal } from "../components/LiveDangerModal";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

export function TracksStudioPage({
  onNavigate,
}: {
  onNavigate: (route: AppRoute, options?: { jobId?: string }) => void;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { openJobStream } = useSse();
  const queryClient = useQueryClient();

  const [selectedTrack, setSelectedTrack] = useState<TrackId>("track_a");
  const [selectedBenchmark, setSelectedBenchmark] = useState<string>("");
  const [isMock, setIsMock] = useState<boolean>(true);
  const [liveConfirmed, setLiveConfirmed] = useState<boolean>(false);
  const [liveBudgetUsd, setLiveBudgetUsd] = useState<number>(1.0);
  const [isDangerModalOpen, setIsDangerModalOpen] = useState<boolean>(false);

  const [rounds, setRounds] = useState<number>(1);
  const [islandId, setIslandId] = useState<string>("island-0");
  const [provider, setProvider] = useState<NonNullable<TrackRunRequest["provider"]>>("openai");
  const [cliAgent, setCliAgent] = useState<string>("agy");
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [mockDelayMs, setMockDelayMs] = useState<number>(0);
  const [showDiagnostics, setShowDiagnostics] = useState<boolean>(false);
  const [conflictInfo, setConflictInfo] = useState<{
    activeJobId: string;
    lockKey: string;
    message: string;
  } | null>(null);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const configQuery = useQuery({
    queryKey: ["system", "config"],
    queryFn: () => apiClient.getConfig(),
    enabled: isUnlocked,
  });

  const detailQuery = useQuery({
    queryKey: ["tracks", "detail", selectedTrack],
    queryFn: () => apiClient.getTrackDetail(selectedTrack),
    enabled: isUnlocked,
  });

  const paretoQuery = useQuery({
    queryKey: ["ledger", "pareto", selectedTrack],
    queryFn: () => apiClient.getParetoDashboard({ track_id: selectedTrack }),
    enabled: isUnlocked,
  });

  useEffect(() => {
    const benches = detailQuery.data?.benchmarks ?? [];
    if (benches.length > 0 && !benches.some((b) => b.benchmark_id === selectedBenchmark)) {
      setSelectedBenchmark(benches[0]?.benchmark_id ?? "");
    }
  }, [detailQuery.data, selectedBenchmark]);

  useEffect(() => {
    const agents = configQuery.data?.local_cli_agents ?? [];
    if (agents.length > 0 && !agents.includes(cliAgent)) {
      setCliAgent(agents[0] ?? "agy");
    }
  }, [configQuery.data, cliAgent]);

  function handleJobSuccess(jobId: string): void {
    setConflictInfo(null);
    setSubmitError(null);
    openJobStream(jobId, { expandDrawer: true });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  }

  function handleJobError(err: unknown): void {
    if (err instanceof RsiApiClientError && err.status === 409 && err.code === "JOB_CONFLICT") {
      setConflictInfo({
        activeJobId: String(err.details.active_job_id ?? ""),
        lockKey: String(err.details.lock_key ?? ""),
        message: err.message,
      });
      setSubmitError(null);
      return;
    }
    setConflictInfo(null);
    setSubmitError(err);
  }

  const baselineMutation = useMutation({
    mutationFn: () =>
      apiClient.runTrackBaseline(selectedTrack, {
        benchmark_id: selectedBenchmark,
        mock: isMock,
        confirm_live: !isMock && liveConfirmed,
        run_budget_usd: !isMock ? liveBudgetUsd : 0,
        mock_delay_ms: isMock ? mockDelayMs : 0,
      }),
    onSuccess: (res) => handleJobSuccess(res.job_id),
    onError: handleJobError,
  });

  const runMutation = useMutation({
    mutationFn: () =>
      apiClient.runTrackEvolution(selectedTrack, {
        benchmark_id: selectedBenchmark,
        rounds,
        island_id: islandId.trim() || "island-0",
        mock: isMock,
        provider: isMock ? "mock" : provider,
        cli_agent: !isMock && provider === "local_cli" ? cliAgent : null,
        model: !isMock && selectedModel ? selectedModel : null,
        confirm_live: !isMock && liveConfirmed,
        run_budget_usd: !isMock ? liveBudgetUsd : 0,
        mock_delay_ms: isMock ? mockDelayMs : 0,
      }),
    onSuccess: (res) => handleJobSuccess(res.job_id),
    onError: handleJobError,
  });

  if (detailQuery.isLoading) {
    return <LoadingState label={`Loading ${selectedTrack} metadata and schedules...`} />;
  }

  if (detailQuery.error) {
    return <ErrorBanner error={detailQuery.error} title="Failed to Load Track Metadata" />;
  }

  const detail = detailQuery.data;
  if (!detail) {
    return (
      <EmptyState
        title="No Track Metadata Found"
        description="Check system configuration for registered tracks."
      />
    );
  }

  const modelsList = Object.keys(configQuery.data?.available_models ?? {});
  const trimmedIslandId = islandId.trim();
  const isIslandIdValid =
    trimmedIslandId.length === 0 || /^[a-zA-Z0-9_-]+$/.test(trimmedIslandId);
  const paretoByBench = new Map(
    (paretoQuery.data?.groups ?? []).map((grp) => [grp.benchmark_id, grp])
  );

  return (
    <div data-testid="page-tracks" className="space-y-5">
      {/* Track Segmented Switch & Mock/Live Mode Switch */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1">
          {(["track_a", "track_b"] as const).map((tid) => (
            <button
              key={tid}
              type="button"
              data-testid={`track-switch-${tid}`}
              aria-label={`Select ${tid}`}
              onClick={() => {
                setSelectedTrack(tid);
                setConflictInfo(null);
              }}
              className={clsx(
                "rounded px-3 py-1.5 font-mono-tech text-xs font-semibold transition",
                selectedTrack === tid
                  ? tid === "track_a"
                    ? "bg-[#38BDF8]/20 text-[#38BDF8]"
                    : "bg-[#F59E0B]/20 text-[#F59E0B]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              )}
            >
              {tid === "track_a" ? "Track A · LLM" : "Track B · Vision"}
            </button>
          ))}
        </div>

        <div className="inline-flex items-center rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1">
          <button
            type="button"
            data-testid="mode-switch-mock"
            aria-label="Use Mock Execution Mode"
            onClick={() => {
              setIsMock(true);
              setLiveConfirmed(false);
            }}
            className={clsx(
              "rounded px-3 py-1.5 font-mono-tech text-xs font-semibold transition",
              isMock
                ? "bg-[var(--accent-valid)]/20 text-[var(--accent-valid)]"
                : "text-[var(--text-secondary)]"
            )}
          >
            MOCK
          </button>
          <button
            type="button"
            data-testid="mode-switch-live"
            aria-label="Arm Live Execution Mode"
            onClick={() => setIsDangerModalOpen(true)}
            className={clsx(
              "rounded px-3 py-1.5 font-mono-tech text-xs font-semibold transition",
              !isMock
                ? "bg-[var(--accent-danger)]/20 text-[var(--accent-danger)]"
                : "text-[var(--text-secondary)]"
            )}
          >
            LIVE {!isMock ? `($${liveBudgetUsd.toFixed(2)})` : ""}
          </button>
        </div>
      </div>

      {/* 409 Single-Writer Lock Banner */}
      {conflictInfo ? (
        <div
          data-testid="conflict-lock-banner"
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--accent-track-b)] bg-[var(--accent-track-b)]/10 p-3 text-xs"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-track-b)]" aria-hidden="true" />
            <div>
              <div className="font-semibold text-[var(--text-primary)]">
                409 Lock Active ({conflictInfo.lockKey || "track lock"})
              </div>
              <div className="text-[var(--text-secondary)]">{conflictInfo.message}</div>
            </div>
          </div>
          {conflictInfo.activeJobId ? (
            <button
              type="button"
              data-testid="btn-jump-active-job"
              aria-label="Jump to Active Locking Job"
              onClick={() => {
                openJobStream(conflictInfo.activeJobId, { expandDrawer: true });
                onNavigate("jobs", { jobId: conflictInfo.activeJobId });
              }}
              className="rounded border border-[var(--accent-track-b)] bg-[var(--accent-track-b)]/20 px-3 py-1.5 font-mono-tech text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--accent-track-b)]/30"
            >
              Jump to Job {conflictInfo.activeJobId.slice(0, 8)}
            </button>
          ) : null}
        </div>
      ) : null}

      {submitError ? <ErrorBanner error={submitError} title="Track Launch Failed" /> : null}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Dynamic Launcher */}
        <section className="surface-card space-y-4 p-4 lg:col-span-5" data-testid="track-launcher">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Dynamic Execution Launcher
            </h2>
            <StatusBadge value={detail.fsm_state.status} />
          </div>

          <div className="space-y-3 text-xs">
            <div>
              <label
                htmlFor="track-benchmark-select"
                className="mb-1 block font-medium text-[var(--text-secondary)]"
              >
                Target Benchmark
              </label>
              <select
                id="track-benchmark-select"
                data-testid="track-benchmark-select"
                aria-label="Target Benchmark"
                value={selectedBenchmark}
                onChange={(e) => setSelectedBenchmark(e.target.value)}
                className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech text-xs text-[var(--text-primary)]"
              >
                {detail.benchmarks.map((b) => (
                  <option key={b.benchmark_id} value={b.benchmark_id}>
                    {b.benchmark_id} ({b.tier})
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label
                  htmlFor="track-rounds-input"
                  className="mb-1 block font-medium text-[var(--text-secondary)]"
                >
                  Evolution Rounds (1–20)
                </label>
                <input
                  id="track-rounds-input"
                  data-testid="track-rounds-input"
                  aria-label="Evolution Rounds"
                  type="number"
                  min={1}
                  max={20}
                  value={rounds}
                  onChange={(e) => setRounds(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech text-xs text-[var(--text-primary)]"
                />
              </div>

              <div>
                <label
                  htmlFor="track-island-input"
                  className="mb-1 block font-medium text-[var(--text-secondary)]"
                >
                  Island ID
                </label>
                <input
                  id="track-island-input"
                  data-testid="track-island-input"
                  aria-label="Island ID"
                  aria-invalid={!isIslandIdValid}
                  type="text"
                  value={islandId}
                  onChange={(e) => setIslandId(e.target.value)}
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech text-xs text-[var(--text-primary)]"
                />
                {!isIslandIdValid ? (
                  <p
                    data-testid="track-island-error"
                    role="alert"
                    className="mt-1 text-[11px] text-[var(--accent-danger)]"
                  >
                    Island ID may only contain letters, digits, hyphens, and underscores.
                  </p>
                ) : null}
              </div>
            </div>

            {isMock ? (
              <div>
                <label
                  htmlFor="track-mock-delay"
                  className="mb-1 block font-medium text-[var(--text-secondary)]"
                >
                  Optional Mock Delay (ms, 0–2000)
                </label>
                <input
                  id="track-mock-delay"
                  data-testid="track-mock-delay"
                  aria-label="Mock Delay Milliseconds"
                  type="number"
                  min={0}
                  max={2000}
                  step={50}
                  value={mockDelayMs}
                  onChange={(e) =>
                    setMockDelayMs(Math.max(0, Math.min(2000, Number(e.target.value) || 0)))
                  }
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech text-xs text-[var(--text-primary)]"
                />
              </div>
            ) : (
              <div className="space-y-3 rounded border border-[var(--accent-danger)]/40 bg-[var(--accent-danger)]/5 p-3">
                <div className="flex items-center gap-1.5 font-semibold text-[var(--accent-danger)]">
                  <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>LIVE Execution Armed (${liveBudgetUsd.toFixed(2)} cap)</span>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="track-provider-select" className="mb-1 block text-[var(--text-secondary)]">
                      Provider
                    </label>
                    <select
                      id="track-provider-select"
                      data-testid="track-provider-select"
                      aria-label="Live Provider"
                      value={provider}
                      onChange={(e) =>
                        setProvider(e.target.value as NonNullable<TrackRunRequest["provider"]>)
                      }
                      className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 py-1 font-mono-tech text-xs"
                    >
                      <option value="openai">openai</option>
                      <option value="anthropic">anthropic</option>
                      <option value="local_cli">local_cli</option>
                    </select>
                  </div>

                  <div>
                    <label htmlFor="track-model-select" className="mb-1 block text-[var(--text-secondary)]">
                      Model Override
                    </label>
                    <select
                      id="track-model-select"
                      data-testid="track-model-select"
                      aria-label="Model Override"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 py-1 font-mono-tech text-xs"
                    >
                      <option value="">Provider default</option>
                      {modelsList.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {provider === "local_cli" ? (
                  <div>
                    <label htmlFor="track-cli-agent" className="mb-1 block text-[var(--text-secondary)]">
                      Local CLI Agent
                    </label>
                    <select
                      id="track-cli-agent"
                      data-testid="track-cli-agent"
                      aria-label="Local CLI Agent"
                      value={cliAgent}
                      onChange={(e) => setCliAgent(e.target.value)}
                      className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 py-1 font-mono-tech text-xs"
                    >
                      {(configQuery.data?.local_cli_agents ?? ["agy"]).map((ag) => (
                        <option key={ag} value={ag}>
                          {ag}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}
              </div>
            )}
          </div>

          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              data-testid="btn-run-baseline"
              aria-label="Run Frozen Baseline"
              disabled={!selectedBenchmark || baselineMutation.isPending}
              onClick={() => baselineMutation.mutate()}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-surface-3)] disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5 text-[var(--accent-valid)]" aria-hidden="true" />
              <span>{baselineMutation.isPending ? "Enqueuing..." : "Baseline"}</span>
            </button>

            <button
              type="button"
              data-testid="btn-run-evolution"
              aria-label="Run Evolution Cycle"
              disabled={!selectedBenchmark || !isIslandIdValid || runMutation.isPending}
              onClick={() => runMutation.mutate()}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded bg-[#38BDF8] px-3 py-2 text-xs font-semibold text-[#090B10] transition hover:opacity-90 disabled:opacity-50"
            >
              <Zap className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{runMutation.isPending ? "Enqueuing..." : "Run Evolution"}</span>
            </button>
          </div>

          {/* Collapsible Diagnostics & Reconciliation Info */}
          <div className="border-t border-[var(--border-subtle)] pt-3">
            <button
              type="button"
              data-testid="btn-toggle-diagnostics"
              aria-label="Toggle Runner Diagnostics and Reconciliation Details"
              onClick={() => setShowDiagnostics((prev) => !prev)}
              className="flex w-full items-center justify-between text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <span>Runner & Crash-Reconciliation Metadata</span>
              {showDiagnostics ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </button>
            {showDiagnostics ? (
              <div className="surface-inset mt-2 space-y-1 p-2.5 font-mono-tech text-[11px] text-[var(--text-secondary)]">
                <div>runner: {detail.spec.runner_module}</div>
                <div>baseline: {detail.spec.baseline_runner_module}</div>
                <div>judge: {detail.spec.judge_module}</div>
                <div className="text-[var(--text-muted)]">
                  Crash reconciliation executes automatically at API boot and before every evolution run.
                </div>
              </div>
            ) : null}
          </div>
        </section>

        {/* Right White-Box Axis Matrix & Benchmark Frontier Cards */}
        <div className="space-y-4 lg:col-span-7">
          <section className="surface-card p-4" data-testid="track-axis-matrix">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                White-Box Evolvable Axis Matrix
              </h2>
              <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                max_cycles_per_axis={detail.schedule.max_cycles_per_axis}
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-1.5 pr-3">Axis</th>
                    <th className="py-1.5 pr-3">Mutable Targets</th>
                    <th className="py-1.5">Description</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {detail.schedule.axes.map((axis, idx) => {
                    const cursorVal = selectedBenchmark
                      ? detail.fsm_state.benchmark_axis_cursors?.[selectedBenchmark]
                      : undefined;
                    const isNextAxis =
                      cursorVal !== undefined &&
                      cursorVal % detail.schedule.axes.length === idx;
                    return (
                      <tr key={axis.axis_id}>
                        <td className="py-2 pr-3 font-mono-tech font-semibold text-[var(--text-primary)]">
                          {axis.axis_id}
                          {isNextAxis ? (
                            <span className="ml-1.5 rounded bg-[#38BDF8]/20 px-1 py-0.5 text-[10px] text-[#38BDF8]">
                              NEXT
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2 pr-3 font-mono-tech text-[11px] text-[var(--accent-track-a)]">
                          {axis.mutable_files.join(", ")}
                        </td>
                        <td className="py-2 text-[var(--text-secondary)]">
                          {axis.description || "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="surface-card p-4" data-testid="track-benchmark-cards">
            <h2 className="mb-3 text-sm font-semibold text-[var(--text-primary)]">
              Benchmark Constraints & Frontier Snapshot
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {detail.benchmarks.map((bench) => {
                const grp = paretoByBench.get(bench.benchmark_id);
                const best = grp?.frontier_experiments[0];
                return (
                  <div key={bench.benchmark_id} className="surface-inset space-y-1.5 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                        {bench.benchmark_id}
                      </span>
                      <StatusBadge value={bench.tier} />
                    </div>
                    <div className="font-mono-tech text-[11px] text-[var(--text-secondary)]">
                      min_fps ≥ {bench.min_fps} · max_vram ≤ {bench.max_vram_mb} MB
                    </div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      {grp
                        ? `Valid ${grp.valid_experiments}/${grp.total_experiments} · Frontier ${grp.frontier_experiments.length}`
                        : "No experiments recorded yet"}
                    </div>
                    {best ? (
                      <div className="font-mono-tech text-[11px] text-[var(--accent-valid)]">
                        Top #{best.experiment_id}: score={best.primary_score.toFixed(4)} · fps=
                        {best.effective_fps.toFixed(1)}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      </div>

      <LiveDangerModal
        isOpen={isDangerModalOpen}
        defaultBudgetUsd={configQuery.data?.run_budget_usd ?? 1.0}
        onCancel={() => setIsDangerModalOpen(false)}
        onConfirm={(budget) => {
          setLiveBudgetUsd(budget);
          setLiveConfirmed(true);
          setIsMock(false);
          setIsDangerModalOpen(false);
        }}
      />
    </div>
  );
}
