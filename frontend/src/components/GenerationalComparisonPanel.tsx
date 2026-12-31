import React, { useMemo } from "react";
import type { EChartsCoreOption } from "echarts";
import { ArrowDownRight, ArrowUpRight, CheckCircle2, RotateCcw } from "lucide-react";
import type { HardCaseFeedbackSummary } from "../api/types";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { StatusBadge, SvgEChart } from "./UiPrimitives";

export interface UnifiedGenerationRow {
  gen: number;
  axisId: string;
  baselineScore: number;
  candidateScore: number;
  scoreDelta: number;
  promoted: boolean;
  rolledBack: boolean;
  effectiveFps: number | null;
  peakVramMb: number | null;
  trainLoss: number | null;
  valLoss: number | null;
  commitHash: string;
  notes: string;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

export function extractGenerationalRows(
  kind: string,
  resultPayload: Record<string, unknown> | null | undefined
): UnifiedGenerationRow[] {
  if (!resultPayload) {
    return [];
  }

  if (kind === "track_run" && Array.isArray(resultPayload.rounds)) {
    const rows: UnifiedGenerationRow[] = [];
    for (const raw of resultPayload.rounds) {
      const rec = asRecord(raw);
      if (!rec) continue;
      const gen = asNumber(rec.round) ?? rows.length + 1;
      const cand = asNumber(rec.primary_score) ?? 0;
      const base = asNumber(rec.baseline_score) ?? cand;
      const delta = asNumber(rec.score_delta) ?? cand - base;
      const promoted = Boolean(rec.promoted);
      const rolledBack = Boolean(rec.rolled_back);
      const expId = asNumber(rec.experiment_id);
      rows.push({
        gen,
        axisId: asString(rec.axis_id, "—"),
        baselineScore: base,
        candidateScore: cand,
        scoreDelta: delta,
        promoted,
        rolledBack,
        effectiveFps: asNumber(rec.effective_fps),
        peakVramMb: asNumber(rec.peak_vram_mb),
        trainLoss: null,
        valLoss: null,
        commitHash: asString(rec.code_commit_hash, ""),
        notes: expId !== null ? `exp #${expId}` : "",
      });
    }
    return rows;
  }

  if (kind === "external_repo_run" && Array.isArray(resultPayload.generations)) {
    const rows: UnifiedGenerationRow[] = [];
    for (const raw of resultPayload.generations) {
      const rec = asRecord(raw);
      if (!rec) continue;
      const candMetrics = asRecord(rec.metrics) ?? asRecord(rec.candidate_metrics);
      const gen = asNumber(rec.generation) ?? rows.length + 1;
      const cand = asNumber(rec.candidate_score) ?? 0;
      const base = asNumber(rec.baseline_score) ?? cand;
      const delta = asNumber(rec.score_delta) ?? cand - base;
      const promoted = Boolean(rec.promoted);
      const rolledBack = Boolean(rec.rolled_back);
      const tags: string[] = [];
      if (rec.smoke_passed === true) tags.push("SMOKE_OK");
      if (rec.smoke_passed === false) tags.push("SMOKE_FAIL");
      if (typeof rec.oom_backoff_attempts === "number" && rec.oom_backoff_attempts > 0) {
        tags.push(`OOM_BACKOFF(${rec.oom_backoff_attempts})`);
      }
      if (Array.isArray(rec.seed_scores) && rec.seed_scores.length > 1) {
        tags.push(`SEEDS(${rec.seed_scores.length})`);
      }
      if (rec.recovered_from_error) tags.push("RECOVERED");
      if (rec.target_reached) tags.push("TARGET_MET");
      if (Array.isArray(rec.veto_reasons) && rec.veto_reasons.length > 0) {
        tags.push(`VETO:${rec.veto_reasons.map(String).join(",")}`);
      }
      const baseNote = asString(rec.reason, "");
      const combinedNotes = tags.length > 0 ? `[${tags.join(" · ")}] ${baseNote}`.trim() : baseNote;
      rows.push({
        gen,
        axisId: asString(rec.axis_id, "—"),
        baselineScore: base,
        candidateScore: cand,
        scoreDelta: delta,
        promoted,
        rolledBack,
        effectiveFps: candMetrics ? asNumber(candMetrics.effective_fps) : null,
        peakVramMb: candMetrics ? asNumber(candMetrics.peak_vram_mb) : null,
        trainLoss: candMetrics ? asNumber(candMetrics.train_loss) : null,
        valLoss: candMetrics ? asNumber(candMetrics.val_loss) : null,
        commitHash: asString(rec.commit_hash, asString(rec.candidate_commit, "")),
        notes: combinedNotes,
      });
    }
    return rows;
  }

  return [];
}

export function GenerationalComparisonPanel({
  title,
  subtitle,
  rows,
  hardCaseFeedback,
  higherIsBetter = true,
  testId = "generational-comparison-panel",
  chartHeight = 200,
}: {
  title: string;
  subtitle?: string;
  rows: UnifiedGenerationRow[];
  hardCaseFeedback?: HardCaseFeedbackSummary | null;
  higherIsBetter?: boolean;
  testId?: string;
  chartHeight?: number;
}): React.JSX.Element | null {
  const { t } = useLocale();
  const { theme } = useAuth();
  const axisTextColor = theme === "dark" ? "#94A3B8" : "#475569";

  const summary = useMemo(() => {
    let promotedCount = 0;
    let rolledBackCount = 0;
    let bestBaseline = rows[0]?.baselineScore ?? 0;
    let initialBaseline = rows[0]?.baselineScore ?? 0;

    for (const row of rows) {
      if (row.promoted) promotedCount += 1;
      if (row.rolledBack) rolledBackCount += 1;
      const effectiveAfter = row.promoted
        ? higherIsBetter
          ? Math.max(row.baselineScore, row.candidateScore)
          : Math.min(row.baselineScore, row.candidateScore)
        : row.baselineScore;
      const isBetter = higherIsBetter
        ? effectiveAfter > bestBaseline
        : effectiveAfter < bestBaseline;
      if (isBetter) {
        bestBaseline = effectiveAfter;
      }
    }
    if (rows.length > 0 && rows[0]) {
      initialBaseline = rows[0].baselineScore;
    }

    return {
      total: rows.length,
      promotedCount,
      rolledBackCount,
      bestBaseline,
      netDelta: bestBaseline - initialBaseline,
      netImproved: higherIsBetter
        ? bestBaseline >= initialBaseline
        : bestBaseline <= initialBaseline,
    };
  }, [rows, higherIsBetter]);

  const chartOption = useMemo<EChartsCoreOption>(() => {
    const labels = rows.map((r) => `G${r.gen}`);
    const baselineSeries = rows.map((r) => Number(r.baselineScore.toFixed(6)));
    const candidateSeries = rows.map((r) => Number(r.candidateScore.toFixed(6)));

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      legend: { top: 2, textStyle: { color: axisTextColor, fontSize: 11 } },
      grid: { left: 52, right: 20, top: 32, bottom: 28 },
      xAxis: {
        type: "category",
        data: labels,
        axisLabel: { color: axisTextColor, fontSize: 10 },
      },
      yAxis: {
        type: "value",
        scale: true,
        axisLabel: { color: axisTextColor, fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.2)" } },
      },
      series: [
        {
          name: t("Baseline Ratchet", "基线棘轮"),
          type: "line",
          step: "end",
          lineStyle: { color: "#94A3B8", type: "dashed", width: 1.75 },
          itemStyle: { color: "#94A3B8" },
          data: baselineSeries,
        },
        {
          name: t("Candidate Score", "候选得分"),
          type: "line",
          smooth: false,
          lineStyle: {
            color: "#38BDF8",
            width: 2.5,
            shadowBlur: 8,
            shadowColor: "rgba(56, 189, 248, 0.35)",
          },
          areaStyle: {
            color: "rgba(56, 189, 248, 0.08)",
          },
          itemStyle: { color: "#10B981", borderColor: "#ffffff", borderWidth: 1.5 },
          symbolSize: 8,
          data: candidateSeries,
        },
      ],
    };
  }, [rows, t, axisTextColor]);

