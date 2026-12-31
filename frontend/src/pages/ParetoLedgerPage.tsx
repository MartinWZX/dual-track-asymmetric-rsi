import React, { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts";
import { Check, Copy, Download, X } from "lucide-react";
import type { ExperimentRecord, TrackId } from "../api/types";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  StatusBadge,
  SvgEChart,
} from "../components/UiPrimitives";

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function ParetoLedgerPage(): React.JSX.Element {
  const { apiClient, isUnlocked, theme } = useAuth();
  const axisTextColor = theme === "dark" ? "#94A3B8" : "#475569";
  const { t } = useLocale();

  const [trackFilter, setTrackFilter] = useState<"" | TrackId>("");
  const [benchmarkFilter, setBenchmarkFilter] = useState<string>("");
  const [validOnly, setValidOnly] = useState<boolean>(false);
  const [abArmFilter, setAbArmFilter] = useState<"" | "none" | "base" | "cand">("");
  const [activeTab, setActiveTab] = useState<"experiments" | "baselines" | "costs" | "markdown">(
    "experiments"
  );
  const [offset, setOffset] = useState<number>(0);
  const limit = 25;

  const [selectedExpId, setSelectedExpId] = useState<number | null>(null);
  const [copiedRepro, setCopiedRepro] = useState<boolean>(false);

  const configQuery = useQuery({
    queryKey: ["system", "config"],
    queryFn: () => apiClient.getConfig(),
    enabled: isUnlocked,
  });

  const experimentsQuery = useQuery({
    queryKey: ["ledger", "experiments", trackFilter, benchmarkFilter, validOnly, abArmFilter, offset],
    queryFn: () =>
      apiClient.listExperiments({
        ...(trackFilter ? { track_id: trackFilter } : {}),
        ...(benchmarkFilter ? { benchmark_id: benchmarkFilter } : {}),
        valid_only: validOnly,
        ...(abArmFilter ? { ab_arm: abArmFilter } : {}),
        limit,
        offset,
      }),
    enabled: isUnlocked,
  });

  const paretoQuery = useQuery({
    queryKey: ["ledger", "pareto", trackFilter, benchmarkFilter],
    queryFn: () =>
      apiClient.getParetoDashboard({
        ...(trackFilter ? { track_id: trackFilter } : {}),
        ...(benchmarkFilter ? { benchmark_id: benchmarkFilter } : {}),
      }),
    enabled: isUnlocked,
  });

  const baselinesQuery = useQuery({
    queryKey: ["ledger", "baselines", trackFilter, benchmarkFilter],
    queryFn: () =>
      apiClient.listBaselines({
        ...(trackFilter ? { track_id: trackFilter } : {}),
        ...(benchmarkFilter ? { benchmark_id: benchmarkFilter } : {}),
        limit: 50,
        offset: 0,
      }),
    enabled: isUnlocked,
  });

  const costsQuery = useQuery({
    queryKey: ["ledger", "costs", "page"],
    queryFn: () => apiClient.getCostSummary({ limit: 50, offset: 0 }),
    enabled: isUnlocked,
  });

  const detailQuery = useQuery({
    queryKey: ["ledger", "experiment", selectedExpId],
    queryFn: () => apiClient.getExperimentDetail(selectedExpId ?? 0),
    enabled: isUnlocked && selectedExpId !== null,
  });

  useEffect(() => {
    if (selectedExpId === null) {
      return;
    }
    function onKeyDown(e: KeyboardEvent): void {
      if (e.key === "Escape") {
        setSelectedExpId(null);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedExpId]);

  const frontierIdSet = useMemo(() => {
    const ids = new Set<number>();
    for (const grp of paretoQuery.data?.groups ?? []) {
      for (const exp of grp.frontier_experiments) {
        ids.add(exp.experiment_id);
      }
    }
    return ids;
  }, [paretoQuery.data]);

  const rawExperiments = useMemo(
    () => experimentsQuery.data?.items ?? [],
    [experimentsQuery.data?.items]
  );
  const needsClientArmFallback = useMemo(
    () => Boolean(abArmFilter) && rawExperiments.some((item) => item.ab_arm !== abArmFilter),
    [rawExperiments, abArmFilter]
  );
  const filteredByArm = useMemo(() => {
    if (!abArmFilter || !needsClientArmFallback) {
      return rawExperiments;
    }
    return rawExperiments.filter((item) => item.ab_arm === abArmFilter);
  }, [rawExperiments, abArmFilter, needsClientArmFallback]);
  const experiments = useMemo(() => {
    if (!needsClientArmFallback) {
      return filteredByArm;
    }
    return filteredByArm.slice(offset, offset + limit);
  }, [filteredByArm, needsClientArmFallback, offset]);
  const displayedTotal = needsClientArmFallback
    ? filteredByArm.length
    : (experimentsQuery.data?.total ?? 0);
  const hasActiveFilters = Boolean(trackFilter || benchmarkFilter || abArmFilter || validOnly);

  const selectedBenchSpec = benchmarkFilter
    ? configQuery.data?.benchmarks[benchmarkFilter]
    : undefined;

  const paretoChartOption = useMemo<EChartsCoreOption>(() => {
    const frontierPts: Array<{ value: [number, number, number]; experiment: ExperimentRecord }> = [];
    const validPts: Array<{ value: [number, number, number]; experiment: ExperimentRecord }> = [];
    const invalidPts: Array<{ value: [number, number, number]; experiment: ExperimentRecord }> = [];
    const seenIds = new Set<number>();

    for (const grp of paretoQuery.data?.groups ?? []) {
      for (const exp of grp.frontier_experiments) {
        if (abArmFilter && exp.ab_arm !== abArmFilter) continue;
        if (validOnly && !exp.valid) continue;
        seenIds.add(exp.experiment_id);
        frontierPts.push({
          value: [exp.effective_fps, exp.primary_score, exp.peak_vram_mb],
          experiment: exp,
        });
      }
    }

    for (const exp of experiments) {
      if (seenIds.has(exp.experiment_id)) continue;
      const point = {
        value: [exp.effective_fps, exp.primary_score, exp.peak_vram_mb] as [number, number, number],
        experiment: exp,
      };
      if (frontierIdSet.has(exp.experiment_id)) {
        frontierPts.push(point);
      } else if (exp.valid) {
        validPts.push(point);
      } else {
        invalidPts.push(point);
      }
    }

    const markLine = selectedBenchSpec
      ? {
          symbol: ["none", "none"],
          label: {
            formatter: `min_fps=${selectedBenchSpec.min_fps}`,
            color: "#EF4444",
          },
          lineStyle: { color: "#EF4444", type: "dashed" as const, width: 1.5 },
          data: [{ xAxis: selectedBenchSpec.min_fps }],
        }
      : undefined;

    return {
      backgroundColor: "transparent",
      tooltip: {
        trigger: "item",
        formatter: (params: unknown) => {
          const p = params as { data?: { experiment?: ExperimentRecord } };
          const e = p.data?.experiment;
          if (!e) return "";
          return `#${e.experiment_id} (${escapeHtml(e.track_id)}/${escapeHtml(e.benchmark_id)})<br/>Score: ${e.primary_score.toFixed(4)}<br/>FPS: ${e.effective_fps.toFixed(2)}<br/>VRAM: ${e.peak_vram_mb.toFixed(1)} MB`;
        },
      },
      legend: {
        top: 4,
        textStyle: { color: axisTextColor, fontSize: 11 },
      },
      grid: { left: 56, right: 24, top: 38, bottom: 42 },
      xAxis: {
        name: "Effective FPS",
        nameLocation: "middle",
        nameGap: 24,
        type: "value",
        axisLabel: { color: axisTextColor },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.22)" } },
      },
      yAxis: {
        name: "Primary Score",
        type: "value",
        axisLabel: { color: axisTextColor },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.22)" } },
      },
      series: [
        {
          name: "Frontier",
          type: "scatter",
          itemStyle: {
            color: "#10B981",
            borderColor: "#ffffff",
            borderWidth: 1.5,
            shadowBlur: 10,
            shadowColor: "rgba(16, 185, 129, 0.45)",
          },
          symbolSize: (val: number[]) => Math.max(10, Math.min(24, 8 + Math.sqrt((val[2] ?? 0) / 128))),
          data: frontierPts,
          ...(markLine ? { markLine } : {}),
        },
        {
          name: "Valid",
          type: "scatter",
          itemStyle: {
            color: "#38BDF8",
            shadowBlur: 6,
            shadowColor: "rgba(56, 189, 248, 0.3)",
          },
          symbolSize: (val: number[]) => Math.max(8, Math.min(20, 6 + Math.sqrt((val[2] ?? 0) / 128))),
          data: validPts,
        },
        {
          name: "Vetoed",
          type: "scatter",
          itemStyle: { color: "#EF4444" },
          symbolSize: (val: number[]) => Math.max(7, Math.min(18, 6 + Math.sqrt((val[2] ?? 0) / 128))),
          data: invalidPts,
        },
      ],
    };
  }, [experiments, frontierIdSet, selectedBenchSpec, paretoQuery.data, abArmFilter, validOnly, axisTextColor]);

  const costChartOption = useMemo<EChartsCoreOption>(() => {
    const entries = costsQuery.data?.entries ?? [];
    const byDate = new Map<string, number>();
    for (const row of entries) {
      byDate.set(row.utc_date, (byDate.get(row.utc_date) ?? 0) + row.cost_usd);
    }
    const dates = Array.from(byDate.keys()).sort();
    const vals = dates.map((d) => Number((byDate.get(d) ?? 0).toFixed(6)));
    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      grid: { left: 52, right: 16, top: 40, bottom: 32 },
      xAxis: {
        type: "category",
        data: dates,
        axisLabel: { color: axisTextColor, fontSize: 10 },
        axisLine: { lineStyle: { color: "rgba(148, 163, 184, 0.35)" } },
      },
      yAxis: {
        type: "value",
        name: "USD",
        nameGap: 14,
        nameTextStyle: { color: axisTextColor, fontSize: 10 },
        axisLabel: { color: axisTextColor, fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.22)" } },
      },
      series: [
        {
          name: "Daily Spend (USD)",
          type: "bar",
          barMaxWidth: 28,
          itemStyle: {
            color: "#F59E0B",
            borderRadius: [6, 6, 0, 0],
            shadowBlur: 8,
            shadowColor: "rgba(245, 158, 11, 0.28)",
          },
          data: vals,
        },
      ],
    };
  }, [costsQuery.data, axisTextColor]);

  const trajectoryChartOption = useMemo<EChartsCoreOption>(() => {
    const ordered = [...filteredByArm].sort((a, b) => a.experiment_id - b.experiment_id);
    const labels = ordered.map((e) => `#${e.experiment_id}`);
    const candScores = ordered.map((e) => Number(e.primary_score.toFixed(6)));
    let runningBest: number | null = null;
    const ratchetScores = ordered.map((e) => {
      if (e.valid) {
        runningBest =
          runningBest === null ? e.primary_score : Math.max(runningBest, e.primary_score);
      }
      return runningBest !== null ? Number(runningBest.toFixed(6)) : null;
    });
    const uniqueBenchmarks = new Set(ordered.map((e) => e.benchmark_id));
    const singleBenchmarkId =
      benchmarkFilter || (uniqueBenchmarks.size === 1 ? Array.from(uniqueBenchmarks)[0] : "");
    const baselineRow = singleBenchmarkId
      ? (baselinesQuery.data?.items ?? []).find((b) => b.benchmark_id === singleBenchmarkId)
      : undefined;
    const markLine = baselineRow
      ? {
          symbol: ["none", "none"],
          label: {
            formatter: `baseline=${baselineRow.primary_score.toFixed(4)}`,
            color: "#F59E0B",
          },
          lineStyle: { color: "#F59E0B", type: "dashed" as const, width: 1.5 },
          data: [{ yAxis: baselineRow.primary_score }],
        }
      : undefined;

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      legend: { top: 2, textStyle: { color: axisTextColor, fontSize: 11 } },
      grid: { left: 56, right: 24, top: 34, bottom: 32 },
      xAxis: {
        type: "category",
        data: labels,
        axisLabel: { color: axisTextColor, fontSize: 10 },
      },
      yAxis: {
        type: "value",
        scale: true,
        name: t("Primary Score", "核心得分"),
        axisLabel: { color: axisTextColor, fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.22)" } },
      },
      series: [
        {
          name: t("Candidate Score", "候选得分"),
          type: "line",
          lineStyle: { color: "#38BDF8", width: 1.5 },
          itemStyle: { color: "#38BDF8" },
          symbolSize: 6,
          data: candScores,
          ...(markLine ? { markLine } : {}),
        },
        {
          name: t("Monotonic Ratchet", "基线棘轮包络"),
          type: "line",
          step: "end",
          lineStyle: {
            color: "#10B981",
            width: 2.5,
            shadowBlur: 8,
            shadowColor: "rgba(16, 185, 129, 0.35)",
          },
          areaStyle: { color: "rgba(16, 185, 129, 0.08)" },
          itemStyle: { color: "#10B981" },
          symbol: "none",
          data: ratchetScores,
        },
      ],
    };
  }, [filteredByArm, baselinesQuery.data, benchmarkFilter, t, axisTextColor]);

  const allBenchmarks = useMemo(() => {
    const benches = configQuery.data?.benchmarks ?? {};
    return Object.values(benches)
      .filter((spec) => !trackFilter || spec.track_id === trackFilter)
      .map((spec) => spec.benchmark_id)
      .sort();
  }, [configQuery.data?.benchmarks, trackFilter]);

  if (experimentsQuery.isLoading) {
    return <LoadingState label="Loading Pareto frontier and experiment ledger..." />;
  }

  return (
    <div data-testid="page-pareto" className="space-y-4">
      {experimentsQuery.error ? (
        <ErrorBanner error={experimentsQuery.error} title="Ledger Query Failed" />
      ) : null}
      {paretoQuery.error ? (
        <ErrorBanner error={paretoQuery.error} title="Pareto Dashboard Query Failed" />
      ) : null}

      {/* Floating Compact Filter Pill Bar */}
      <div className="flex flex-wrap items-center gap-2.5 text-xs">
        <select
          data-testid="filter-track"
          aria-label="Filter by Track"
          value={trackFilter}
          onChange={(e) => {
            const nextTrack = e.target.value as "" | TrackId;
            setTrackFilter(nextTrack);
            if (nextTrack && benchmarkFilter) {
              const currentBench = configQuery.data?.benchmarks[benchmarkFilter];
              if (currentBench && currentBench.track_id !== nextTrack) {
                setBenchmarkFilter("");
              }
            }
            setOffset(0);
          }}
          className="btn-secondary-soft rounded-full px-3.5 py-1.5 font-mono-tech text-xs"
        >
          <option value="">All Tracks</option>
          <option value="track_a">track_a</option>
          <option value="track_b">track_b</option>
        </select>

        <select
          data-testid="filter-benchmark"
          aria-label="Filter by Benchmark"
          value={benchmarkFilter}
          onChange={(e) => {
            setBenchmarkFilter(e.target.value);
            setOffset(0);
          }}
          className="btn-secondary-soft rounded-full px-3.5 py-1.5 font-mono-tech text-xs"
        >
          <option value="">All Benchmarks</option>
          {allBenchmarks.map((bid) => (
            <option key={bid} value={bid}>
              {bid}
            </option>
          ))}
        </select>

        <select
          data-testid="filter-ab-arm"
          aria-label="Filter by A/B Arm"
          value={abArmFilter}
          onChange={(e) => {
            setAbArmFilter(e.target.value as "" | "none" | "base" | "cand");
            setOffset(0);
          }}
          className="btn-secondary-soft rounded-full px-3.5 py-1.5 font-mono-tech text-xs"
        >
          <option value="">All Arms</option>
          <option value="none">arm: none</option>
          <option value="base">arm: base</option>
          <option value="cand">arm: cand</option>
        </select>

        <label className="btn-secondary-soft inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[var(--text-secondary)]">
          <input
            type="checkbox"
            data-testid="filter-valid-only"
            aria-label="Valid Experiments Only"
            checked={validOnly}
            onChange={(e) => {
              setValidOnly(e.target.checked);
              setOffset(0);
            }}
            className="h-3.5 w-3.5 accent-[#059669]"
          />
          <span>Valid only</span>
        </label>

        {hasActiveFilters ? (
          <button
            type="button"
            data-testid="btn-reset-pareto-filters"
            aria-label="Reset Ledger Filters"
            onClick={() => {
              setTrackFilter("");
              setBenchmarkFilter("");
              setAbArmFilter("");
              setValidOnly(false);
              setOffset(0);
            }}
            className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-medium text-[var(--accent-danger)]"
          >
            <X className="h-3 w-3" aria-hidden="true" />
            <span>{t("Reset Filters", "重置筛选")}</span>
          </button>
        ) : null}
      </div>

      {/* Charts Grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section className="surface-card p-4 lg:col-span-8">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              3-Objective Pareto Frontier (Score vs FPS · Bubble = VRAM)
            </h2>
            <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
              {selectedBenchSpec
                ? `Threshold min_fps >= ${selectedBenchSpec.min_fps}`
                : "Select a benchmark to overlay min_fps threshold"}
            </span>
          </div>
          {experiments.length === 0 ? (
            <EmptyState
              title="No Experiments Match Current Filters"
              description="Run a baseline or evolution cycle in Tracks Studio to populate Pareto telemetry."
            />
          ) : (
            <SvgEChart
              testId="pareto-chart"
              ariaLabel="Pareto 3-Objective Scatter Chart"
              height={300}
              option={paretoChartOption}
              onPointClick={(params) => {
                const payload = params.data as { experiment?: ExperimentRecord } | undefined;
                if (payload?.experiment) {
                  setSelectedExpId(payload.experiment.experiment_id);
                }
              }}
            />
          )}
        </section>

        <section className="surface-card p-4 lg:col-span-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {t("UTC API Spend", "UTC API 费用统计")}
            </h2>
            <span className="font-mono-tech text-[11px] text-[var(--text-secondary)]">
              Total ${costsQuery.data?.total_cost_usd.toFixed(4) ?? "0.0000"}
            </span>
          </div>
          <div className="relative">
            <SvgEChart
              testId="cost-chart"
              ariaLabel="UTC Daily Cost Bar Chart"
              height={300}
              option={costChartOption}
            />
            {(costsQuery.data?.entries ?? []).length === 0 ? (
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1 text-xs text-[var(--text-muted)]">
                  {t("No API spend recorded yet", "暂无 API 费用记录")}
                </span>
              </div>
            ) : null}
          </div>
        </section>
      </div>

      {/* Multi-Generation Evolution Trajectory */}
      {experiments.length > 0 ? (
        <section className="surface-card p-4" data-testid="generation-trajectory-section">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {t(
                "Multi-Generation Evolution Trajectory (Candidate vs Monotonic Ratchet)",
                "多代训练演进轨迹（候选得分 vs 单调棘轮基线）"
              )}
            </h2>
            <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
              {t(
                `${experiments.length} experiment(s) in active view`,
                `当前视图共 ${experiments.length} 条实验记录`
              )}
            </span>
          </div>
          <SvgEChart
            testId="generation-trajectory-chart"
            ariaLabel="Multi-Generation Evolution Trajectory Chart"
            height={220}
            option={trajectoryChartOption}
          />
        </section>
      ) : null}

      {/* Tabs: Experiments / Baselines / Costs / Pareto Markdown */}
      <section className="surface-card p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3">
          <div className="pill-segmented inline-flex flex-wrap p-1">
            {(
              [
                ["experiments", "Experiments"],
                ["baselines", "Baselines"],
                ["costs", "Cost Ledger"],
                ["markdown", "Pareto Markdown"],
              ] as const
            ).map(([tabId, label]) => (
              <button
                key={tabId}
                type="button"
                data-testid={`ledger-tab-${tabId}`}
                aria-label={`View ${label}`}
                onClick={() => setActiveTab(tabId)}
                className={
                  activeTab === tabId
                    ? "rounded-lg bg-[var(--bg-surface-solid)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] shadow-xs"
                    : "rounded-lg px-3 py-1.5 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }
              >
                {label}
              </button>
            ))}
          </div>

          {activeTab === "experiments" && experimentsQuery.data ? (
            <div className="flex items-center gap-2 font-mono-tech text-xs">
              <button
                type="button"
                data-testid="ledger-prev-page"
                aria-label="Previous Experiments Page"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - limit))}
                className="btn-secondary-soft rounded-full px-3 py-1 text-xs"
              >
                Prev
              </button>
              <span className="text-[var(--text-secondary)]">
                {displayedTotal === 0 ? 0 : offset + 1}–
                {Math.min(offset + limit, displayedTotal)} / {displayedTotal}
              </span>
              <button
                type="button"
                data-testid="ledger-next-page"
                aria-label="Next Experiments Page"
                disabled={offset + limit >= displayedTotal}
                onClick={() => setOffset(offset + limit)}
                className="btn-secondary-soft rounded-full px-3 py-1 text-xs"
              >
                Next
              </button>
            </div>
          ) : null}
        </div>

        {activeTab === "experiments" ? (
          experiments.length === 0 ? (
            <EmptyState
              title="No Experiments Found"
              description="Adjust filters or run a track cycle."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-observatory w-full text-left text-xs" data-testid="experiments-table">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-2 pr-3">ID</th>
                    <th className="py-2 pr-3">Track / Bench</th>
                    <th className="py-2 pr-3">Axis</th>
                    <th className="py-2 pr-3 text-right">Score</th>
                    <th className="py-2 pr-3 text-right">FPS</th>
                    <th className="py-2 pr-3 text-right">VRAM</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2">Arm</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
                  {experiments.map((exp) => {
                    const isFrontier = frontierIdSet.has(exp.experiment_id);
                    return (
                      <tr
                        key={exp.experiment_id}
                        data-testid={`exp-row-${exp.experiment_id}`}
                        onClick={() => setSelectedExpId(exp.experiment_id)}
                        className="cursor-pointer hover:bg-[var(--bg-surface-2)]"
                      >
                        <td className="py-2 pr-3 font-semibold text-[var(--text-primary)]">
                          #{exp.experiment_id}
                        </td>
                        <td className="py-2 pr-3">
                          <StatusBadge value={exp.track_id} className="mr-1.5" />
                          <span>{exp.benchmark_id}</span>
                        </td>
                        <td className="py-2 pr-3 text-[var(--text-secondary)]">{exp.axis_id}</td>
                        <td className="py-2 pr-3 text-right">{exp.primary_score.toFixed(4)}</td>
                        <td className="py-2 pr-3 text-right">{exp.effective_fps.toFixed(2)}</td>
                        <td className="py-2 pr-3 text-right">{exp.peak_vram_mb.toFixed(1)}</td>
                        <td className="py-2 pr-3">
                          <StatusBadge
                            value={isFrontier ? "FRONTIER" : exp.valid ? "VALID" : "VETOED"}
                          />
                        </td>
                        <td className="py-2 text-[var(--text-secondary)]">{exp.ab_arm}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        ) : null}

        {activeTab === "baselines" ? (
          baselinesQuery.isLoading ? (
            <LoadingState label="Loading frozen baselines..." />
          ) : baselinesQuery.isError ? (
            <ErrorBanner error={baselinesQuery.error} />
          ) : (baselinesQuery.data?.items ?? []).length === 0 ? (
            <EmptyState
              title="No baselines recorded"
              description="Run a baseline evaluation in Tracks Studio to populate frozen reference scores."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-observatory w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-2 pr-3">ID</th>
                    <th className="py-2 pr-3">Baseline</th>
                    <th className="py-2 pr-3">Track / Bench</th>
                    <th className="py-2 pr-3 text-right">Score</th>
                    <th className="py-2 pr-3 text-right">FPS</th>
                    <th className="py-2">Valid</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
                  {(baselinesQuery.data?.items ?? []).map((b) => (
                    <tr key={b.baseline_id}>
                      <td className="py-2 pr-3">#{b.baseline_id}</td>
                      <td className="py-2 pr-3">{b.baseline_name}</td>
                      <td className="py-2 pr-3">
                        {b.track_id} / {b.benchmark_id}
                      </td>
                      <td className="py-2 pr-3 text-right">{b.primary_score.toFixed(4)}</td>
                      <td className="py-2 pr-3 text-right">{b.effective_fps.toFixed(2)}</td>
                      <td className="py-2">
                        <StatusBadge value={b.valid ? "VALID" : "VETOED"} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : null}

        {activeTab === "costs" ? (
          costsQuery.isLoading ? (
            <LoadingState label="Loading API cost ledger..." />
          ) : costsQuery.isError ? (
            <ErrorBanner error={costsQuery.error} />
          ) : (costsQuery.data?.entries ?? []).length === 0 ? (
            <EmptyState
              title="No API cost entries"
              description="Outer cognitive router calls will appear here with UTC date and token cost accounting."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-observatory w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-2 pr-3">UTC Date</th>
                    <th className="py-2 pr-3">Provider / Model</th>
                    <th className="py-2 pr-3">Kind</th>
                    <th className="py-2 pr-3 text-right">In / Out Tokens</th>
                    <th className="py-2 text-right">Cost USD</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
                  {(costsQuery.data?.entries ?? []).map((entry) => (
                    <tr key={entry.id}>
                      <td className="py-2 pr-3">{entry.utc_date}</td>
                      <td className="py-2 pr-3">
                        {entry.provider} / {entry.model}
                      </td>
                      <td className="py-2 pr-3 text-[var(--text-secondary)]">{entry.call_kind}</td>
                      <td className="py-2 pr-3 text-right">
                        {entry.uncached_input_tokens} / {entry.output_tokens}
                      </td>
                      <td className="py-2 text-right">${entry.cost_usd.toFixed(6)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : null}

        {activeTab === "markdown" ? (
          <div className="space-y-2">
            <div className="flex justify-end">
              <button
                type="button"
                data-testid="btn-download-pareto-md"
                aria-label="Download Pareto Markdown Report"
                disabled={!paretoQuery.data?.markdown}
                onClick={() => {
                  const md = paretoQuery.data?.markdown ?? "";
                  if (!md) return;
                  const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
                  const url = URL.createObjectURL(blob);
                  const anchor = document.createElement("a");
                  anchor.href = url;
                  anchor.download = "pareto_dashboard.md";
                  document.body.appendChild(anchor);
                  anchor.click();
                  anchor.remove();
                  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
                }}
                className="btn-secondary-soft inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Download Markdown (.md)", "下载 Markdown 报告 (.md)")}</span>
              </button>
            </div>
            <pre
              data-testid="pareto-markdown-view"
              className="surface-inset max-h-96 overflow-auto p-3 font-mono-tech text-xs whitespace-pre-wrap text-[var(--text-primary)]"
            >
              {paretoQuery.data?.markdown ?? "No Pareto markdown available."}
            </pre>
          </div>
        ) : null}
      </section>

      {/* Experiment Detail Drawer */}
      {selectedExpId !== null ? (
        <div
          className="modal-backdrop-3d fixed inset-0 z-40"
          onClick={() => setSelectedExpId(null)}
        >
          <div
            data-testid="experiment-detail-drawer"
            role="dialog"
            aria-modal="true"
            aria-label={`Experiment ${selectedExpId} Detail Drawer`}
            onClick={(e) => e.stopPropagation()}
            className="drawer-panel-3d surface-card fixed inset-y-3 right-3 z-40 flex w-[calc(100%-24px)] max-w-lg flex-col bg-[var(--bg-surface-solid)] shadow-2xl"
          >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-3">
            <h3 className="font-mono-tech text-sm font-semibold text-[var(--text-primary)]">
              Experiment #{selectedExpId} Detail
            </h3>
            <button
              type="button"
              data-testid="btn-close-exp-drawer"
              aria-label="Close Experiment Detail Drawer"
              onClick={() => setSelectedExpId(null)}
              className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
            {detailQuery.isLoading ? (
              <LoadingState label="Loading experiment details..." />
            ) : detailQuery.error ? (
              <ErrorBanner error={detailQuery.error} title="Failed to Load Experiment Detail" />
            ) : detailQuery.data ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge value={detailQuery.data.track_id} />
                  <StatusBadge
                    value={detailQuery.data.is_frontier ? "FRONTIER" : detailQuery.data.valid ? "VALID" : "VETOED"}
                  />
                  <StatusBadge value={`arm:${detailQuery.data.ab_arm}`} />
                  <span className="font-mono-tech text-[var(--text-muted)]">
                    {detailQuery.data.created_utc}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-2 font-mono-tech">
                  <div className="surface-inset p-2">
                    <div className="text-[10px] text-[var(--text-muted)]">Score</div>
                    <div className="font-semibold">{detailQuery.data.primary_score.toFixed(4)}</div>
                  </div>
                  <div className="surface-inset p-2">
                    <div className="text-[10px] text-[var(--text-muted)]">FPS</div>
                    <div className="font-semibold">{detailQuery.data.effective_fps.toFixed(2)}</div>
                  </div>
                  <div className="surface-inset p-2">
                    <div className="text-[10px] text-[var(--text-muted)]">Peak VRAM</div>
                    <div className="font-semibold">{detailQuery.data.peak_vram_mb.toFixed(1)} MB</div>
                  </div>
                </div>

                <div>
                  <h4 className="mb-1 font-semibold text-[var(--text-primary)]">Veto Reasons</h4>
                  {detailQuery.data.veto_reasons.length === 0 ? (
                    <p className="text-[var(--text-muted)]">None (passed all hard constraints)</p>
                  ) : (
                    <ul className="list-disc space-y-1 pl-4 font-mono-tech text-[var(--accent-danger)]">
                      {detailQuery.data.veto_reasons.map((reason, idx) => (
                        <li key={idx}>{reason}</li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h4 className="mb-1 font-semibold text-[var(--text-primary)]">
                    Error Buckets (Failure Slices)
                  </h4>
                  {Object.keys(detailQuery.data.error_buckets ?? {}).length === 0 ? (
                    <p className="text-[var(--text-muted)]">No error buckets recorded.</p>
                  ) : (
                    <div className="space-y-1 font-mono-tech">
                      {Object.entries(detailQuery.data.error_buckets ?? {}).map(([bucket, count]) => (
                        <div
                          key={bucket}
                          className="surface-inset flex items-center justify-between px-2.5 py-1"
                        >
                          <span>{bucket}</span>
                          <span className="font-semibold">{count}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <h4 className="font-semibold text-[var(--text-primary)]">
                      Reproducibility 4-Tuple
                    </h4>
                    <button
                      type="button"
                      data-testid="btn-copy-repro"
                      aria-label="Copy Reproducibility 4-Tuple JSON"
                      onClick={() => {
                        const d = detailQuery.data;
                        if (!d) return;
                        const payload = JSON.stringify(
                          {
                            code_commit_hash: d.code_commit_hash,
                            harness_commit_hash: d.harness_commit_hash,
                            eval_manifest_sha256: d.eval_manifest_sha256,
                            config_sha256: d.config_sha256,
                          },
                          null,
                          2
                        );
                        void navigator.clipboard?.writeText(payload).catch(() => {
                          // Clipboard write may be denied in restricted browser contexts
                        });
                        setCopiedRepro(true);
                        window.setTimeout(() => setCopiedRepro(false), 1800);
                      }}
                      className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px]"
                    >
                      {copiedRepro ? (
                        <Check className="h-3 w-3 text-[var(--accent-valid)]" aria-hidden="true" />
                      ) : (
                        <Copy className="h-3 w-3" aria-hidden="true" />
                      )}
                      <span>{copiedRepro ? "Copied" : "Copy 4-Tuple"}</span>
                    </button>
                  </div>
                  <div className="surface-inset space-y-1 p-2.5 font-mono-tech text-[11px] break-all">
                    <div>code: {detailQuery.data.code_commit_hash}</div>
                    <div>harness: {detailQuery.data.harness_commit_hash}</div>
                    <div>manifest: {detailQuery.data.eval_manifest_sha256}</div>
                    <div>config: {detailQuery.data.config_sha256}</div>
                  </div>
                </div>
              </>
            ) : null}
          </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
