import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BookOpen,
  Cpu,
  GitBranch,
  Globe,
  KeyRound,
  Layers,
  LogOut,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  ScatterChart,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";
import { clsx } from "clsx";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { SseDrawer } from "./SseDrawer";
import { StatusBadge } from "./UiPrimitives";

export type AppRoute = "overview" | "tracks" | "pareto" | "meta" | "knowledge" | "jobs";

interface NavItem {
  id: AppRoute;
  shortEn: string;
  labelEn: string;
  labelZh: string;
  icon: React.ComponentType<{ className?: string }>;
}

const NAV_ITEMS: readonly NavItem[] = [
  { id: "overview", shortEn: "Overview", labelEn: "Overview", labelZh: "总览", icon: Layers },
  { id: "tracks", shortEn: "Tracks", labelEn: "Tracks Studio", labelZh: "双轨训练台", icon: Cpu },
  { id: "pareto", shortEn: "Pareto", labelEn: "Pareto & Ledger", labelZh: "帕累托与账本", icon: ScatterChart },
  { id: "meta", shortEn: "Coordinator", labelEn: "Outer Coordinator", labelZh: "外层协调者", icon: GitBranch },
  { id: "knowledge", shortEn: "Knowledge", labelEn: "Knowledge", labelZh: "知识库", icon: BookOpen },
  { id: "jobs", shortEn: "Jobs", labelEn: "Jobs & Stream", labelZh: "任务与实时流", icon: Activity },
];