  if (rows.length === 0) {
    return null;
  }

  return (
    <section
      data-testid={testId}
      className="surface-card space-y-3 p-4"
      aria-label={title}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-[var(--text-primary)]">{title}</h3>
          {subtitle ? (
            <p className="font-mono-tech text-[11px] text-[var(--text-muted)]">{subtitle}</p>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-1.5 font-mono-tech text-[11px]">
          <StatusBadge value={`${summary.total} GEN`} variant="neutral" />
          <StatusBadge value={`${summary.promotedCount} PROMOTED`} variant="valid" />
          <StatusBadge
            value={`${summary.rolledBackCount} ROLLED BACK`}
            variant={summary.rolledBackCount > 0 ? "danger" : "neutral"}
          />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2.5 font-mono-tech text-xs sm:grid-cols-4">
        <div className="surface-inset card-3d-hover p-2.5">
          <div className="text-[10px] text-[var(--text-muted)]">
            {t("Generations", "迭代代数")}
          </div>
          <div className="text-base font-bold text-[var(--text-primary)]">{summary.total}</div>
        </div>
        <div className="surface-inset card-3d-hover p-2.5">
          <div className="text-[10px] text-[var(--text-muted)]">
            {t("Promoted", "已晋升基线")}
          </div>
          <div className="text-base font-bold text-[var(--accent-valid)]">
            {summary.promotedCount}
          </div>
        </div>
        <div className="surface-inset card-3d-hover p-2.5">
          <div className="text-[10px] text-[var(--text-muted)]">
            {t("Rolled Back", "已回退")}
          </div>
          <div className="text-base font-bold text-[var(--accent-danger)]">
            {summary.rolledBackCount}
          </div>
        </div>
        <div className="surface-inset card-3d-hover p-2.5">
          <div className="text-[10px] text-[var(--text-muted)]">
            {t("Best Baseline", "最优基线得分")}
          </div>
          <div className="flex items-baseline gap-1.5 text-base font-bold text-[var(--text-primary)]">
            <span>{summary.bestBaseline.toFixed(4)}</span>
            <span
              className={
                summary.netImproved
                  ? "text-[11px] font-medium text-[var(--accent-valid)]"
                  : "text-[11px] font-medium text-[var(--accent-danger)]"
              }
            >
              {summary.netDelta >= 0 ? "+" : ""}
              {summary.netDelta.toFixed(4)}
            </span>
          </div>
        </div>
      </div>

      <SvgEChart
        testId={`${testId}-chart`}
        ariaLabel={t("Generational Score Comparison Chart", "多代得分对比曲线")}
        height={chartHeight}
        option={chartOption}
      />

      <div className="overflow-x-auto">
        <table
          data-testid="generational-comparison-table"
          className="table-observatory w-full text-left text-xs"
        >
          <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
            <tr>
              <th className="py-1.5 pr-2">{t("Gen", "代次")}</th>
              <th className="py-1.5 pr-2">{t("Layer / Axis", "优化层级")}</th>
              <th className="py-1.5 pr-2 text-right">{t("Baseline", "上一代基线")}</th>
              <th className="py-1.5 pr-2 text-right">{t("Candidate", "本代候选")}</th>
              <th className="py-1.5 pr-2 text-right">{t("Delta", "变化量")}</th>
              <th className="py-1.5 pr-2">{t("Verdict", "裁决")}</th>
              <th className="py-1.5 pr-2">{t("Metrics", "训练指标")}</th>
              <th className="py-1.5">{t("Commit", "提交哈希")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
            {rows.map((row) => {
              const deltaImproved = higherIsBetter ? row.scoreDelta > 0 : row.scoreDelta < 0;
              const deltaWorsened = higherIsBetter ? row.scoreDelta < 0 : row.scoreDelta > 0;
              const metricParts: string[] = [];
              if (row.effectiveFps !== null) {
                metricParts.push(`fps=${row.effectiveFps.toFixed(1)}`);
              }
              if (row.peakVramMb !== null) {
                metricParts.push(`vram=${row.peakVramMb.toFixed(0)}MB`);
              }
              if (row.trainLoss !== null) {
                metricParts.push(`t_loss=${row.trainLoss.toFixed(3)}`);
              }
              if (row.valLoss !== null) {
                metricParts.push(`v_loss=${row.valLoss.toFixed(3)}`);
              }
              return (
                <tr key={`gen-${row.gen}-${row.commitHash}`}>
                  <td className="py-1.5 pr-2 font-semibold text-[var(--text-primary)]">
                    G{row.gen}
                  </td>
                  <td className="py-1.5 pr-2 text-[var(--accent-track-a)]">{row.axisId}</td>
                  <td className="py-1.5 pr-2 text-right">{row.baselineScore.toFixed(4)}</td>
                  <td className="py-1.5 pr-2 text-right font-semibold">
                    {row.candidateScore.toFixed(4)}
                  </td>
                  <td className="py-1.5 pr-2 text-right">
                    <span
                      className={
                        deltaImproved
                          ? "inline-flex items-center gap-0.5 text-[var(--accent-valid)]"
                          : deltaWorsened
                            ? "inline-flex items-center gap-0.5 text-[var(--accent-danger)]"
                            : "text-[var(--text-muted)]"
                      }
                    >
                      {row.scoreDelta > 0 ? (
                        <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                      ) : row.scoreDelta < 0 ? (
                        <ArrowDownRight className="h-3 w-3" aria-hidden="true" />
                      ) : null}
                      {row.scoreDelta >= 0 ? "+" : ""}
                      {row.scoreDelta.toFixed(4)}
                    </span>
                  </td>
                  <td className="py-1.5 pr-2">
                    {row.promoted ? (
                      <span
                        className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold"
                        style={{
                          backgroundColor: "var(--pastel-mint-bg)",
                          borderColor: "var(--pastel-mint-border)",
                          color: "var(--accent-valid)",
                        }}
                      >
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                        PROMOTED
                      </span>
                    ) : (
                      <span
                        className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold"
                        style={{
                          backgroundColor: "var(--pastel-rose-bg)",
                          borderColor: "var(--pastel-rose-border)",
                          color: "var(--accent-danger)",
                        }}
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        {row.rolledBack ? "ROLLED BACK" : "KEPT BASE"}
                      </span>
                    )}
                  </td>
                  <td className="py-1.5 pr-2 text-[11px] text-[var(--text-secondary)]">
                    <div className="space-y-0.5">
                      {metricParts.length > 0 ? <div>{metricParts.join(" · ")}</div> : null}
                      {row.notes ? (
                        <div className="text-[10px] text-[var(--text-muted)]">{row.notes}</div>
                      ) : null}
                      {metricParts.length === 0 && !row.notes ? "—" : null}
                    </div>
                  </td>
                  <td className="py-1.5 text-[11px] text-[var(--text-muted)]">
                    {row.commitHash ? row.commitHash.slice(0, 10) : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {hardCaseFeedback &&
      Array.isArray(hardCaseFeedback.top_buckets) &&
      hardCaseFeedback.top_buckets.length > 0 ? (
        <div
          data-testid={`${testId}-hard-case-feedback`}
          className="surface-inset space-y-2 p-3 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-[var(--text-primary)]">
              {t(
                "Active-Learning Hard-Case Feedback",
                "主动学习难例反馈（人工补采指引）"
              )}
            </span>
            <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
              total_errors={hardCaseFeedback.total_errors}
              {hardCaseFeedback.export_path ? ` · ${hardCaseFeedback.export_path}` : ""}
            </span>
          </div>
          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            {hardCaseFeedback.top_buckets.map((item) => (
              <div
                key={item.bucket}
                className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 py-1.5"
              >
                <div className="flex items-center justify-between font-mono-tech text-[11px]">
                  <span className="font-semibold text-[var(--accent-track-b)]">
                    {item.bucket}
                  </span>
                  <span className="text-[var(--text-muted)]">
                    {item.count} ({(item.share * 100).toFixed(1)}%)
                  </span>
                </div>
                <div className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  {item.recommendation}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}
