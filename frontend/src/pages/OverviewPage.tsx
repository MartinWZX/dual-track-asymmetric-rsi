import React from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Cpu, Database, GitBranch, Layers } from "lucide-react";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { useSse } from "../state/sseStore";
import type { AppRoute } from "../components/AppShell";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

function providerBadgeVariant(
  provider: string
): "track_a" | "track_b" | "valid" | "neutral" {
  if (provider === "openai") return "track_a";
  if (provider === "anthropic") return "track_b";
  if (provider === "local_cli") return "valid";
  return "neutral";
}

export function OverviewPage({
  onNavigate,
}: {
  onNavigate: (route: AppRoute, options?: { jobId?: string }) => void;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { t } = useLocale();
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
    queryKey: ["jobs", "summary"],
    queryFn: () => apiClient.listJobs({ limit: 50, offset: 0 }),
    enabled: isUnlocked,
  });
  const tracksQuery = useQuery({
    queryKey: ["tracks", "list"],
    queryFn: () => apiClient.getTracks(),
    enabled: isUnlocked,
  });
  const externalReposQuery = useQuery({
    queryKey: ["external-repos", "list"],
    queryFn: () => apiClient.listExternalRepos(),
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
    tracksQuery.error ??
    externalReposQuery.error;

  if (firstError && !configQuery.data) {
    return <ErrorBanner error={firstError} title="Failed to Load Observatory Overview" />;
  }

  const cfg = configQuery.data;
  const envStatus = envQuery.data;
  const kStats = knowledgeQuery.data;
  const expTotal = experimentsQuery.data?.total ?? 0;
  const paretoGroups = paretoQuery.data?.groups ?? [];
  const frontierCount = paretoGroups.reduce((acc, grp) => acc + grp.frontier_experiments.length, 0);
  const allSummaryJobs = jobsQuery.data?.items ?? [];
  const recentJobs = allSummaryJobs.slice(0, 5);
  const totalJobs = jobsQuery.data?.total ?? 0;
  const activeJobsCount = allSummaryJobs.filter(
    (j) => j.status === "queued" || j.status === "running"
  ).length;
  const states = metaQuery.data?.states;
  const tracks = tracksQuery.data?.tracks ?? [];
  const externalRepos = externalReposQuery.data?.repos ?? [];
  const outerFrozen =
    metaQuery.data?.outer_coordinator_frozen ?? cfg?.outer_coordinator_frozen ?? true;
  const trackADetail = tracks.find((tr) => tr.spec.track_id === "track_a");
  const trackBDetail = tracks.find((tr) => tr.spec.track_id === "track_b");

  return (
    <div data-testid="page-overview" className="space-y-4">
      {firstError ? <ErrorBanner error={firstError} title="Partial Telemetry Warning" /> : null}

      {/* 4 KPI Cards with Soft Gradient Icon Orbs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="surface-card kpi-card-3d flex items-center gap-3.5 p-4" data-testid="kpi-knowledge">
          <div
            className="icon-orb h-12 w-12 shrink-0 text-white"
            style={{ background: "linear-gradient(135deg, #60a5fa 0%, #2563eb 100%)" }}
          >
            <Database className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-medium text-[var(--text-secondary)]">
              {t("Knowledge Triplets", "知识库三元组")}
            </div>
            <div className="mt-0.5 font-mono-tech text-2xl font-bold text-[var(--text-primary)]">
              {kStats?.total_triplets ?? 0}
            </div>
            <div className="truncate text-[11px] text-[var(--text-muted)]">
              {kStats?.db_exists
                ? `${t("Latest", "最新")}: ${kStats.latest_published_date ?? "none"}`
                : t("Uninitialized", "未初始化")}
            </div>
          </div>
        </div>

        <div className="surface-card kpi-card-3d flex items-center gap-3.5 p-4" data-testid="kpi-experiments">
          <div
            className="icon-orb h-12 w-12 shrink-0 text-white"
            style={{ background: "linear-gradient(135deg, #38bdf8 0%, #0284c7 100%)" }}
          >
            <Layers className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-medium text-[var(--text-secondary)]">
              {t("Experiments / Frontier", "实验总数 / 前沿")}
            </div>
            <div className="mt-0.5 font-mono-tech text-2xl font-bold text-[var(--text-primary)]">
              {expTotal}{" "}
              <span className="text-base text-[var(--accent-valid)]">/ {frontierCount}</span>
            </div>
            <div className="truncate text-[11px] text-[var(--text-muted)]">
              {t(
                `Across ${paretoGroups.length} track-benchmark pairs`,
                `覆盖 ${paretoGroups.length} 组轨道基准`
              )}
            </div>
          </div>
        </div>

        <div className="surface-card kpi-card-3d flex items-center gap-3.5 p-4" data-testid="kpi-meta-fsm">
          <div
            className="icon-orb h-12 w-12 shrink-0 text-white"
            style={{ background: "linear-gradient(135deg, #a78bfa 0%, #7c3aed 100%)" }}
          >
            <GitBranch className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-medium text-[var(--text-secondary)]">
              {t("Outer Coordinator", "外层协调者")}
            </div>
            <div className="mt-1 flex flex-wrap gap-1">
              <StatusBadge
                value={outerFrozen ? "FROZEN" : "UNLOCKED"}
                variant={outerFrozen ? "cooldown" : "track_b"}
              />
              <StatusBadge value={`A:${states?.track_a?.status ?? "IDLE"}`} />
              <StatusBadge value={`B:${states?.track_b?.status ?? "IDLE"}`} />
            </div>
            <div className="mt-1 truncate text-[11px] text-[var(--text-muted)]">
              {(cfg?.local_cli_agents ?? ["agy", "claude", "codex"]).length}{" "}
              {t("CLI presets", "个 CLI 预设")}
            </div>
          </div>
        </div>

        <div className="surface-card kpi-card-3d flex items-center gap-3.5 p-4" data-testid="kpi-jobs">
          <div
            className="icon-orb h-12 w-12 shrink-0 text-white"
            style={{ background: "linear-gradient(135deg, #fbbf24 0%, #d97706 100%)" }}
          >
            <Cpu className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-medium text-[var(--text-secondary)]">
              {t("Control Plane Jobs", "控制面任务")}
            </div>
            <div className="mt-0.5 font-mono-tech text-2xl font-bold text-[var(--text-primary)]">
              {totalJobs}
            </div>
            <div className="truncate text-[11px] text-[var(--text-muted)]">
              {activeJobsCount > 0
                ? t(`${activeJobsCount} active`, `${activeJobsCount} 个运行中`)
                : t("No active jobs", "暂无运行中任务")}
            </div>
          </div>
        </div>
      </div>

      {/* Dual-Track Architecture Matrix */}
      <section className="surface-card p-5" data-testid="four-loop-matrix">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {t("Dual-Track Architecture", "双轨非对称优化架构")}
            </h2>
            <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
              {t(
                "Part 1 Outer Coordinator drives pure-training Part 2 asymmetric tracks & external GitHub repos.",
                "第一部分（外层协调者）保持冻结不变，持续驱动第二部分双轨纯训练优化与外部 GitHub 仓库。"
              )}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              data-testid="quick-nav-tracks"
              aria-label="Open Tracks Studio"
              onClick={() => onNavigate("tracks")}
              className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-medium"
            >
              <span>{t("Tracks Studio", "双轨训练台")}</span>
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </button>
            <button
              type="button"
              data-testid="quick-nav-pareto"
              aria-label="Open Pareto and Ledger"
              onClick={() => onNavigate("pareto")}
              className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-medium"
            >
              <span>{t("Pareto & Ledger", "帕累托与账本")}</span>
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </button>
            <button
              type="button"
              data-testid="quick-nav-meta"
              aria-label="Open Outer Coordinator"
              onClick={() => onNavigate("meta")}
              className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-medium"
            >
              <span>{t("Outer Coordinator", "外层协调者")}</span>
              <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          <div
            className="card-3d-hover rounded-2xl border p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.55),0_6px_16px_-4px_rgba(124,58,237,0.12)]"
            style={{
              backgroundColor: "var(--pastel-lavender-bg)",
              borderColor: "var(--pastel-lavender-border)",
            }}
          >
            <div className="text-xs font-semibold text-[var(--text-primary)]">
              {t("Part 1 · Outer Coordinator", "第一部分 · 外层协调者")}
            </div>
            <div className="mt-1.5">
              <StatusBadge
                value={outerFrozen ? "IMMUTABLE (FROZEN)" : "UNLOCKED"}
                variant={outerFrozen ? "cooldown" : "track_b"}
              />
            </div>
            <div className="mt-2 text-xs text-[var(--text-secondary)]">
              {t(
                "Claude Code / agy / Codex + fixed Track A & B systematic prompts",
                "Claude Code / agy / Codex + 固化双轨系统性提示词"
              )}
            </div>
          </div>

          <div
            className="card-3d-hover rounded-2xl border p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.55),0_6px_16px_-4px_rgba(37,99,235,0.12)]"
            style={{
              backgroundColor: "var(--pastel-sky-bg)",
              borderColor: "var(--pastel-sky-border)",
            }}
          >
            <div className="text-xs font-semibold text-[var(--text-primary)]">
              {t("Track A · Local LLM (Qwen)", "Track A · 本地大模型 (Qwen)")}
            </div>
            <div className="mt-1.5">
              <StatusBadge
                value={`${trackADetail?.schedule.axes.length ?? 3} Optimization Layers`}
                variant="track_a"
              />
            </div>
            <div className="mt-2 text-xs text-[var(--text-secondary)]">
              {t(
                "Prompt/Harness · Data & Training · Arch/Loss/Optim",
                "本地提示词/Harness · 数据与训练 · 架构/损失/优化器"
              )}
            </div>
          </div>

          <div
            className="card-3d-hover rounded-2xl border p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.55),0_6px_16px_-4px_rgba(217,119,6,0.12)]"
            style={{
              backgroundColor: "var(--pastel-amber-bg)",
              borderColor: "var(--pastel-amber-border)",
            }}
          >
            <div className="text-xs font-semibold text-[var(--text-primary)]">
              {t("Track B · Vision (DETR / SAM)", "Track B · 视觉模型 (DETR / SAM)")}
            </div>
            <div className="mt-1.5">
              <StatusBadge
                value={`${trackBDetail?.schedule.axes.length ?? 2} Layers (No Prompt Layer)`}
                variant="track_b"
              />
            </div>
            <div className="mt-2 text-xs text-[var(--text-secondary)]">
              {t(
                "Data & Training · Arch/Loss/Optim (zero export coupling)",
                "数据与训练 · 架构/损失/优化器（无提示词层）"
              )}
            </div>
          </div>

          <div
            className="card-3d-hover rounded-2xl border p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.55),0_6px_16px_-4px_rgba(5,150,105,0.12)]"
            style={{
              backgroundColor: "var(--pastel-mint-bg)",
              borderColor: "var(--pastel-mint-border)",
            }}
          >
            <div className="text-xs font-semibold text-[var(--text-primary)]">
              {t("External Repos & Ratchet", "外部 GitHub 仓库与棘轮")}
            </div>
            <div className="mt-1.5">
              <StatusBadge
                value={`${externalRepos.length} Repos · ${frontierCount} Promotions`}
                variant="valid"
              />
            </div>
            <div className="mt-2 text-xs text-[var(--text-secondary)]">
              {t(
                `Knowledge cutoff: ${cfg?.knowledge_cutoff_date ?? "—"} · Indexed: ${kStats?.total_triplets ?? 0}`,
                `时间截断：${cfg?.knowledge_cutoff_date ?? "—"} · 已索引：${kStats?.total_triplets ?? 0}`
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Runtime & Pricing + Recent Jobs */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section
          className="surface-card p-5 lg:col-span-7"
          data-testid="overview-config-posture"
        >
          <h2 className="mb-3 text-sm font-semibold text-[var(--text-primary)]">
            {t("Runtime & Pricing", "运行环境与模型费率")}
          </h2>
          <div className="grid grid-cols-1 gap-2.5 text-xs sm:grid-cols-2">
            <div className="surface-inset p-3">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t("Sandbox", "沙盒模式")}
              </div>
              <div className="mt-1 font-mono-tech font-medium text-[var(--text-primary)]">
                {cfg?.runtime_profile} / {cfg?.sandbox_mode}
              </div>
            </div>
            <div className="surface-inset p-3">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t("Active Provider", "当前协调器")}
              </div>
              <div className="mt-1 font-mono-tech font-medium text-[var(--text-primary)]">
                {envStatus?.provider ?? "—"} / {envStatus?.local_cli_agent ?? "—"}
              </div>
            </div>
            <div className="surface-inset p-3">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t("Daily / Run Cap", "日/单次预算")}
              </div>
              <div className="mt-1 font-mono-tech font-medium text-[var(--text-primary)]">
                ${cfg?.daily_budget_usd?.toFixed(2) ?? "—"} / $
                {cfg?.run_budget_usd?.toFixed(2) ?? "—"}
              </div>
            </div>
            <div className="surface-inset p-3">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t("Readiness", "环境状态")}
              </div>
              <div className="mt-1 flex flex-wrap gap-1 font-mono-tech text-[10px]">
                <StatusBadge
                  value={`OAI:${envStatus?.openai_api_key_configured ? "YES" : "NO"}`}
                  variant={envStatus?.openai_api_key_configured ? "valid" : "neutral"}
                />
                <StatusBadge
                  value={`ANT:${envStatus?.anthropic_api_key_configured ? "YES" : "NO"}`}
                  variant={envStatus?.anthropic_api_key_configured ? "valid" : "neutral"}
                />
                <StatusBadge
                  value={`GPU:${envStatus?.gpu_available ? "READY" : "CPU"}`}
                  variant={envStatus?.gpu_available ? "valid" : "neutral"}
                />
                <StatusBadge
                  value={envStatus?.webui_bundled ? "UI:BUNDLED" : "UI:PROXY"}
                  variant={envStatus?.webui_bundled ? "valid" : "neutral"}
                />
              </div>
            </div>
          </div>

          {envStatus?.local_cli_agent_available &&
          Object.keys(envStatus.local_cli_agent_available).length > 0 ? (
            <div
              className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]"
              data-testid="overview-cli-readiness"
            >
              <span className="mr-1 font-medium text-[var(--text-muted)]">
                {t("Frontier Agent CLIs:", "前沿智能体 CLI:")}
              </span>
              {Object.entries(envStatus.local_cli_agent_available).map(([name, ready]) => (
                <StatusBadge
                  key={name}
                  value={`${name}:${ready ? "INSTALLED" : "MISSING"}`}
                  variant={ready ? "valid" : "neutral"}
                />
              ))}
            </div>
          ) : null}

          {cfg ? (
            <div className="mt-4 overflow-x-auto">
              <table className="table-observatory w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Model</th>
                    <th className="py-2 pr-3 font-medium">Provider</th>
                    <th className="py-2 pr-3 text-right font-medium">In / 1M</th>
                    <th className="py-2 text-right font-medium">Out / 1M</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono-tech">
                  {Object.entries(cfg.available_models).map(([modelName, pricing]) => (
                    <tr key={modelName} className="hover:bg-[var(--bg-surface-2)]/60">
                      <td className="py-2 pr-3 text-[var(--text-primary)]">{modelName}</td>
                      <td className="py-2 pr-3">
                        <StatusBadge
                          value={pricing.provider}
                          variant={providerBadgeVariant(pricing.provider)}
                        />
                      </td>
                      <td className="py-2 pr-3 text-right">
                        ${pricing.input_usd_per_1m_tokens.toFixed(2)}
                      </td>
                      <td className="py-2 text-right">
                        ${pricing.output_usd_per_1m_tokens.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>

        <section
          className="surface-card flex flex-col p-5 lg:col-span-5"
          data-testid="overview-recent-jobs"
        >
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              {t("Recent Jobs", "最近任务")}
            </h2>
            <button
              type="button"
              data-testid="overview-view-all-jobs"
              aria-label="View All Jobs"
              onClick={() => onNavigate("jobs")}
              className="btn-secondary-soft rounded-full px-3 py-1 text-xs font-medium text-[var(--accent-track-a)]"
            >
              {t("Open Jobs & Stream", "查看全部任务")}
            </button>
          </div>

          {recentJobs.length === 0 ? (
            <div className="flex flex-1 flex-col justify-center">
              <EmptyState
                title={t("No Jobs Recorded Yet", "暂无任务记录")}
                description={t(
                  "Launch a baseline, evolution run, or knowledge ingestion job to observe live progress.",
                  "在双轨训练台或知识库发起任务后，可在此实时追踪进度。"
                )}
              />
            </div>
          ) : (
            <div className="space-y-2.5">
              {recentJobs.map((job) => (
                <div
                  key={job.job_id}
                  className="surface-inset card-3d-hover flex items-center justify-between gap-2.5 p-3 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate font-mono-tech font-semibold text-[var(--text-primary)]">
                        {job.kind}
                      </span>
                      {job.track_id ? <StatusBadge value={job.track_id} /> : null}
                      <StatusBadge value={job.status} />
                    </div>
                    <div className="mt-1 truncate font-mono-tech text-[11px] text-[var(--text-muted)]">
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
                    className="btn-secondary-soft inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium"
                  >
                    <CheckCircle2 className="h-3 w-3 text-[var(--accent-track-a)]" aria-hidden="true" />
                    <span>{t("Inspect", "查看")}</span>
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