export function AppShell({
  activeRoute,
  onNavigate,
  children,
}: {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute, options?: { jobId?: string }) => void;
  children: React.ReactNode;
}): React.JSX.Element {
  const {
    token,
    isUnlocked,
    apiClient,
    theme,
    toggleTheme,
    manifestStatus,
    manifestError,
    reverifyManifest,
    openAuthPrompt,
    lockSession,
  } = useAuth();
  const { locale, toggleLocale, t } = useLocale();
  const [collapsed, setCollapsed] = useState(false);

  const envQuery = useQuery({
    queryKey: ["system", "env"],
    queryFn: () => apiClient.getEnvStatus(),
    enabled: isUnlocked,
    staleTime: 15_000,
  });

  const configQuery = useQuery({
    queryKey: ["system", "config"],
    queryFn: () => apiClient.getConfig(),
    enabled: isUnlocked,
    staleTime: 30_000,
  });

  const jobsQuery = useQuery({
    queryKey: ["jobs", "summary"],
    queryFn: () => apiClient.listJobs({ limit: 50, offset: 0 }),
    enabled: isUnlocked,
    refetchInterval: 5000,
  });

  const costsQuery = useQuery({
    queryKey: ["ledger", "costs", "topbar"],
    queryFn: () => apiClient.getCostSummary({ limit: 20, offset: 0 }),
    enabled: isUnlocked,
    staleTime: 10_000,
  });

  const metaStateQuery = useQuery({
    queryKey: ["meta", "state"],
    queryFn: () => apiClient.getMetaState(),
    enabled: isUnlocked,
    staleTime: 10_000,
  });

  const jobs = jobsQuery.data?.items ?? [];
  const activeJobs = jobs.filter((j) => j.status === "queued" || j.status === "running");
  const trackALockJob = activeJobs.find((j) => j.track_id === "track_a");
  const trackBLockJob = activeJobs.find((j) => j.track_id === "track_b");

  const todayCost = costsQuery.data?.today_cost_usd ?? 0;
  const dailyCap = costsQuery.data?.daily_budget_usd ?? 10;
  const costRatio = dailyCap > 0 ? Math.min(1, todayCost / dailyCap) : 0;

  const activeNav = NAV_ITEMS.find((item) => item.id === activeRoute);
  const cliAvailability = envQuery.data?.local_cli_agent_available ?? {};
  const cliEntries = Object.entries(cliAvailability);
  const cliReadyCount = cliEntries.filter(([, ok]) => ok).length;
  const webOnly = configQuery.data?.web_only_operations ?? true;
  const activeNavLabel = activeNav ? t(activeNav.labelEn, activeNav.labelZh) : t("Overview", "总览");

  return (
    <div className="app-canvas flex h-screen w-screen gap-3 overflow-hidden p-3 text-[var(--text-primary)]">
      {/* Left Floating Frosted Sidebar (exact 224px / 64px) */}
      <aside
        data-testid="app-sidebar"
        className="surface-card flex shrink-0 flex-col overflow-hidden transition-all duration-150"
        style={{ width: collapsed ? "64px" : "224px" }}
      >
        <div
          className={clsx(
            "flex h-[56px] items-center border-b border-[var(--border-subtle)]",
            collapsed ? "justify-center px-2" : "justify-between px-3.5"
          )}
        >
          {!collapsed ? (
            <div className="flex min-w-0 items-center gap-2.5">
              <div
                className="icon-orb h-8 w-8 shrink-0 text-white"
                style={{
                  background: "linear-gradient(135deg, #6366f1 0%, #3b82f6 55%, #06b6d4 100%)",
                }}
              >
                <Sparkles className="h-4 w-4" aria-hidden="true" />
              </div>
              <div className="min-w-0">
                <div className="truncate text-[11px] font-bold tracking-wider uppercase text-[var(--text-primary)]">
                  RSI Observatory
                </div>
                <div className="truncate text-[10px] text-[var(--text-muted)]">
                  Outer-Brain · Dual-Track
                </div>
              </div>
            </div>
          ) : null}
          <button
            type="button"
            data-testid="sidebar-toggle"
            aria-label={collapsed ? "Expand Sidebar" : "Collapse Sidebar"}
            onClick={() => setCollapsed((prev) => !prev)}
            className="rounded-xl p-1.5 text-[var(--text-secondary)] transition hover:bg-[var(--bg-surface-3)]"
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>

        <nav aria-label="Primary Observatory Navigation" className="flex-1 space-y-1.5 p-2.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = item.id === activeRoute;
            const label = t(item.shortEn, item.labelZh);
            return (
              <button
                key={item.id}
                type="button"
                data-testid={`nav-${item.id}`}
                aria-label={`Navigate to ${item.labelEn}`}
                aria-current={isActive ? "page" : undefined}
                onClick={() => onNavigate(item.id)}
                className={clsx(
                  "flex w-full items-center rounded-xl px-2.5 py-2.5 text-[13px] font-medium transition-all duration-150",
                  collapsed ? "justify-center" : "justify-between",
                  isActive
                    ? "bg-gradient-to-r from-[#eff6ff] to-[#dbeafe] text-[#1d4ed8] shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_4px_12px_-2px_rgba(37,99,235,0.2)] ring-1 ring-[#93c5fd]/65 dark:from-[#2563eb]/30 dark:to-[#3b82f6]/18 dark:text-[#93c5fd] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_6px_16px_-4px_rgba(59,130,246,0.35)]"
                    : "text-[var(--text-secondary)] hover:translate-x-0.5 hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]"
                )}
              >
                <span className="flex items-center gap-2.5 overflow-hidden">
                  <Icon
                    className={clsx(
                      "h-4 w-4 shrink-0",
                      isActive ? "text-[var(--accent-track-a)]" : "text-[var(--text-muted)]"
                    )}
                  />
                  {!collapsed ? <span className="truncate">{label}</span> : null}
                </span>
                {item.id === "jobs" && activeJobs.length > 0 && !collapsed ? (
                  <span
                    data-testid="nav-jobs-badge"
                    className="status-badge-3d rounded-full bg-gradient-to-b from-[#8b5cf6] to-[#6d28d9] px-2 py-0.5 font-mono-tech text-[10px] font-bold text-white"
                  >
                    {activeJobs.length}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        {!collapsed ? (
          <div className="border-t border-[var(--border-subtle)] p-2.5">
            <div className="surface-inset flex items-center justify-center gap-2 px-3 py-1.5 font-mono-tech text-[11px] text-[var(--text-secondary)]">
              <span className="status-dot-live h-2 w-2 rounded-full bg-[#10b981]" aria-hidden="true" />
              <span>v0.1.0 · Active</span>
            </div>
          </div>
        ) : null}
      </aside>

      {/* Center + Bottom Column */}
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        {/* Top Floating Frosted Telemetry Bar */}
        <header className="surface-card flex h-[56px] shrink-0 items-center justify-between gap-3 px-4">
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              data-testid="topbar-breadcrumb"
              className="truncate text-base font-semibold tracking-tight text-[var(--text-primary)]"
            >
              {activeNavLabel}
            </span>

            {/* eval_readonly shield pill + manual re-verify */}
            <div
              title={manifestStatus === "unverified" ? (manifestError ?? undefined) : undefined}
              className="flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px]"
              style={{
                backgroundColor:
                  manifestStatus === "verified"
                    ? "var(--pastel-mint-bg)"
                    : manifestStatus === "unverified"
                      ? "var(--pastel-rose-bg)"
                      : "var(--bg-surface-2)",
                borderColor:
                  manifestStatus === "verified"
                    ? "var(--pastel-mint-border)"
                    : manifestStatus === "unverified"
                      ? "var(--pastel-rose-border)"
                      : "var(--border-subtle)",
              }}
            >
              {manifestStatus === "verified" ? (
                <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent-valid)]" aria-hidden="true" />
              ) : manifestStatus === "unverified" ? (
                <ShieldAlert className="h-3.5 w-3.5 text-[var(--accent-danger)]" aria-hidden="true" />
              ) : (
                <ShieldCheck className="h-3.5 w-3.5 text-[var(--text-muted)]" aria-hidden="true" />
              )}
              <span
                data-testid="manifest-shield-badge"
                className="font-mono-tech font-medium"
                style={{
                  color:
                    manifestStatus === "verified"
                      ? "var(--accent-valid)"
                      : manifestStatus === "unverified"
                        ? "var(--accent-danger)"
                        : "var(--text-secondary)",
                }}
              >
                eval_readonly: {manifestStatus.toUpperCase()}
              </span>
              <button
                type="button"
                data-testid="btn-reverify-manifest"
                aria-label="Manually Re-verify eval_readonly Manifest"
                onClick={() => void reverifyManifest()}
                className="ml-0.5 rounded-full p-0.5 text-[var(--text-secondary)] hover:bg-white/60"
              >
                <RefreshCw
                  className={clsx("h-3 w-3", manifestStatus === "checking" && "animate-spin")}
                  aria-hidden="true"
                />
              </button>
            </div>

            {/* Dual-track lock & readiness pills */}
            <div className="hidden items-center gap-1.5 xl:flex">
              <StatusBadge
                testId="lock-pill-track_a"
                value={`track_a: ${trackALockJob ? "LOCKED" : (metaStateQuery.data?.states.track_a?.status ?? "IDLE")}`}
                variant={trackALockJob ? "danger" : "track_a"}
              />
              <StatusBadge
                testId="lock-pill-track_b"
                value={`track_b: ${trackBLockJob ? "LOCKED" : (metaStateQuery.data?.states.track_b?.status ?? "IDLE")}`}
                variant={trackBLockJob ? "danger" : "track_b"}
              />
              {cliEntries.length > 0 ? (
                <StatusBadge
                  testId="topbar-cli-status"
                  value={`CLI: ${cliReadyCount}/${cliEntries.length}`}
                  variant={cliReadyCount > 0 ? "valid" : "neutral"}
                />
              ) : null}
              {webOnly ? (
                <StatusBadge
                  testId="web-only-badge"
                  value={t("WEB-ONLY", "仅限网页端")}
                  variant="valid"
                />
              ) : null}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {/* UTC Cost Progress Pill */}
            <div
              data-testid="topbar-cost-progress"
              className="hidden items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1 sm:flex"
              aria-label="UTC Daily API Cost Budget"
            >
              <div className="font-mono-tech text-[11px] whitespace-nowrap">
                <span className="font-semibold text-[var(--text-primary)]">
                  ${todayCost.toFixed(4)}
                </span>
                <span className="text-[var(--text-muted)]"> / ${dailyCap.toFixed(2)}</span>
              </div>
              <div className="progress-bar-3d h-1.5 w-14">
                <div
                  className={clsx(
                    "progress-bar-fill h-full",
                    costRatio > 0.85 ? "progress-bar-danger" : "progress-bar-valid"
                  )}
                  style={{ width: `${Math.round(costRatio * 100)}%` }}
                />
              </div>
            </div>

            <button
              type="button"
              data-testid="btn-locale-toggle"
              aria-label={locale === "en" ? "Switch language to Chinese" : "Switch language to English"}
              onClick={toggleLocale}
              className="btn-secondary-soft inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-mono-tech text-[11px] font-medium"
            >
              <Globe className="h-3.5 w-3.5 text-[var(--text-muted)]" aria-hidden="true" />
              <span>{locale === "en" ? "中文" : "EN"}</span>
            </button>

            <button
              type="button"
              data-testid="btn-auth-token"
              aria-label={
                token
                  ? t("Lock Token Session", "锁定当前 Token 会话")
                  : t("Configure API Bearer Token", "配置 API Bearer Token")
              }
              title={
                token
                  ? t("Clear active Bearer token", "清除当前 Bearer Token")
                  : t("Set Bearer token", "设置 Bearer Token")
              }
              onClick={() => {
                if (token) {
                  lockSession();
                } else {
                  openAuthPrompt();
                }
              }}
              className="btn-secondary-soft rounded-full p-2 text-[var(--text-secondary)]"
            >
              {token ? (
                <LogOut className="h-4 w-4 text-[var(--accent-valid)]" aria-hidden="true" />
              ) : (
                <KeyRound className="h-4 w-4" aria-hidden="true" />
              )}
            </button>

            <button
              type="button"
              data-testid="btn-theme-toggle"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              onClick={toggleTheme}
              className="btn-secondary-soft rounded-full p-2 text-[var(--text-secondary)]"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </header>

        {/* Main Scrollable Content */}
        <main className="min-h-0 flex-1 overflow-y-auto px-0.5 pb-1">
          <div key={activeRoute} className="view-enter">
            {children}
          </div>
        </main>

        {/* Bottom Floating Frosted SSE Drawer (exact 36px / 280px) */}
        <SseDrawer
          onOpenJobsPage={(jobId) => onNavigate("jobs", jobId ? { jobId } : undefined)}
        />
      </div>
    </div>
  );
}
