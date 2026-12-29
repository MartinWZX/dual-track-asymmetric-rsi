import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { EChartsCoreOption } from "echarts";
import { FileCode2, GitCommit, PlayCircle, PlusCircle, X } from "lucide-react";
import { clsx } from "clsx";
import type { MetaRevisionDecision, TrackId } from "../api/types";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  StatusBadge,
  SvgEChart,
} from "../components/UiPrimitives";

export function MetaHarnessPage(): React.JSX.Element {
  const { apiClient, isUnlocked, theme } = useAuth();
  const axisTextColor = theme === "dark" ? "#94A3B8" : "#475569";
  const { t } = useLocale();
  const queryClient = useQueryClient();

  const [selectedTrack, setSelectedTrack] = useState<TrackId>("track_a");
  const [selectedRef, setSelectedRef] = useState<string>("active");
  const [customRefInput, setCustomRefInput] = useState<string>("");
  const [selectedFile, setSelectedFile] = useState<string>("");
  const [selectedRevisionId, setSelectedRevisionId] = useState<number | null>(null);

  const [proposeModalOpen, setProposeModalOpen] = useState<boolean>(false);
  const [proposeBenchmark, setProposeBenchmark] = useState<string>("");
  const [proposeTargetFile, setProposeTargetFile] = useState<string>("");
  const [proposeContent, setProposeContent] = useState<string>("");
  const [proposeRationale, setProposeRationale] = useState<string>("");
  const [lastEvaluation, setLastEvaluation] = useState<MetaRevisionDecision | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [proposeError, setProposeError] = useState<unknown>(null);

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

  const metaStateQuery = useQuery({
    queryKey: ["meta", "state"],
    queryFn: () => apiClient.getMetaState(),
    enabled: isUnlocked,
  });

  const trackDetailQuery = useQuery({
    queryKey: ["tracks", "detail", selectedTrack],
    queryFn: () => apiClient.getTrackDetail(selectedTrack),
    enabled: isUnlocked,
  });

  const revisionsQuery = useQuery({
    queryKey: ["ledger", "meta-revisions", selectedTrack],
    queryFn: () =>
      apiClient.listMetaRevisions({ track_id: selectedTrack, limit: 50, offset: 0 }),
    enabled: isUnlocked,
  });

  const harnessQuery = useQuery({
    queryKey: ["meta", "harness", selectedTrack, selectedRef],
    queryFn: () => apiClient.getMetaHarness(selectedTrack, selectedRef),
    enabled: isUnlocked,
  });

  useEffect(() => {
    setSelectedRef("active");
    setCustomRefInput("");
    setSelectedRevisionId(null);
    setLastEvaluation(null);
    setActionError(null);
  }, [selectedTrack]);

  useEffect(() => {
    const fileNames = Object.keys(harnessQuery.data?.files ?? {}).sort();
    if (fileNames.length > 0 && !fileNames.includes(selectedFile)) {
      const first = fileNames[0] ?? "";
      setSelectedFile(first);
    }
  }, [harnessQuery.data, selectedFile]);

  useEffect(() => {
    const benches = trackDetailQuery.data?.benchmarks ?? [];
    if (benches.length > 0 && !benches.some((b) => b.benchmark_id === proposeBenchmark)) {
      setProposeBenchmark(benches[0]?.benchmark_id ?? "");
    }
  }, [trackDetailQuery.data, proposeBenchmark]);

  useEffect(() => {
    if (!proposeModalOpen) {
      return;
    }
    function onKeyDown(e: KeyboardEvent): void {
      if (e.key === "Escape") {
        setProposeError(null);
        setProposeModalOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [proposeModalOpen]);

  const proposeMutation = useMutation({
    mutationFn: () =>
      apiClient.proposeMetaRevision({
        track_id: selectedTrack,
        benchmark_id: proposeBenchmark,
        file_updates: { [proposeTargetFile]: proposeContent },
        rationale: proposeRationale.trim(),
      }),
    onSuccess: () => {
      setActionError(null);
      setProposeError(null);
      setProposeModalOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["meta"] });
      void queryClient.invalidateQueries({ queryKey: ["tracks"] });
    },
    onError: (err) => setProposeError(err),
  });

  const evaluateMutation = useMutation({
    mutationFn: (benchmarkId: string) =>
      apiClient.evaluateMetaRevision({
        track_id: selectedTrack,
        benchmark_id: benchmarkId,
      }),
    onSuccess: (decision) => {
      setActionError(null);
      setLastEvaluation(decision);
      void queryClient.invalidateQueries({ queryKey: ["meta"] });
      void queryClient.invalidateQueries({ queryKey: ["ledger", "meta-revisions"] });
      void queryClient.invalidateQueries({ queryKey: ["tracks"] });
    },
    onError: (err) => setActionError(err),
  });

  const fsm = metaStateQuery.data?.states[selectedTrack];
  const outerFrozen =
    metaStateQuery.data?.outer_coordinator_frozen ??
    configQuery.data?.outer_coordinator_frozen ??
    true;
  const cliAgents = configQuery.data?.local_cli_agents ?? ["agy", "claude", "codex"];
  const revisions = revisionsQuery.data?.items ?? [];
  const activeRevision =
    revisions.find((r) => r.revision_id === selectedRevisionId) ?? revisions[0] ?? null;

  const slopeEpsilon = configQuery.data?.slope_epsilon ?? 0.005;
  const minTrials = configQuery.data?.min_trials ?? 2;
  const maxCooldown = configQuery.data?.cooldown_cycles ?? 2;
  const anchorS0 = fsm?.anchor_frontier ?? 0;

  const evalForTrack =
    lastEvaluation && lastEvaluation.track_id === selectedTrack ? lastEvaluation : null;
  const olsSource = activeRevision ?? evalForTrack;

  const olsChartOption = useMemo<EChartsCoreOption>(() => {
    const kBase = olsSource ? olsSource.k_base : 0;
    const kCand = olsSource ? olsSource.k_cand : 0;
    const stepsCount = Math.max(minTrials, olsSource ? olsSource.common_prefix_n : minTrials);
    const xLabels = Array.from({ length: stepsCount + 1 }, (_, i) => i);
    const baseLine = xLabels.map((t) => Number((anchorS0 + kBase * t).toFixed(6)));
    const candLine = xLabels.map((t) => Number((anchorS0 + kCand * t).toFixed(6)));
    const upperEps = xLabels.map((t) =>
      Number((anchorS0 + (kBase + slopeEpsilon) * t).toFixed(6))
    );
    const lowerEps = xLabels.map((t) =>
      Number((anchorS0 + (kBase - slopeEpsilon) * t).toFixed(6))
    );

    const chartTitle = olsSource
      ? `Anchored OLS Fitted Slope (Rev #${olsSource.revision_id} · ${olsSource.decision})`
      : `Anchored OLS Fitted Slope (Awaiting Adjudication · min_trials=${minTrials})`;

    return {
      backgroundColor: "transparent",
      title: {
        text: chartTitle,
        subtext: `s0=${anchorS0.toFixed(4)} · k_base=${kBase.toFixed(5)} · k_cand=${kCand.toFixed(5)} · ±eps=${slopeEpsilon}`,
        left: 8,
        textStyle: { color: axisTextColor, fontSize: 12 },
        subtextStyle: { color: axisTextColor, fontSize: 10 },
      },
      tooltip: { trigger: "axis" },
      legend: {
        top: 46,
        left: 8,
        itemGap: 14,
        textStyle: { color: axisTextColor, fontSize: 11 },
      },
      grid: { left: 66, right: 24, top: 108, bottom: 38 },
      xAxis: {
        type: "category",
        name: "Common Prefix Step (n)",
        nameLocation: "middle",
        nameGap: 24,
        data: xLabels,
        axisLabel: { color: axisTextColor },
      },
      yAxis: {
        type: "value",
        name: "Fitted Frontier",
        nameLocation: "middle",
        nameGap: 44,
        nameTextStyle: { color: axisTextColor, fontSize: 10 },
        axisLabel: { color: axisTextColor },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.22)" } },
      },
      series: [
        {
          name: "Base +slope_epsilon",
          type: "line",
          lineStyle: { type: "dashed", width: 1, color: axisTextColor },
          symbol: "none",
          data: upperEps,
        },
        {
          name: "Base -slope_epsilon",
          type: "line",
          lineStyle: { type: "dashed", width: 1, color: axisTextColor },
          symbol: "none",
          data: lowerEps,
        },
        {
          name: "k_base Anchored Slope",
          type: "line",
          lineStyle: { width: 2, color: "#38BDF8" },
          data: baseLine,
        },
        {
          name: "k_cand Anchored Slope",
          type: "line",
          lineStyle: { width: 2.5, color: "#10B981" },
          data: candLine,
        },
      ],
    };
  }, [olsSource, anchorS0, slopeEpsilon, minTrials, axisTextColor]);

  if (metaStateQuery.isLoading) {
    return <LoadingState label="Loading outer meta-evolution FSM and harness state..." />;
  }
  if (metaStateQuery.error) {
    return <ErrorBanner error={metaStateQuery.error} title="Failed to Load Meta State" />;
  }

  const canPropose = !outerFrozen && fsm?.status === "IDLE" && fsm.cooldown_remaining === 0;
  const canEvaluate = !outerFrozen && fsm?.status === "PENDING_AB_EVAL" && Boolean(fsm.ab_benchmark_id);
  const cooldownProgress =
    maxCooldown > 0 && fsm ? Math.min(1, fsm.cooldown_remaining / maxCooldown) : 0;

  const harnessFiles = harnessQuery.data?.files ?? {};
  const fileNames = Object.keys(harnessFiles).sort();
  const activeFileContent = selectedFile ? (harnessFiles[selectedFile] ?? "") : "";
  const activeFileLines = activeFileContent ? activeFileContent.split(/\r?\n/) : [];

  const availableRefs: Array<{ label: string; value: string }> = [
    { label: "active", value: "active" },
  ];
  if (fsm?.base_harness_commit) {
    availableRefs.push({
      label: `base (${fsm.base_harness_commit.slice(0, 8)})`,
      value: fsm.base_harness_commit,
    });
  }
  if (fsm?.cand_harness_commit) {
    availableRefs.push({
      label: `cand (${fsm.cand_harness_commit.slice(0, 8)})`,
      value: fsm.cand_harness_commit,
    });
  }

  return (
    <div data-testid="page-meta" className="space-y-4">
      {/* Track Switch */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="pill-segmented inline-flex p-1">
          {(["track_a", "track_b"] as const).map((tid) => (
            <button
              key={tid}
              type="button"
              data-testid={`meta-track-${tid}`}
              aria-label={`Select Meta Track ${tid}`}
              onClick={() => setSelectedTrack(tid)}
              className={clsx(
                "rounded-xl px-3.5 py-1.5 font-mono-tech text-xs font-semibold transition",
                selectedTrack === tid
                  ? tid === "track_a"
                    ? "btn-primary-soft text-white"
                    : "bg-[#f59e0b] text-white shadow-xs"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              )}
            >
              {tid === "track_a" ? "Track A · LLM" : "Track B · Vision"}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="btn-open-propose"
            aria-label="Propose Harness Revision"
            disabled={!canPropose || fileNames.length === 0}
            onClick={() => {
              const firstFile = selectedFile || fileNames[0] || "";
              setProposeTargetFile(firstFile);
              setProposeContent(harnessFiles[firstFile] ?? "");
              setProposeRationale("");
              setProposeError(null);
              setProposeModalOpen(true);
            }}
            className="btn-primary-soft inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold"
          >
            <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Propose Revision</span>
          </button>

          <button
            type="button"
            data-testid="btn-meta-evaluate"
            aria-label="Evaluate Pending A/B Harness Revision"
            disabled={!canEvaluate || evaluateMutation.isPending}
            onClick={() => {
              if (fsm?.ab_benchmark_id) {
                evaluateMutation.mutate(fsm.ab_benchmark_id);
              }
            }}
            className="btn-secondary-soft inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-valid)]"
          >
            <PlayCircle className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{evaluateMutation.isPending ? "Evaluating..." : "Evaluate Pending A/B"}</span>
          </button>
        </div>
      </div>

      {revisionsQuery.error ? (
        <ErrorBanner error={revisionsQuery.error} title="Failed to Load Meta Revisions" />
      ) : null}
      {harnessQuery.error ? (
        <ErrorBanner error={harnessQuery.error} title="Failed to Load Harness Files" />
      ) : null}

      {outerFrozen ? (
        <section
          data-testid="outer-frozen-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-xs shadow-xs"
          style={{
            backgroundColor: "var(--pastel-mint-bg)",
            borderColor: "var(--pastel-mint-border)",
          }}
        >
          <div className="space-y-1">
            <div className="flex items-center gap-2 font-semibold text-[var(--text-primary)]">
              <StatusBadge value="PART 1 FROZEN" variant="valid" />
              <StatusBadge value="SKILL + CLI + STRICT SCHEMA" variant="track_a" />
              <span>
                {t(
                  "Outer Coordinator & Systematic Prompts Are Immutable Infrastructure",
                  "第一部分外层协调者与双轨专属系统性提示词已锁定为不可变基础设施"
                )}
              </span>
            </div>
            <div className="text-[var(--text-secondary)]">
              {t(
                "Preventing outer/inner dual-variable coupling: frontier AI agent CLIs, axis-routed skills, and native JSON Schema verification stay fixed while Part 2 evolves pure training layers.",
                "避免外层与内层双变量耦合：前沿智能体 CLI、按轴路由 Skills 与原生 JSON Schema 强校验保持固定不变，仅由第二部分纯聚焦训练指标迭代演化。"
              )}
            </div>
            {harnessQuery.data?.skills && harnessQuery.data.skills.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5 pt-1 font-mono-tech text-[10px]">
                <span className="text-[var(--text-muted)]">skills:</span>
                {harnessQuery.data.skills.map((skillPath) => (
                  <span
                    key={skillPath}
                    className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-1.5 py-0.5 text-[var(--text-secondary)]"
                  >
                    {skillPath.split("/").pop() ?? skillPath}
                  </span>
                ))}
                <span className="text-[var(--text-muted)]">· schema:</span>
                <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-1.5 py-0.5 text-[var(--text-primary)]">
                  {harnessQuery.data.output_schema_name ?? "EvolutionHypothesis"}
                </span>
              </div>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 font-mono-tech text-[11px]">
            {cliAgents.map((agent) => {
              const ready = envQuery.data?.local_cli_agent_available?.[agent];
              const label =
                ready === undefined
                  ? `cli:${agent}`
                  : `cli:${agent} · ${ready ? "READY" : "MISSING"}`;
              return (
                <StatusBadge
                  key={agent}
                  value={label}
                  variant={ready ? "valid" : "danger"}
                />
              );
            })}
          </div>
        </section>
      ) : null}

      {harnessQuery.data?.output_json_schema &&
      Object.keys(harnessQuery.data.output_json_schema).length > 0 ? (
        <details
          data-testid="outer-output-schema-details"
          className="surface-card rounded-xl border border-[var(--border-subtle)] px-4 py-2.5 text-xs"
        >
          <summary className="cursor-pointer select-none font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
            {t(
              `Strict Output Contract Schema: ${harnessQuery.data.output_schema_name ?? "EvolutionHypothesis"} (Pydantic + CLI --json-schema)`,
              `强输出契约 Schema：${harnessQuery.data.output_schema_name ?? "EvolutionHypothesis"}（Pydantic + CLI --json-schema）`
            )}
          </summary>
          <pre className="mt-2 max-h-64 overflow-auto rounded-lg bg-[var(--bg-surface-2)] p-3 font-mono-tech text-[11px] text-[var(--text-secondary)]">
            {JSON.stringify(harnessQuery.data.output_json_schema, null, 2)}
          </pre>
        </details>
      ) : null}

      {actionError ? <ErrorBanner error={actionError} title="Meta-Evolution Action Rejected" /> : null}

      {evalForTrack ? (
        <div
          data-testid="meta-evaluate-result"
          className="surface-card flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
        >
          <div className="flex items-center gap-2">
            <StatusBadge value={evalForTrack.decision} />
            <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
              Rev #{evalForTrack.revision_id} ({evalForTrack.benchmark_id})
            </span>
          </div>
          <div className="font-mono-tech text-[var(--text-secondary)]">
            n={evalForTrack.common_prefix_n} · k_base={evalForTrack.k_base.toFixed(4)} · k_cand=
            {evalForTrack.k_cand.toFixed(4)} · next={evalForTrack.new_status}
          </div>
        </div>
      ) : null}

      {/* FSM Status Banner */}
      {fsm ? (
        <section className="surface-card p-4" data-testid="meta-fsm-banner">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge value={fsm.status} />
              <span className="font-mono-tech text-xs text-[var(--text-primary)]">
                active_harness={fsm.active_harness_commit}
              </span>
              {fsm.pending_revision_id !== null ? (
                <span className="font-mono-tech text-xs text-[var(--accent-track-b)]">
                  pending_rev=#{fsm.pending_revision_id} ({fsm.ab_benchmark_id})
                </span>
              ) : null}
            </div>
            <div className="font-mono-tech text-xs text-[var(--text-secondary)]">
              rollbacks: {fsm.consecutive_rollbacks} · anchor_s0: {fsm.anchor_frontier.toFixed(4)}
            </div>
          </div>

          <div className="mt-3 flex items-center gap-3 text-xs">
            <span className="font-mono-tech text-[var(--text-secondary)]">
              Cooldown Remaining: {fsm.cooldown_remaining} / {maxCooldown}
            </span>
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-[var(--bg-surface-3)]">
              <div
                data-testid="meta-cooldown-bar"
                className="h-full bg-[var(--accent-cooldown)] transition-all"
                style={{ width: `${Math.round(cooldownProgress * 100)}%` }}
              />
            </div>
          </div>
        </section>
      ) : null}

      {/* Anchored OLS Chart + Revisions History */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section className="surface-card p-4 lg:col-span-6">
          <SvgEChart
            testId="ols-slope-chart"
            ariaLabel="Anchored OLS Fitted Slope Chart"
            height={310}
            option={olsChartOption}
          />
        </section>

        <section className="surface-card p-4 lg:col-span-6">
          <h2 className="mb-3 text-sm font-semibold text-[var(--text-primary)]">
            Meta Revisions Ledger
          </h2>
          {revisions.length === 0 ? (
            <EmptyState
              title="No Revisions Recorded"
              description="Meta-revisions appear after A/B adjudication."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs" data-testid="meta-revisions-table">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-1.5 pr-2">Rev</th>
                    <th className="py-1.5 pr-2">Decision</th>
                    <th className="py-1.5 pr-2 text-right">k_base</th>
                    <th className="py-1.5 pr-2 text-right">k_cand</th>
                    <th className="py-1.5 pr-2 text-right">delta_k</th>
                    <th className="py-1.5 text-right">n</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
                  {revisions.map((rev) => (
                    <tr
                      key={rev.revision_id}
                      onClick={() => setSelectedRevisionId(rev.revision_id)}
                      className={clsx(
                        "cursor-pointer hover:bg-[var(--bg-surface-2)]",
                        activeRevision?.revision_id === rev.revision_id && "bg-[var(--bg-surface-2)]"
                      )}
                    >
                      <td className="py-2 pr-2">#{rev.revision_id}</td>
                      <td className="py-2 pr-2">
                        <StatusBadge value={rev.decision} />
                      </td>
                      <td className="py-2 pr-2 text-right">{rev.k_base.toFixed(4)}</td>
                      <td className="py-2 pr-2 text-right">{rev.k_cand.toFixed(4)}</td>
                      <td className="py-2 pr-2 text-right">{rev.delta_k.toFixed(4)}</td>
                      <td className="py-2 text-right">{rev.common_prefix_n}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      {/* Read-only Harnesses Viewer */}
      <section className="surface-card p-4" data-testid="harness-browser">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <GitCommit className="h-4 w-4 text-[var(--accent-track-a)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Read-Only Harness Inspector ({selectedTrack})
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              data-testid="harness-ref-select"
              aria-label="Select Harness Git Ref"
              value={availableRefs.some((r) => r.value === selectedRef) ? selectedRef : "__custom__"}
              onChange={(e) => {
                if (e.target.value !== "__custom__") {
                  setSelectedRef(e.target.value);
                }
              }}
              className="ui-input rounded-full px-3 py-1 font-mono-tech"
            >
              {availableRefs.map((refOpt) => (
                <option key={refOpt.value} value={refOpt.value}>
                  {refOpt.label}
                </option>
              ))}
              {!availableRefs.some((r) => r.value === selectedRef) ? (
                <option value="__custom__">custom: {selectedRef}</option>
              ) : null}
            </select>

            <input
              type="text"
              data-testid="harness-custom-ref-input"
              aria-label="Custom Harness Ref"
              value={customRefInput}
              onChange={(e) => setCustomRefInput(e.target.value)}
              placeholder="Custom ref or commit..."
              className="ui-input w-44 rounded-full px-3 py-1 font-mono-tech text-xs"
            />
            <button
              type="button"
              data-testid="btn-load-harness-ref"
              aria-label="Load Custom Harness Ref"
              disabled={!customRefInput.trim()}
              onClick={() => setSelectedRef(customRefInput.trim())}
              className="btn-secondary-soft rounded-full px-3 py-1 text-xs font-medium"
            >
              Load Ref
            </button>
          </div>
        </div>

        {harnessQuery.error ? (
          <ErrorBanner error={harnessQuery.error} title="Failed to Load Harness Ref" />
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
            <div className="surface-inset space-y-1 p-2 md:col-span-4">
              {fileNames.map((fname) => (
                <button
                  key={fname}
                  type="button"
                  data-testid={`harness-file-${fname}`}
                  aria-label={`Inspect ${fname}`}
                  onClick={() => setSelectedFile(fname)}
                  className={clsx(
                    "flex w-full items-center gap-2 rounded px-2 py-1.5 text-left font-mono-tech text-xs",
                    selectedFile === fname
                      ? "bg-[var(--bg-surface-3)] text-[var(--accent-track-a)]"
                      : "text-[var(--text-secondary)] hover:bg-[var(--bg-surface-1)]"
                  )}
                >
                  <FileCode2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span className="truncate">{fname}</span>
                </button>
              ))}
            </div>

            <div
              data-testid="harness-code-viewer"
              className="surface-inset max-h-80 overflow-auto p-3 font-mono-tech text-xs md:col-span-8"
            >
              {activeFileLines.length === 0 ? (
                <span className="text-[var(--text-muted)]">Select a harness file to inspect.</span>
              ) : (
                activeFileLines.map((line, idx) => (
                  <div key={idx} className="flex gap-3 leading-5">
                    <span className="w-8 shrink-0 select-none text-right text-[var(--text-muted)]">
                      {idx + 1}
                    </span>
                    <span className="whitespace-pre text-[var(--text-primary)]">{line}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </section>

      {/* Propose Harness Revision Modal */}
      {proposeModalOpen ? (
        <div
          data-testid="meta-propose-modal"
          role="dialog"
          aria-modal="true"
          aria-label="Propose Harness Revision Modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
        >
          <div className="surface-card w-full max-w-2xl space-y-4 p-5 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                Propose Outer Harness Revision ({selectedTrack})
              </h3>
              <button
                type="button"
                aria-label="Close Propose Modal"
                onClick={() => {
                  setProposeError(null);
                  setProposeModalOpen(false);
                }}
                className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {proposeError ? (
              <ErrorBanner error={proposeError} title="Propose Revision Failed" />
            ) : null}

            <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[var(--text-secondary)]">A/B Benchmark</label>
                <select
                  data-testid="propose-benchmark-select"
                  aria-label="Propose Benchmark"
                  value={proposeBenchmark}
                  onChange={(e) => setProposeBenchmark(e.target.value)}
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech"
                >
                  {(trackDetailQuery.data?.benchmarks ?? []).map((b) => (
                    <option key={b.benchmark_id} value={b.benchmark_id}>
                      {b.benchmark_id}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[var(--text-secondary)]">Target Harness File</label>
                <select
                  data-testid="propose-file-select"
                  aria-label="Propose Target Harness File"
                  value={proposeTargetFile}
                  onChange={(e) => {
                    const nextFile = e.target.value;
                    setProposeTargetFile(nextFile);
                    setProposeContent(harnessFiles[nextFile] ?? "");
                  }}
                  className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 font-mono-tech"
                >
                  {fileNames.map((f) => (
                    <option key={f} value={f}>
                      {f}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="text-xs">
              <label className="mb-1 block text-[var(--text-secondary)]">Rationale</label>
              <input
                type="text"
                data-testid="propose-rationale-input"
                aria-label="Revision Rationale"
                value={proposeRationale}
                onChange={(e) => setProposeRationale(e.target.value)}
                placeholder="Explain expected outer harness improvement..."
                className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 text-xs"
              />
            </div>

            <div className="text-xs">
              <label className="mb-1 block text-[var(--text-secondary)]">Updated File Content</label>
              <textarea
                data-testid="propose-content-textarea"
                aria-label="Updated Harness Content"
                rows={10}
                value={proposeContent}
                onChange={(e) => setProposeContent(e.target.value)}
                className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] p-2.5 font-mono-tech text-xs"
              />
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setProposeError(null);
                  setProposeModalOpen(false);
                }}
                className="rounded border border-[var(--border-strong)] px-3 py-1.5 text-xs text-[var(--text-secondary)]"
              >
                Cancel
              </button>
              <button
                type="button"
                data-testid="btn-submit-propose"
                aria-label="Submit Harness Revision Proposal"
                disabled={
                  !proposeBenchmark ||
                  !proposeTargetFile ||
                  !proposeRationale.trim() ||
                  !proposeContent.trim() ||
                  proposeMutation.isPending
                }
                onClick={() => proposeMutation.mutate()}
                className="rounded bg-[#38BDF8] px-3 py-1.5 text-xs font-semibold text-[#090B10] disabled:opacity-40"
              >
                {proposeMutation.isPending ? "Submitting..." : "Submit Proposal"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
